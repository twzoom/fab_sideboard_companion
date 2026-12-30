"""What the scoring set's importers share: their result, error and opponent names."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import PlanKind, TurnOrder
from fab_sideboard_companion.domain.targets import Target, TargetKind
from fab_sideboard_companion.importers.fabrary.matchups import read_plan
from fab_sideboard_companion.importers.scoring.schema import (
    ARCHETYPES,
    ScoringDeck,
    card_list,
)

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Iterable, Mapping, Sequence

    from fab_sideboard_companion.domain.cards import Card
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.enums import Format
    from fab_sideboard_companion.domain.hero_names import HeroAliases
    from fab_sideboard_companion.importers.scoring.schema import ScoringMatchup, Split

_TURN_ORDERS = {PlanKind.FIRST: TurnOrder.FIRST, PlanKind.SECOND: TurnOrder.SECOND}


class ScoringImportError(ValueError):
    """A deck can't go into the scoring set; ``problems`` lists every reason.

    ``notes`` are as in ``ReadDeck``: they may name people, so they are not in
    the message, which a caller may log. A typed guide's problems quote its text.
    """

    def __init__(self, problems: Sequence[str], notes: Sequence[str] = ()) -> None:
        """Join the problems into the message."""
        self.problems = tuple(problems)
        self.notes = tuple(notes)
        super().__init__("\n".join(problems))


@dataclass(frozen=True, slots=True)
class ReadDeck:
    """A deck read for the scoring set (``folder.add_deck`` stores it).

    ``notes`` say what was left out or looks odd. They may quote matchup names,
    which can name people: show them, never store or log them.
    """

    hero: CardKey
    format: Format
    updated: dt.date
    deck: ScoringDeck
    notes: tuple[str, ...] = ()


def scoring_deck(
    decklist: DeckList,
    split: Split,
    matchups: Iterable[ScoringMatchup],
    *,
    unknown_equipment: Mapping[CardKey, int] | None = None,
) -> ScoringDeck:
    """Return the deck file of a decklist and its plans."""
    return ScoringDeck(
        version=1,
        split=split,
        main=card_list(decklist.main),
        default_loadout=card_list(decklist.default_loadout),
        unknown_equipment=card_list(unknown_equipment or {}),
        side_cards=card_list(decklist.side_cards),
        side_equipment=card_list(decklist.side_equipment),
        demi_heroes=card_list(decklist.demi_heroes),
        matchups=tuple(matchups),
    )


class Opponent(NamedTuple):
    """Who a matchup name stands for, and the turn order it names."""

    key: CardKey
    turn_order: TurnOrder | None = None


def read_opponent(
    name: str, heroes: Sequence[Card], *, aliases: HeroAliases, mirror: CardKey
) -> Opponent | None:
    """Return the opponent a matchup name clearly stands for, else ``None``.

    A hero of ``heroes``, a class or a talent, read as in the matchup import
    (``read_plan``; ``mirror`` is the deck's own hero), else a word of
    ``ARCHETYPES`` and nothing else ("Aggro???": Fabrary prints an icon as question
    marks). The name of a custom plan is dropped: it may name a person.
    """
    plan = read_plan(name, heroes, aliases=aliases, mirror=mirror)
    if plan is not None:
        return Opponent(plan.hero, _TURN_ORDERS.get(plan.kind))
    word = "-".join(name.rstrip("? ").casefold().split())
    if word in ARCHETYPES:
        return Opponent(CardKey(Target(TargetKind.TAG, word).name))
    return None
