"""Matchup import from Fabrary: every matchup of a PDF becomes a matchup.

``import_matchups`` writes a decklist registration pdf's matchups and their
hero-specific rules in the caller's transaction (never commits);
``changes/matchup_inbox.py`` drives it when matchups arrive.

Rules (spec "Matchup import from Fabrary", owner decisions):

* A matchup name maps to a plan when it starts with one legal hero's full
  name, alias (the app-wide ones) or short name, else a class or talent,
  and the rest reads as a plan as written (``map_matchup_names``). Names
  reaching one plan: the first in PDF order takes it. Every other name (an
  unclear one, several heroes, a later name reaching a taken plan) becomes a
  matchup without a hero, against its name target
  (``domain.targets.name_target``); a name target already used gets " (2)",
  " (3)", ... Nothing is asked.
* Each matchup becomes one hero-specific rule (``draft_matchup``) plus the
  matchup's turn order, note and fat-deck mark. Every matchup stores its
  Fabrary name (``Matchup.fabrary_name``), so a repeated name keeps it too.
* A matchup that no longer fits the deck imports as far as possible; each
  change is stored in ``Matchup.import_warnings`` and shows as a WARNING.
* An imported plan holds exactly its own rule: the hero's other rules are off
  in it. A built-in variant drops Fabrary's turn order.
* A later import never overwrites or duplicates: a PDF matchup whose name a
  stored matchup came from is skipped (by ``fabrary_name``, not by key, so a
  matchup whose hero was picked since still blocks its name), and a mapped
  name whose plan is stored is skipped.
"""

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.loadout import NeedsChoice, derive_default
from fab_sideboard_companion.domain.matchup import PlanKey
from fab_sideboard_companion.domain.rules import new_rule_id
from fab_sideboard_companion.domain.targets import Target, TargetKind, name_target
from fab_sideboard_companion.engine.deck_resolution import LoadoutChoiceNeededError
from fab_sideboard_companion.importers import ImportFailedError, build_deck
from fab_sideboard_companion.importers.fabrary.matchups import (
    DraftDeck,
    MatchupDraft,
    draft_matchup,
    map_matchup_names,
)
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.models import decode_choice

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.enums import Format
    from fab_sideboard_companion.domain.matchup import Matchup
    from fab_sideboard_companion.importers import ParsedExports
    from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup
    from fab_sideboard_companion.store.models import Deck


class MatchupImportError(ValueError):
    """The matchup import can't go on; ``problems`` lists every reason."""

    def __init__(self, problems: Iterable[str]) -> None:
        """Join the problems into the message."""
        self.problems = tuple(problems)
        super().__init__("; ".join(self.problems))


@dataclass(frozen=True, slots=True)
class SkippedMatchup:
    """A matchup that is not imported: the heroes it stands for, and why.

    A stored Fabrary name can stand for several heroes (one matchup copied to
    several).
    """

    index: int
    name: str
    heroes: tuple[CardKey, ...]
    why: str


ALREADY_THERE = "the deck already has this plan"
NAME_IMPORTED = "already imported from this Fabrary name"


@dataclass(frozen=True, slots=True)
class MatchupImportResult:
    """What an import wrote: the matchups created, and what was skipped."""

    created: tuple[PlanKey, ...]
    skipped: tuple[SkippedMatchup, ...]


def _draft_deck(session: Session, database: CardDatabase, deck: Deck) -> DraftDeck:
    """Load the deck's newest decklist and default loadout.

    Raises:
        MatchupImportError: the deck uses card data of another version.
        LoadoutChoiceNeededError: the default loadout needs a choice first.

    """
    if database.version != deck.card_db_version:
        msg = (
            f"{deck.name} uses card data {deck.card_db_version}, not "
            f"{database.version}; sync the deck first"
        )
        raise MatchupImportError([msg])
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
    return DraftDeck(decklist, derived.loadout, database, deck.format)


def _skip_imported_names(
    matchups: Sequence[FabraryMatchup], stored: Sequence[Matchup]
) -> tuple[list[SkippedMatchup], list[int]]:
    """Skip the PDF matchups whose name a stored matchup was imported from.

    Names compare after stripping (owner decision), a blank one too; every PDF
    matchup with such a name is skipped (``NAME_IMPORTED``), naming the heroes
    that hold it. Returns the skipped ones and the indexes of the rest.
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


def _name_plan(name: str, used: set[CardKey]) -> PlanKey:
    """Return the plan against a free name target of ``name``; mark it used."""
    target = name_target(name)
    key = CardKey(target.name)
    count = 1
    while key in used:
        count += 1
        key = CardKey(Target(TargetKind.NAME, f"{target.value} ({count})").name)
    used.add(key)
    return PlanKey(key)


def _plans(
    session: Session,
    database: CardDatabase,
    deck: Deck,
    matchups: Sequence[FabraryMatchup],
) -> tuple[dict[int, PlanKey], list[SkippedMatchup]]:
    """Return the plan of each matchup to import by index, and the skipped ones."""
    stored = plans.list_matchups(session, deck)
    taken = {matchup.key.slot for matchup in stored}
    skipped, open_indexes = _skip_imported_names(matchups, stored)
    mapping = map_matchup_names(
        [matchups[i].name for i in open_indexes],
        database.heroes(deck.format),
        aliases=repo.get_hero_aliases(session),
        mirror=deck.hero_key,
    )
    reached = {open_indexes[j]: plan for j, plan in (*mapping.mapped, *mapping.shared)}
    found: dict[int, PlanKey] = {}
    used = {matchup.hero for matchup in stored}
    for index in open_indexes:
        plan = reached.get(index)
        if plan is not None and plan.slot in taken:
            heroes = (plan.hero,)
            skipped.append(
                SkippedMatchup(index, matchups[index].name, heroes, ALREADY_THERE)
            )
            continue
        if plan is None or plan.slot in {p.slot for p in found.values()}:
            plan = _name_plan(matchups[index].name, used)
        found[index] = plan
    return found, sorted(skipped, key=lambda item: item.index)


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


def import_matchups(
    session: Session,
    database: CardDatabase,
    deck: Deck,
    matchups: Sequence[FabraryMatchup],
) -> MatchupImportResult:
    """Write ``matchups`` (PDF order) and their rules into the deck; flush, never commit.

    Raises:
        MatchupImportError: the deck uses card data of another version.
        LoadoutChoiceNeededError: the deck's default loadout needs a choice.

    """
    draft_deck = _draft_deck(session, database, deck)
    found, skipped = _plans(session, database, deck, matchups)
    for index, plan in sorted(found.items()):
        _write(session, deck, draft_matchup(matchups[index], draft_deck), plan)
    return MatchupImportResult(
        created=tuple(plan for _, plan in sorted(found.items())),
        skipped=tuple(skipped),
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
