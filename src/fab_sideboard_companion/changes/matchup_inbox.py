"""Fabrary matchups that import by themselves, and the ones that wait for you.

A decklist registration pdf's matchups arrive with a new deck or a sync. Each
one whose name maps to a plan is created at once (``matchup_import``); the
rest are stored as entries of the deck (``store/fabrary_inbox.py``) and shown
on the Matchups tab until you resolve or skip them.

Rules (spec "Matchup import from Fabrary", owner decisions):

* Held entries (``hold``) wait for a pending review or an open default
  loadout pick; ``release_held`` imports them once neither is open (it is
  idempotent, so every path that can end one calls it). A discarded review
  drops them (``drop_held``).
* Stored entries are frozen: only matchups arriving in a run are evaluated.
  An entry is never created automatically later, even when its name now maps
  to a plan; the tab asks (``inbox_stage``, Create is disabled for a taken
  plan).
* The automatic step never raises into a deck's creation or a sync: a matchup
  that can't be drafted is stored with its problem (Skip only), and so is the
  whole run when the deck can't take it (card data of another version).
* A name the user skipped never comes back. A matchup deleted after its import
  does: only stored matchups and skipped names block a name.
"""

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from fab_sideboard_companion.changes import matchup_import
from fab_sideboard_companion.changes.matchup_import import (
    HeroQuestion,
    MatchupImportError,
    StagedMatchupImport,
    StageMode,
    confirm_matchup_import,
    narrow,
)
from fab_sideboard_companion.domain.enums import PdfSplitMode
from fab_sideboard_companion.domain.targets import parse_target
from fab_sideboard_companion.engine.deck_resolution import LoadoutChoiceNeededError
from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup
from fab_sideboard_companion.store import fabrary_inbox, pending, repo
from fab_sideboard_companion.store.fabrary_inbox import StoredEntry

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
    from collections.abc import Set as AbstractSet

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.changes.matchup_import import (
        HeroAnswer,
        MatchupImportResult,
        ReadyMatchup,
    )
    from fab_sideboard_companion.changes.sync_stage import StagedChange
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.enums import PlanKind
    from fab_sideboard_companion.domain.loadout import LoadoutChoice
    from fab_sideboard_companion.domain.matchup import PlanKey
    from fab_sideboard_companion.store.models import Deck

SKIPPED_BEFORE = "skipped by you before"
NEEDS_PICK = "pick the default loadout on the Deck tab first"


@dataclass(frozen=True, slots=True)
class SkippedName:
    """A Fabrary matchup name that was not imported, the heroes it stands for, why."""

    name: str
    heroes: tuple[CardKey, ...]
    why: str


@dataclass(frozen=True, slots=True)
class AutoImportResult:
    """What a run did: the plans created, the names skipped, the names waiting."""

    created: tuple[PlanKey, ...] = ()
    skipped: tuple[SkippedName, ...] = ()
    waiting: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class EntryAnswer:
    """The answer to one entry: heroes (or a target) with the plan, and the loadout.

    ``loadout`` answers the entry's loadout question by its index in the stage.
    """

    name: str
    heroes: HeroAnswer
    loadout: Mapping[int, LoadoutChoice]


@dataclass(frozen=True, slots=True)
class Inbox:
    """The Matchups tab's "Needs your input" entries.

    ``staged`` holds the entries that can be answered (all as hero questions,
    keyed by PDF index in ``staged.matchups``); ``problems`` the others by name,
    each with why it can't be drafted (Skip only).
    """

    staged: StagedMatchupImport | None
    problems: tuple[tuple[str, str], ...]

    @property
    def count(self) -> int:
        """Return how many entries wait."""
        shown = len(self.staged.hero_questions) if self.staged else 0
        return shown + len(self.problems)


def _entry(matchup: FabraryMatchup, problem: str | None = None) -> StoredEntry:
    return StoredEntry(matchup.name, matchup.model_dump_json(), problem)


def wants_import(staged: StagedChange) -> bool:
    """Return whether the sync's PDF matchups import: a new deck, or Infer mode.

    The mode is the one this sync saves (the review's pick, else the stored one);
    Keep imports nothing and holds nothing.
    """
    return staged.before is None or staged.split_mode is PdfSplitMode.INFER


def hold(session: Session, deck: Deck, matchups: Iterable[FabraryMatchup]) -> None:
    """Hold the PDF's matchups until ``release_held`` may import them; flush."""
    for matchup in matchups:
        fabrary_inbox.put(session, deck, _entry(matchup), held=True)


def drop_held(session: Session, deck: Deck) -> None:
    """Forget the held matchups (the review they waited for is gone); flush."""
    fabrary_inbox.drop_held(session, deck)


def release_held(
    session: Session, database: CardDatabase, deck: Deck
) -> AutoImportResult | None:
    """Import the held matchups when nothing holds them back; flush, never commit.

    Returns ``None`` when there is nothing held, a review is pending or the
    default loadout needs a pick (the matchups stay held).
    """
    held = fabrary_inbox.list_entries(session, deck, held=True)
    if not held or pending.load_pending(session, deck) is not None:
        return None
    try:
        matchup_import.stage_matchups(session, database, deck.id or 0, ())
    except LoadoutChoiceNeededError:
        return None
    except MatchupImportError:
        pass  # the run below stores every matchup with the problem
    fabrary_inbox.drop_held(session, deck)
    return _intake(
        session,
        database,
        deck,
        [FabraryMatchup.model_validate_json(entry.matchup_json) for entry in held],
    )


def _wait(
    session: Session,
    deck: Deck,
    matchups: Sequence[FabraryMatchup],
    problem: str | None,
) -> AutoImportResult:
    for matchup in matchups:
        fabrary_inbox.put(session, deck, _entry(matchup, problem))
    return AutoImportResult(waiting=tuple(m.name.strip() for m in matchups))


def _intake(
    session: Session,
    database: CardDatabase,
    deck: Deck,
    matchups: Sequence[FabraryMatchup],
) -> AutoImportResult:
    """Create the matchups whose name maps to a plan, store the rest."""
    known = fabrary_inbox.skipped_names(session, deck)
    gone = tuple(
        SkippedName(m.name.strip(), (), SKIPPED_BEFORE)
        for m in matchups
        if m.name.strip() in known
    )
    fresh = [m for m in matchups if m.name.strip() not in known]
    if not fresh:
        return AutoImportResult(skipped=gone)
    try:
        staged = matchup_import.stage_matchups(
            session, database, deck.id or 0, fresh, StageMode.ARRIVING
        )
    except (MatchupImportError, LoadoutChoiceNeededError) as error:
        stored = _wait(session, deck, fresh, str(error))
        return AutoImportResult(skipped=gone, waiting=stored.waiting)
    now = [item.index for item in staged.ready if item.draft is not None]
    created = ()
    refused: list[int] = []
    if now:
        try:
            result = confirm_matchup_import(
                session,
                database,
                narrow(staged, now),
                hero_answers={},
                loadout_answers={},
            )
        except MatchupImportError as error:
            for index in now:
                fabrary_inbox.put(
                    session, deck, _entry(staged.matchups[index], str(error))
                )
            refused, now = now, []
        else:
            created = result.created
    for index in now:
        fabrary_inbox.remove(session, deck, staged.matchups[index].name)
    waiting = [
        *(item.index for item in staged.ready if item.draft is None),
        *(question.index for question in staged.hero_questions),
    ]
    for index in sorted(waiting):
        fabrary_inbox.put(session, deck, _entry(staged.matchups[index]))
    for failure in staged.failed:
        fabrary_inbox.put(
            session, deck, _entry(staged.matchups[failure.index], failure.problem)
        )
    skipped = tuple(
        SkippedName(item.name.strip(), item.heroes, item.why) for item in staged.skipped
    )
    names = (
        *(
            staged.matchups[index].name.strip()
            for index in sorted([*waiting, *refused])
        ),
        *(failure.name.strip() for failure in staged.failed),
    )
    return AutoImportResult(created, (*gone, *skipped), names)


def _ready_question(
    item: ReadyMatchup, taken: AbstractSet[tuple[CardKey, PlanKind, str]]
) -> HeroQuestion:
    """Return a stored entry's mapped plan as a question preselecting it."""
    plan = item.plan
    free = plan.slot not in taken
    is_target = parse_target(plan.hero.name) is not None
    return HeroQuestion(
        item.index,
        item.name,
        (plan.hero,) if free and not is_target else (),
        item.draft,
        plan.kind,
        plan.name,
        target=plan.hero if free and is_target else None,
        name_guess=item.name_guess,
    )


def inbox_stage(session: Session, database: CardDatabase, deck: Deck) -> Inbox:
    """Stage the deck's stored entries for the Matchups tab; save nothing.

    Every entry that can be drafted becomes a hero question (a name that maps
    to a plan preselects its hero or target and kind unless that plan is
    taken). The matchups one ``resolve_entry`` call writes are those of one
    entry.
    """
    entries = fabrary_inbox.list_entries(session, deck)
    problems = [(e.name, e.problem) for e in entries if e.problem is not None]
    matchups = [
        FabraryMatchup.model_validate_json(e.matchup_json)
        for e in entries
        if e.problem is None
    ]
    if not matchups:
        return Inbox(None, tuple(problems))
    try:
        staged = matchup_import.stage_matchups(
            session, database, deck.id or 0, matchups, StageMode.INBOX
        )
    except (MatchupImportError, LoadoutChoiceNeededError) as error:
        reason = (
            NEEDS_PICK if isinstance(error, LoadoutChoiceNeededError) else str(error)
        )
        problems += [(m.name, reason) for m in matchups]
        return Inbox(None, tuple(problems))
    taken = {key.slot for key in staged.taken}
    asked = [_ready_question(item, taken) for item in staged.ready]
    questions = sorted((*staged.hero_questions, *asked), key=lambda q: q.index)
    problems += [(failure.name, failure.problem) for failure in staged.failed]
    return Inbox(
        replace(staged, ready=(), hero_questions=tuple(questions)), tuple(problems)
    )


def resolve_entry(
    session: Session,
    database: CardDatabase,
    staged: StagedMatchupImport,
    answer: EntryAnswer,
) -> MatchupImportResult:
    """Create the matchups of one entry from the answer; flush, never commit.

    Raises:
        MatchupImportError: no such entry, no hero picked, or as
            ``confirm_matchup_import``.
    """
    name = answer.name.strip()
    index = next(
        (i for i, m in enumerate(staged.matchups) if m.name.strip() == name), None
    )
    if index is None or not answer.heroes.heroes:
        msg = f"pick heroes or a target for {name!r}, or skip it"
        raise MatchupImportError([msg])
    result = confirm_matchup_import(
        session,
        database,
        narrow(staged, [index]),
        hero_answers={index: answer.heroes},
        loadout_answers=answer.loadout,
    )
    deck = repo.get_deck(session, staged.deck_id)
    fabrary_inbox.remove(session, deck, name)
    return result


def skip_entry(session: Session, deck: Deck, name: str) -> None:
    """Skip the entry for good (its name never comes back); flush."""
    fabrary_inbox.skip(session, deck, name)
