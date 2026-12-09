"""Matchup import from Fabrary: stage, answer the questions, confirm.

The flow: a decklist registration pdf's matchups -> ``stage_matchups``
(saves nothing; ``changes/matchup_inbox.py`` drives it automatically) -> the
hero questions (pick one or more heroes, or skip) and the loadout questions
are answered -> ``confirm_matchup_import`` writes the matchups and their
hero-specific rules in the caller's transaction (never commits).

Rules (spec "Matchup import from Fabrary", owner decisions):

* A matchup name maps to a plan when it starts with one legal hero's full
  name, nickname (the app-wide ones) or short name, else a class or talent,
  and the rest reads as a plan as written (``map_matchup_names``, owner
  decisions); every other name, and names reaching the same plan, is a
  ``HeroQuestion``. Questions and answers are keyed by the matchup's index in
  the PDF.
* Each matchup becomes one hero-specific rule (``draft_matchup``) plus the
  matchup's turn order, note and fat-deck mark; imported matchups are Ready
  unless a flag is open (e.g. an import warning). Several heroes picked for
  one matchup get copies of its rule with new rule ids. Every matchup stores
  its Fabrary name (``Matchup.fabrary_name``, owner decision).
* A matchup that no longer fits the deck imports as far as possible; each
  change is stored in ``Matchup.import_warnings`` and shows as a WARNING
  (owner decision). Only a hero mismatch, unknown cards and lines that are
  neither deck cards nor equipment stop the import.
* Several plans per hero: a mapped name gets the plan it reads as, a
  question is answered with heroes and the plan each gets (``HeroAnswer``,
  prefilled by ``suggest_plan``: every hero a name lists). A built-in variant drops Fabrary's turn
  order. An imported plan holds exactly its own rule: the hero's other rules
  are off in it, and its rule is off in the hero's other plans.
* A later import only fills free plans: a PDF matchup whose name a stored matchup
  came from is skipped (naming its heroes), mapped names whose plan exists
  are skipped, and no answer may take a plan that exists.

The stage is plain immutable data holding the deck id; ``confirm`` refuses
it when the deck's newest version, its loadout choice, its format or the
card data moved (``StaleMatchupImportError``).
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from enum import StrEnum
from functools import partial
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import UnknownCardError
from fab_sideboard_companion.changes.matchup_lifecycle import offered_targets
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import PlanKind
from fab_sideboard_companion.domain.loadout import NeedsChoice, derive_default
from fab_sideboard_companion.domain.matchup import PlanKey, variant_name_problem
from fab_sideboard_companion.domain.rules import new_rule_id
from fab_sideboard_companion.domain.targets import parse_target, targeted_tags
from fab_sideboard_companion.engine.deck_resolution import LoadoutChoiceNeededError
from fab_sideboard_companion.importers import ImportFailedError, build_deck
from fab_sideboard_companion.importers.fabrary.deck import FabraryDeckError
from fab_sideboard_companion.importers.fabrary.matchups import (
    DraftDeck,
    ListProblem,
    LoadoutQuestion,
    MatchupDraft,
    draft_matchup,
    map_matchup_names,
    suggest_plan,
    suggest_target,
)
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.models import decode_choice

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card
    from fab_sideboard_companion.domain.enums import Format
    from fab_sideboard_companion.domain.hero_names import HeroNicknames
    from fab_sideboard_companion.domain.loadout import LoadoutChoice
    from fab_sideboard_companion.domain.matchup import Matchup
    from fab_sideboard_companion.importers import ParsedExports
    from fab_sideboard_companion.importers.fabrary.matchups import PlanGuess
    from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup
    from fab_sideboard_companion.store.models import Deck


class MatchupImportError(ValueError):
    """The matchup import can't go on; ``problems`` lists every reason."""

    def __init__(self, problems: Iterable[str]) -> None:
        """Join the problems into the message."""
        self.problems = tuple(problems)
        super().__init__("; ".join(self.problems))


class StaleMatchupImportError(MatchupImportError):
    """The deck or the card data changed since the stage: stage it again."""


@dataclass(frozen=True, slots=True)
class ReadyMatchup:
    """A matchup whose name maps to ``plan`` (its hero may be a target key).

    ``draft`` is ``None`` while its loadout question is open (answer it in
    ``loadout_answers``). ``name_guess`` is what a custom name field starts
    with, for the question a stored entry's Ready matchup turns into.
    """

    index: int
    name: str
    plan: PlanKey
    draft: MatchupDraft | None
    name_guess: str = ""

    @property
    def hero(self) -> CardKey:
        """The plan's hero or target key."""
        return self.plan.hero


class LeftOut(StrEnum):
    """Why a hero a name lists is not preselected."""

    SHARED = "shared"
    """A short name several legal heroes share."""
    ILLEGAL = "illegal"
    """Not legal in the deck's format."""
    TAKEN = "taken"
    """The deck already has the suggested plan against it."""
    READY = "ready"
    """A matchup of the Ready list fills the plan."""


@dataclass(frozen=True, slots=True)
class LeftOutHero:
    """A listed hero left out of a question's preselection, and why.

    ``name`` is the plan for ``TAKEN`` and ``READY``, else the hero's full name
    or the short name as written. ``filled_by`` is the Ready matchup's name,
    ``candidates`` the heroes sharing a ``SHARED`` short name.
    """

    name: str
    why: LeftOut
    filled_by: str = ""
    candidates: tuple[CardKey, ...] = ()


@dataclass(frozen=True, slots=True)
class HeroQuestion:
    """A matchup name that maps to no single plan: pick heroes, or skip it.

    ``preselected`` holds the hero the name suggests (``suggest_plan``; also
    the hero another name reaches too), unless the suggested plan against it
    exists; ``kind`` and ``variant_name`` suggest the plan. ``name_guess`` is
    what a custom name field starts with for any question (``PlanGuess``,
    ``TargetGuess``), whatever the suggested plan. A name listing
    several heroes preselects each whose plan is free (no stored one, none a
    Ready matchup fills) and names the others in ``left_out``, in its order;
    other questions never exclude one (owner decision: both preselect, the
    duplicate is warned about). ``target`` is the
    key of the class, talent or tag target the name suggests instead
    (``suggest_target``; only without a hero and while its plan is free).
    ``draft``
    is the matchup's hero-agnostic draft (its ``warnings`` mark a matchup
    imported with changes); ``None`` while its loadout question is open.
    """

    index: int
    name: str
    preselected: tuple[CardKey, ...] = ()
    draft: MatchupDraft | None = None
    kind: PlanKind = PlanKind.PLAIN
    variant_name: str = ""
    target: CardKey | None = None
    left_out: tuple[LeftOutHero, ...] = ()
    name_guess: str = ""


@dataclass(frozen=True, slots=True)
class HeroAnswer:
    """The heroes picked for a hero question and the plan each of them gets.

    ``heroes`` may instead hold one target key. Nothing skips the matchup.
    """

    heroes: tuple[CardKey, ...] = ()
    kind: PlanKind = PlanKind.PLAIN
    name: str = ""
    """A custom variant's name."""


@dataclass(frozen=True, slots=True)
class MatchupLoadoutQuestion:
    """The loadout question of the matchup at ``index`` (``draft_matchup``)."""

    index: int
    question: LoadoutQuestion


@dataclass(frozen=True, slots=True)
class SkippedMatchup:
    """A matchup that is not imported: the heroes it stands for (if known), why.

    A stored Fabrary name can stand for several heroes (one matchup copied to
    several); a matchup the user skipped has none.
    """

    index: int
    name: str
    heroes: tuple[CardKey, ...]
    why: str


ALREADY_THERE = "the deck already has this plan"
NAME_IMPORTED = "already imported from this Fabrary name"
SKIPPED_BY_USER = "skipped"


class StageMode(StrEnum):
    """Where the staged matchups come from."""

    PDF = "pdf"
    """A PDF being imported by hand: one matchup that can't be drafted stops it."""
    ARRIVING = "arriving"
    """A PDF's matchups arriving: those that can't be drafted are left out."""
    INBOX = "inbox"
    """The stored entries: as ``ARRIVING``, and names already imported stay."""


@dataclass(frozen=True, slots=True)
class FailedMatchup:
    """A matchup that can't be drafted, and why (``stage_matchups`` tolerant)."""

    index: int
    name: str
    problem: str


@dataclass(frozen=True, slots=True)
class StagedMatchupImport:
    """A staged matchup import; nothing is saved until the confirm.

    ``matchups`` are the PDF's resolved matchups (PDF order; indexes key
    everything else). ``offered`` are the heroes a hero question may be
    answered with (legal in the deck's format), ``offered_targets`` the target
    keys it may be answered with instead (the suggested new tags included),
    ``taken`` the plans the deck already has. The rest is the stale-check
    snapshot.
    """

    deck_id: int
    version_id: int
    loadout_choice: tuple[tuple[CardKey, int], ...] | None
    format: Format
    card_db_version: str | None
    matchups: tuple[FabraryMatchup, ...]
    ready: tuple[ReadyMatchup, ...]
    hero_questions: tuple[HeroQuestion, ...]
    loadout_questions: tuple[MatchupLoadoutQuestion, ...]
    skipped: tuple[SkippedMatchup, ...]
    offered: tuple[CardKey, ...]
    taken: tuple[PlanKey, ...] = ()
    offered_targets: tuple[CardKey, ...] = ()
    new_targets: frozenset[CardKey] = frozenset()
    """The offered tag targets whose tag the deck does not have yet."""
    failed: tuple[FailedMatchup, ...] = ()
    """Matchups left out because they can't be drafted (not in ``StageMode.PDF``)."""


@dataclass(frozen=True, slots=True)
class MatchupImportResult:
    """What a confirm wrote: the matchups created, and what was skipped."""

    created: tuple[PlanKey, ...]
    skipped: tuple[SkippedMatchup, ...]


type _Slot = tuple[CardKey, PlanKind, str]
"""``PlanKey.slot``."""

type _Snapshot = tuple[int, tuple[tuple[CardKey, int], ...] | None, Format]
"""The deck's newest version id, stored loadout choice and format."""


@dataclass(frozen=True, slots=True)
class _Deck:
    """The deck as loaded for a stage or a confirm."""

    deck: Deck
    draft_deck: DraftDeck


def _open(
    session: Session, database: CardDatabase, deck_id: int
) -> tuple[Deck, _Snapshot]:
    """Return the deck and its stale-check snapshot.

    The snapshot is compared before the default loadout is derived, so a
    changed deck reads as stale, not as needing a choice.

    Raises:
        MatchupImportError: no such deck, or another card data version.

    """
    try:
        deck = repo.get_deck(session, deck_id)
    except repo.DeckNotFoundError as error:
        raise StaleMatchupImportError([str(error)]) from error
    if database.version != deck.card_db_version:
        msg = (
            f"{deck.name} uses card data {deck.card_db_version}, not "
            f"{database.version}; sync the deck first"
        )
        raise MatchupImportError([msg])
    choice = decode_choice(deck.default_loadout_choice)
    snapshot = (
        repo.latest_version_id(session, deck),
        None if choice is None else tuple(sorted(choice.items())),
        deck.format,
    )
    return deck, snapshot


def _prepare(session: Session, database: CardDatabase, deck: Deck) -> _Deck:
    """Load the deck's newest decklist and default loadout.

    Raises:
        LoadoutChoiceNeededError: the default loadout needs a choice first.

    """
    stored = repo.load_latest(session, deck, database)
    decklist = stored.decklist
    choice = stored.loadout_choice(decode_choice(deck.default_loadout_choice))
    derived = derive_default(decklist.default_loadout, database, decklist.hero, choice)
    if isinstance(derived, NeedsChoice):
        msg = (
            f"{deck.name} needs a default loadout choice before its matchups can "
            "be imported"
        )
        raise LoadoutChoiceNeededError(msg)
    draft_deck = DraftDeck(decklist, derived.loadout, database, deck.format)
    return _Deck(deck, draft_deck)


def _drafts(
    matchups: Sequence[FabraryMatchup],
    loaded: _Deck,
    answers: Mapping[int, LoadoutChoice],
    indexes: Iterable[int],
) -> tuple[dict[int, MatchupDraft | LoadoutQuestion], dict[int, str]]:
    """Draft the matchups of ``indexes``; return the drafts and the failures.

    A matchup that can't be drafted is listed by index with its reasons, so
    the others go on.
    """
    drafts: dict[int, MatchupDraft | LoadoutQuestion] = {}
    failed: dict[int, str] = {}
    for index in indexes:
        try:
            drafts[index] = draft_matchup(
                matchups[index], loaded.draft_deck, answers.get(index)
            )
        except (FabraryDeckError, ValueError, UnknownCardError) as error:
            reasons = (
                error.errors if isinstance(error, FabraryDeckError) else [str(error)]
            )
            failed[index] = "; ".join(reasons)
    return drafts, failed


def _skip_imported_names(
    matchups: Sequence[FabraryMatchup], stored: Sequence[Matchup]
) -> tuple[list[SkippedMatchup], list[int]]:
    """Skip the PDF matchups whose name a stored matchup was imported from.

    Names compare after stripping (owner decision); every PDF matchup with
    such a name is skipped (``NAME_IMPORTED``), naming the heroes that hold it. Returns the
    skipped ones and the indexes of the rest.
    """
    sources: defaultdict[str, list[CardKey]] = defaultdict(list)
    for matchup in stored:
        if matchup.fabrary_name is not None:
            sources[matchup.fabrary_name.strip()].append(matchup.hero)
    skipped: list[SkippedMatchup] = []
    rest: list[int] = []
    for index, matchup in enumerate(matchups):
        heroes = list(dict.fromkeys(sources.get(matchup.name.strip(), ())))
        if heroes:
            skipped.append(
                SkippedMatchup(
                    index, matchup.name, tuple(sorted(heroes)), NAME_IMPORTED
                )
            )
        else:
            rest.append(index)
    return skipped, rest


_LIST_PROBLEMS = {
    ListProblem.SHARED: LeftOut.SHARED,
    ListProblem.ILLEGAL: LeftOut.ILLEGAL,
}


def _listed_picks(
    guess: PlanGuess, taken: set[_Slot], ready: Mapping[_Slot, str]
) -> tuple[tuple[CardKey, ...], tuple[LeftOutHero, ...]]:
    """Return the heroes of a list to preselect, and the ones left out."""
    picked: list[CardKey] = []
    left_out: list[LeftOutHero] = []
    for item in guess.listed:
        if item.hero is None:
            if item.problem is not None:
                why = _LIST_PROBLEMS[item.problem]
                left_out.append(LeftOutHero(item.text, why, candidates=item.candidates))
            continue
        plan = PlanKey(item.hero, guess.kind, guess.name)
        if plan.slot in taken:
            left_out.append(LeftOutHero(str(plan), LeftOut.TAKEN))
        elif plan.slot in ready:
            left_out.append(LeftOutHero(str(plan), LeftOut.READY, ready[plan.slot]))
        else:
            picked.append(item.hero)
    return tuple(picked), tuple(left_out)


@dataclass(frozen=True, slots=True)
class _Asking:
    """What the hero questions of one stage are prefilled from.

    ``heroes`` are legal in the deck's format, ``every`` all hero cards,
    ``shared`` the plan a name shares with another by PDF index, ``taken`` the
    stored plans, ``filled`` the plans of the Ready matchups with their names.
    """

    heroes: Sequence[Card]
    every: Sequence[Card]
    shared: Mapping[int, PlanKey]
    taken: set[_Slot]
    filled: Mapping[_Slot, str]
    tags: Collection[str]
    nicknames: HeroNicknames

    def question(
        self, index: int, name: str, draft: MatchupDraft | None
    ) -> tuple[HeroQuestion, CardKey | None]:
        """Return the question of a matchup, and the key of a target it guesses.

        The key is also returned when its plan is taken, so it can be offered.
        """
        guess = suggest_plan(name, self.heroes, self.every, nicknames=self.nicknames)
        ask = partial(
            HeroQuestion, index, name, draft=draft, name_guess=guess.name_guess
        )
        if guess.listed:
            picked, left_out = _listed_picks(guess, self.taken, self.filled)
            return ask(
                picked, kind=guess.kind, variant_name=guess.name, left_out=left_out
            ), None
        if (shared := self.shared.get(index)) is not None:
            free = shared.slot not in self.taken
            if parse_target(shared.hero.name) is not None:
                target = shared.hero if free else None
                question = ask(
                    kind=shared.kind, variant_name=shared.name, target=target
                )
                return question, shared.hero
            picked = (shared.hero,) if free else ()
            return ask(picked, kind=shared.kind, variant_name=shared.name), None
        if guess.heroes:
            hero = guess.heroes[0]
            free = PlanKey(hero, guess.kind, guess.name).slot not in self.taken
            picked = (hero,) if free else ()
            return ask(picked, kind=guess.kind, variant_name=guess.name), None
        found = suggest_target(name, self.heroes, self.tags)
        if found is None:
            return ask(kind=guess.kind, variant_name=guess.name), None
        key = CardKey(found.target.name)
        target = key if PlanKey(key, found.kind).slot not in self.taken else None
        return ask(kind=found.kind, target=target, name_guess=found.name_guess), key


def _name_guess(name: str, heroes: Sequence[Card], nicknames: HeroNicknames) -> str:
    """Return what a custom name field starts with for a Ready matchup's name."""
    guess = suggest_plan(name, heroes, nicknames=nicknames)
    if not guess.heroes and (found := suggest_target(name, heroes, ())) is not None:
        return found.name_guess
    return guess.name_guess


def stage_matchup_import(
    session: Session, database: CardDatabase, deck_id: int, parsed: ParsedExports
) -> StagedMatchupImport:
    """Stage importing the PDF's matchups into the deck; save nothing.

    Raises:
        MatchupImportError: no PDF, another hero than the deck's, a line
            naming neither a deck card nor equipment, a missing deck or card
            data of another version. Lines that no longer fit the deck don't
            stop it: they are imported as far as possible with warnings
            (``MatchupDraft.warnings``, owner decision).
        LoadoutChoiceNeededError: the deck's default loadout needs a choice.

    """
    if parsed.pdf is None:
        msg = "The matchup import needs a decklist registration pdf"
        raise MatchupImportError([msg])
    deck, _ = _open(session, database, deck_id)
    loaded = _prepare(session, database, deck)
    hero = loaded.draft_deck.decklist.hero
    if parsed.hero_key != hero:
        msg = (
            f"The decklist registration pdf is for {parsed.hero_key}, but "
            f"{loaded.deck.name} is a {hero} deck"
        )
        raise MatchupImportError([msg])
    return stage_matchups(
        session, database, deck_id, pdf_matchups(database, parsed, deck.format)
    )


def pdf_matchups(
    database: CardDatabase, parsed: ParsedExports, fmt: Format
) -> tuple[FabraryMatchup, ...]:
    """Return the PDF's matchups, resolved as the split inference sees them.

    Raises:
        MatchupImportError: the exports can't be built into a deck.
    """
    try:
        return build_deck(database, parsed, fmt=fmt).matchups
    except ImportFailedError as error:
        raise MatchupImportError(error.problems) from error


def stage_matchups(
    session: Session,
    database: CardDatabase,
    deck_id: int,
    matchups: Sequence[FabraryMatchup],
    mode: StageMode = StageMode.PDF,
) -> StagedMatchupImport:
    """Stage importing ``matchups`` into the deck; save nothing.

    ``mode`` says where they come from (``StageMode``).

    Raises:
        MatchupImportError: as ``stage_matchup_import``, without the hero check.
        LoadoutChoiceNeededError: the deck's default loadout needs a choice.
    """
    deck, snapshot = _open(session, database, deck_id)
    loaded = _prepare(session, database, deck)
    stored = plans.list_matchups(session, loaded.deck)
    taken = {matchup.key.slot for matchup in stored}
    heroes = database.heroes(loaded.deck.format)
    nicknames = repo.get_hero_nicknames(session)
    if mode is not StageMode.INBOX:
        skipped, open_indexes = _skip_imported_names(matchups, stored)
    else:
        skipped, open_indexes = [], list(range(len(matchups)))
    names = [matchups[i].name for i in open_indexes]
    mapping = map_matchup_names(names, heroes, nicknames=nicknames)
    mapped = [(open_indexes[j], plan) for j, plan in mapping.mapped]
    present = {index for index, plan in mapped if plan.slot in taken}
    if mode is StageMode.INBOX:
        present = set()  # a stored entry stays listed; its taken plan blocks Create
    skipped += [
        SkippedMatchup(index, matchups[index].name, (plan.hero,), ALREADY_THERE)
        for index, plan in mapped
        if index in present
    ]
    done = {item.index for item in skipped}
    drafts, failed = _drafts(
        matchups, loaded, {}, (i for i in range(len(matchups)) if i not in done)
    )
    if failed and mode is StageMode.PDF:
        raise MatchupImportError(list(failed.values()))
    ready = [
        ReadyMatchup(
            index,
            matchups[index].name,
            plan,
            draft if isinstance(draft := drafts[index], MatchupDraft) else None,
            plan.name or _name_guess(matchups[index].name, heroes, nicknames),
        )
        for index, plan in mapped
        if index not in present and index not in failed
    ]
    targets = {
        CardKey(target.name)
        for target in offered_targets(session, loaded.deck, database)
    }
    known = frozenset(targets)
    own_tags = plans.load_tags(session, loaded.deck).opponent_tag_names
    own_tags |= targeted_tags(matchup.hero.name for matchup in stored)
    asking = _Asking(
        heroes=heroes,
        every=[card for card in database if card.is_hero and not card.is_back_face],
        shared={open_indexes[j]: plan for j, plan in mapping.shared},
        taken=taken,
        filled={item.plan.slot: item.name for item in ready},
        tags=own_tags,
        nicknames=nicknames,
    )
    questions = []
    for index in (open_indexes[j] for j in mapping.unmapped):
        if index in failed:
            continue
        draft = drafts[index]
        question, guessed = asking.question(
            index,
            matchups[index].name,
            draft if isinstance(draft, MatchupDraft) else None,
        )
        questions.append(question)
        if guessed is not None:
            targets.add(guessed)
    return StagedMatchupImport(
        deck_id=deck_id,
        version_id=snapshot[0],
        loadout_choice=snapshot[1],
        format=snapshot[2],
        card_db_version=database.version,
        matchups=tuple(matchups),
        ready=tuple(ready),
        hero_questions=tuple(questions),
        loadout_questions=tuple(
            MatchupLoadoutQuestion(index, draft)
            for index, draft in sorted(drafts.items())
            if isinstance(draft, LoadoutQuestion)
        ),
        skipped=tuple(sorted(skipped, key=lambda item: item.index)),
        offered=tuple(hero.key for hero in heroes),
        taken=tuple(matchup.key for matchup in stored),
        offered_targets=tuple(sorted(targets, key=lambda key: str(key).casefold())),
        new_targets=frozenset(targets) - known,
        failed=tuple(
            FailedMatchup(index, matchups[index].name, problem)
            for index, problem in sorted(failed.items())
        ),
    )


def _check_current(
    session: Session, database: CardDatabase, staged: StagedMatchupImport
) -> _Deck:
    if database.version != staged.card_db_version:
        msg = (
            f"This import was staged with card data {staged.card_db_version}, "
            f"not {database.version}; stage it again"
        )
        raise StaleMatchupImportError([msg])
    deck, snapshot = _open(session, database, staged.deck_id)
    if snapshot != (staged.version_id, staged.loadout_choice, staged.format):
        msg = (
            f"{deck.name} changed since this import was staged (a newer "
            "version, another loadout choice or format); stage it again"
        )
        raise StaleMatchupImportError([msg])
    return _prepare(session, database, deck)


def _check_answered(
    staged: StagedMatchupImport,
    answers: Mapping[int, HeroAnswer],
    problems: list[str],
) -> None:
    """Every hero question answered, and nothing else."""
    asked = {question.index: question for question in staged.hero_questions}
    problems.extend(
        f"matchup {index} has no hero question"
        for index in sorted(set(answers) - set(asked))
    )
    problems.extend(
        f"matchup {question.name!r}: pick heroes or skip it"
        for index, question in sorted(asked.items())
        if index not in answers
    )


def _picked(
    name: str,
    answer: HeroAnswer,
    offered: set[CardKey],
    taken: set[_Slot],
    problems: list[str],
) -> list[PlanKey]:
    """Return the plans one answer fills; report what it may not."""
    if answer.heroes and answer.kind is PlanKind.CUSTOM:
        problem = variant_name_problem(answer.name)
        if problem is not None:
            problems.append(f"matchup {name!r}: {problem}")
            return []
    picked = dict.fromkeys(answer.heroes)
    if len(picked) > 1 and any(parse_target(key.name) for key in picked):
        problems.append(f"matchup {name!r}: pick heroes or one class or tag target")
        return []
    found = []
    for hero in picked:
        custom = answer.name if answer.kind is PlanKind.CUSTOM else ""
        plan = PlanKey(hero, answer.kind, custom)
        if plan.slot in taken:
            problems.append(f"matchup {name!r}: {plan} already has a matchup")
        elif hero not in offered:
            problems.append(
                f"matchup {name!r}: {hero} is not a hero legal in the deck's format"
            )
        else:
            found.append(plan)
    return found


def _plan_targets(
    staged: StagedMatchupImport,
    answers: Mapping[int, HeroAnswer],
    taken: set[_Slot],
    problems: list[str],
) -> tuple[dict[int, list[PlanKey]], list[SkippedMatchup]]:
    """Return the plans each matchup goes to, and the matchups skipped."""
    _check_answered(staged, answers, problems)
    offered = {*staged.offered, *staged.offered_targets}
    targets: dict[int, list[PlanKey]] = {}
    skipped: list[SkippedMatchup] = []
    for item in staged.ready:
        plan = item.plan
        if plan.slot in taken:  # a matchup was added since the stage
            skipped.append(
                SkippedMatchup(item.index, item.name, (item.hero,), ALREADY_THERE)
            )
        else:
            targets[item.index] = [plan]
    for question in staged.hero_questions:
        answer = answers.get(question.index, HeroAnswer())
        if answer.heroes:
            targets[question.index] = _picked(
                question.name, answer, offered, taken, problems
            )
        else:
            skipped.append(
                SkippedMatchup(question.index, question.name, (), SKIPPED_BY_USER)
            )
    picked = [plan for found in targets.values() for plan in found]
    counts = Counter(plan.slot for plan in picked)
    twice = {plan.slot: plan for plan in picked if counts[plan.slot] > 1}
    problems.extend(
        f"{plan} is picked for more than one matchup" for plan in sorted(twice.values())
    )
    return targets, skipped


def _write(session: Session, deck: Deck, draft: MatchupDraft, plan: PlanKey) -> None:
    """Create the imported plan with its rule, on in this plan only."""
    others = plans.list_hero_rules(session, deck, plan.hero)
    matchup = draft.matchup(plan.hero)
    plans.create_matchup(
        session,
        deck,
        matchup.replace(
            kind=plan.kind,
            variant_name=plan.name,
            turn_order=None if plan.built_in else matchup.turn_order,
            disabled_rule_ids=frozenset(rule.id for rule in others),
        ),
    )
    rule = draft.rule(plan.hero, new_rule_id())
    if rule is not None:
        plans.add_hero_rule(session, deck, rule, plan)


def narrow(staged: StagedMatchupImport, only: Collection[int]) -> StagedMatchupImport:
    """Return the stage limited to the matchups at ``only``.

    Confirming it asks and writes just those; nothing is reported skipped.
    """
    return replace(
        staged,
        ready=tuple(item for item in staged.ready if item.index in only),
        hero_questions=tuple(q for q in staged.hero_questions if q.index in only),
        loadout_questions=tuple(q for q in staged.loadout_questions if q.index in only),
        skipped=(),
    )


def confirm_matchup_import(
    session: Session,
    database: CardDatabase,
    staged: StagedMatchupImport,
    *,
    hero_answers: Mapping[int, HeroAnswer],
    loadout_answers: Mapping[int, LoadoutChoice],
) -> MatchupImportResult:
    """Write the staged matchups and their rules; flush, never commit.

    ``hero_answers`` answers every hero question by its index;
    ``loadout_answers`` answers the loadout questions of the matchups being
    imported (the whole chosen loadout, see ``draft_matchup``). A mapped hero
    that got a plain matchup since the stage is skipped and a picked plan taken
    since is refused (never a ``DuplicateMatchupError``). Every check runs
    before the first write.

    Raises:
        StaleMatchupImportError: the deck has a newer version or another
            loadout choice, or ``database`` is another card data version.
        MatchupImportError: an unanswered or unknown question, a plan picked
            twice or already there, a hero not legal, a variant name that can't
            be used, a loadout answer that does not settle its question.

    """
    loaded = _check_current(session, database, staged)
    taken = {m.key.slot for m in plans.list_matchups(session, loaded.deck)}
    problems: list[str] = []
    targets, skipped = _plan_targets(staged, hero_answers, taken, problems)
    asked = {item.index for item in staged.loadout_questions}
    problems.extend(
        f"matchup {index} has no loadout question"
        for index in sorted(set(loadout_answers) - asked)
    )
    drafts, failed = _drafts(staged.matchups, loaded, loadout_answers, targets)
    problems.extend(failed.values())
    problems.extend(
        f"matchup {draft.name!r}: answer its loadout question"
        for draft in drafts.values()
        if isinstance(draft, LoadoutQuestion)
    )
    if problems:
        raise MatchupImportError(problems)
    created: list[PlanKey] = []
    for index in sorted(targets):
        draft = drafts[index]
        if not isinstance(draft, MatchupDraft):  # checked above
            continue
        for plan in targets[index]:
            _write(session, loaded.deck, draft, plan)
            created.append(plan)
    return MatchupImportResult(
        created=tuple(created),
        skipped=tuple(sorted((*staged.skipped, *skipped), key=lambda s: s.index)),
    )
