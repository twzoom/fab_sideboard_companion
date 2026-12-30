"""Compare generated plans with the real plans of the scoring set.

Everything counts copies and sums over matchups, so a matchup with many swaps
weighs more than one with few. Precision is the share of the suggested copies
that the player also moves, recall the share of the player's copies that were
suggested; each is ``None`` when there is nothing to divide by.
"""

from collections import Counter
from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.tags import CARD_ROLE
from fab_sideboard_companion.engine.plan_generator import (
    PlanRequest,
    line_counts,
    plan_problems,
)
from fab_sideboard_companion.engine.tags import inferred_tags
from fab_sideboard_companion.importers.scoring.parts import (
    Part,
    learning_pool,
    part_of,
)
from fab_sideboard_companion.importers.scoring.schema import SplitKind, counts_of

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.enums import TurnOrder
    from fab_sideboard_companion.engine.plan_generator import GeneratedPlan, PlanLine
    from fab_sideboard_companion.importers.scoring.baselines import GeneratorMaker
    from fab_sideboard_companion.importers.scoring.folder import LoadedDeck
    from fab_sideboard_companion.importers.scoring.schema import ScoringMatchup

type RolesOf = Callable[[CardKey], frozenset[str]]

ROLE_PREFIXES: frozenset[str] = frozenset({CARD_ROLE})
"""The prefixes of the inferred tags that say what a card is good for.

Without one, role scores are left out. A test fails when
``domain.tags.PREFIXES`` gets a prefix that is not decided here.
"""


def card_roles(database: CardDatabase) -> RolesOf | None:
    """Return the lookup of a card's role tags, ``None`` without role prefixes."""
    if not ROLE_PREFIXES:
        return None

    @cache
    def roles(key: CardKey) -> frozenset[str]:
        tags = inferred_tags(database.get(key))
        return frozenset(tag for tag in tags if tag.partition(":")[0] in ROLE_PREFIXES)

    return roles


class GeneratorError(ValueError):
    """A generator returned a plan the deck can't play: a bug in the generator."""


@dataclass(frozen=True, slots=True)
class Tally:
    """Copies suggested, copies the player moves, and copies in both."""

    suggested: int = 0
    real: int = 0
    right: int = 0

    def __add__(self, other: Tally) -> Tally:
        """Add up two tallies."""
        return Tally(
            self.suggested + other.suggested,
            self.real + other.real,
            self.right + other.right,
        )

    @property
    def precision(self) -> float | None:
        """The share of the suggested copies that is right."""
        return self.right / self.suggested if self.suggested else None

    @property
    def recall(self) -> float | None:
        """The share of the real copies that was suggested."""
        return self.right / self.real if self.real else None


@dataclass(frozen=True, slots=True)
class Sides:
    """The tallies of the cards in and the cards out."""

    cards_in: Tally = Tally()
    cards_out: Tally = Tally()

    def __add__(self, other: Sides) -> Sides:
        """Add up both sides."""
        return Sides(self.cards_in + other.cards_in, self.cards_out + other.cards_out)


@dataclass(frozen=True, slots=True)
class MissedSwap:
    """Copies the player moves that no rule family suggested."""

    opponent: CardKey
    card: CardKey
    goes_in: bool
    count: int


@dataclass(frozen=True, slots=True)
class MatchupScore:
    """One real plan against the generated one.

    ``roles`` compares the role tags of the moved copies instead of the cards:
    each copy counts once for each of its roles, a card without one not at all.
    ``families`` holds the tallies by rule family; ``real`` is the whole plan's.
    """

    file: str
    hero: CardKey
    opponent: CardKey
    turn_order: TurnOrder | None
    cards: Sides
    roles: Sides
    families: Mapping[str, Sides]
    missed: tuple[MissedSwap, ...]
    similar_decks: int | None


@dataclass(frozen=True, slots=True)
class SetScore:
    """The scores of one part of the set, in the set's order.

    ``left_out`` counts the part's decks that were not scored, by their split.
    """

    part: Part
    decks: int
    left_out: Mapping[SplitKind, int]
    all_splits: bool
    has_roles: bool
    matchups: tuple[MatchupScore, ...]

    @property
    def cards(self) -> Sides:
        """The overall card tallies."""
        return sum((matchup.cards for matchup in self.matchups), Sides())

    @property
    def roles(self) -> Sides:
        """The overall role tallies."""
        return sum((matchup.roles for matchup in self.matchups), Sides())

    @property
    def families(self) -> dict[str, Sides]:
        """The tallies by rule family, by name; ``real`` counts every matchup.

        So a family's recall is its share of all the player's swaps, also of
        matchups where it suggested nothing.
        """
        found: dict[str, Sides] = {}
        for matchup in self.matchups:
            for family, sides in matchup.families.items():
                found[family] = found.get(family, Sides()) + sides
        whole = self.cards
        return {
            family: Sides(
                _with_real(found[family].cards_in, whole.cards_in.real),
                _with_real(found[family].cards_out, whole.cards_out.real),
            )
            for family in sorted(found)
        }


def _with_real(tally: Tally, real: int) -> Tally:
    return Tally(tally.suggested, real, tally.right)


def _tally[T](suggested: Counter[T], real: Counter[T]) -> Tally:
    return Tally(suggested.total(), real.total(), (suggested & real).total())


def _role_counts(cards: Counter[CardKey], roles: RolesOf | None) -> Counter[str]:
    counts: Counter[str] = Counter()
    if roles is not None:
        for key, count in cards.items():
            for role in roles(key):
                counts[role] += count
    return counts


def _family_tallies(
    lines: Iterable[PlanLine], real: Counter[CardKey]
) -> dict[str, Tally]:
    """Return the tallies by family; right copies go to the first line that has them."""
    left = Counter(real)
    found: dict[str, Tally] = {}
    for line in lines:
        right = min(line.count, left[line.card])
        left[line.card] -= right
        tally = Tally(line.count, real.total(), right)
        before = found.get(line.family, Tally())
        found[line.family] = _with_real(before + tally, real.total())
    return found


def _missed(
    opponent: CardKey,
    suggested: Counter[CardKey],
    real: Counter[CardKey],
    *,
    goes_in: bool,
) -> tuple[MissedSwap, ...]:
    return tuple(
        MissedSwap(opponent, key, goes_in, count)
        for key, count in sorted((real - suggested).items())
    )


def score_matchup(
    deck: LoadedDeck,
    matchup: ScoringMatchup,
    plan: GeneratedPlan,
    roles: RolesOf | None,
) -> MatchupScore:
    """Compare one real plan with the generated one."""
    real_in, real_out = counts_of(matchup.cards_in), counts_of(matchup.cards_out)
    plan_in, plan_out = line_counts(plan.cards_in), line_counts(plan.cards_out)
    families_in = _family_tallies(plan.cards_in, real_in)
    families_out = _family_tallies(plan.cards_out, real_out)
    return MatchupScore(
        file=deck.entry.file,
        hero=deck.entry.hero,
        opponent=matchup.opponent,
        turn_order=matchup.turn_order,
        cards=Sides(_tally(plan_in, real_in), _tally(plan_out, real_out)),
        roles=Sides(
            _tally(_role_counts(plan_in, roles), _role_counts(real_in, roles)),
            _tally(_role_counts(plan_out, roles), _role_counts(real_out, roles)),
        ),
        families={
            family: Sides(
                families_in.get(family, Tally(real=real_in.total())),
                families_out.get(family, Tally(real=real_out.total())),
            )
            for family in sorted(families_in.keys() | families_out)
        },
        missed=(
            *_missed(matchup.opponent, plan_in, real_in, goes_in=True),
            *_missed(matchup.opponent, plan_out, real_out, goes_in=False),
        ),
        similar_decks=plan.similar_decks,
    )


def _score_deck(
    deck: LoadedDeck,
    decks: Iterable[LoadedDeck],
    maker: GeneratorMaker,
    roles: RolesOf | None,
) -> Iterable[MatchupScore]:
    generator = maker(learning_pool(deck, decks))
    for matchup in deck.deck.matchups:
        request = PlanRequest(deck.decklist, deck.entry.format, matchup.opponent)
        plan = generator.plan(request)
        problems = plan_problems(request, plan)
        if problems:
            where = f"{deck.entry.file} against {matchup.opponent}"
            msg = f"The generated plan does not fit {where}: {'; '.join(problems)}"
            raise GeneratorError(msg)
        yield score_matchup(deck, matchup, plan, roles)


def _is_exact(deck: LoadedDeck) -> bool:
    return deck.deck.split.kind is SplitKind.EXACT


def score_set(
    decks: Iterable[LoadedDeck],
    maker: GeneratorMaker,
    *,
    part: Part = Part.TUNING,
    all_splits: bool = False,
    roles: RolesOf | None = None,
) -> SetScore:
    """Score a generator on every plan of one part of the set.

    Decks whose split isn't exact are neither scored nor learned from, unless
    ``all_splits``: a wrong split shows as swaps the player never made.

    Raises:
        GeneratorError: a generated plan doesn't fit its deck.

    """
    decks = tuple(decks)
    usable = tuple(deck for deck in decks if all_splits or _is_exact(deck))
    scored = [deck for deck in usable if part_of(deck) is part]
    left_out = Counter(
        deck.deck.split.kind
        for deck in decks
        if part_of(deck) is part and not (all_splits or _is_exact(deck))
    )
    return SetScore(
        part=part,
        decks=len(scored),
        left_out=left_out,
        all_splits=all_splits,
        has_roles=roles is not None,
        matchups=tuple(
            score
            for deck in scored
            for score in _score_deck(deck, usable, maker, roles)
        ),
    )
