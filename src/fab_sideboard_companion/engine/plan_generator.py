"""What a generator of suggested sideboard plans takes and returns.

A generator reads one deck and one opponent and says which cards come in and go
out, each line labeled with the rule family behind it (``docs/spec.md``
"Suggested sideboard plans"). ``importers.scoring`` compares generators with
real plans. Nothing here knows about stored rules or matchups.
"""

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.enums import Format


@dataclass(frozen=True, slots=True)
class PlanRequest:
    """The deck and the opponent a plan is wanted for.

    ``decklist`` holds the default deck, the default loadout and the sideboard.
    ``opponent`` is a hero, or a class, talent or tag (``domain.targets``).
    """

    decklist: DeckList
    format: Format
    opponent: CardKey


@dataclass(frozen=True, slots=True)
class PlanLine:
    """Copies of one card that one rule family moves.

    Two families may move the same card: their copies add up.
    """

    card: CardKey
    count: int
    family: str

    def __post_init__(self) -> None:
        """Reject a line that moves nothing and a line without a family."""
        if self.count < 1:
            msg = f"a plan line needs at least 1 copy, got {self.count}"
            raise ValueError(msg)
        if not self.family.strip():
            msg = "a plan line needs a rule family"
            raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class GeneratedPlan:
    """The lines of one generated plan.

    ``similar_decks`` is how many real decks the plan was read from, ``None``
    from a generator that doesn't use any.
    """

    cards_in: tuple[PlanLine, ...] = ()
    cards_out: tuple[PlanLine, ...] = ()
    similar_decks: int | None = None


class PlanGenerator(Protocol):
    """Suggests a plan; the same request always gives the same plan."""

    def plan(self, request: PlanRequest) -> GeneratedPlan:
        """Return the cards in and out for the request's opponent."""
        ...


def line_counts(lines: Iterable[PlanLine]) -> Counter[CardKey]:
    """Return the copies per card over all families."""
    counts: Counter[CardKey] = Counter()
    for line in lines:
        counts[line.card] += line.count
    return counts


def plan_problems(request: PlanRequest, plan: GeneratedPlan) -> tuple[str, ...]:
    """Return why the plan can't be played with the deck, by card."""
    deck = request.decklist
    cards_in, cards_out = line_counts(plan.cards_in), line_counts(plan.cards_out)
    problems = [
        f"{key} goes both in and out" for key in sorted(cards_in.keys() & cards_out)
    ]
    for counts, available, what in (
        (cards_in, deck.sideboard, "in, the sideboard has"),
        (cards_out, deck.main + deck.default_loadout, "out, the default deck has"),
    ):
        problems.extend(
            f"{key}: {count} {what} {available[key]}"
            for key, count in sorted(counts.items())
            if count > available[key]
        )
    return tuple(problems)
