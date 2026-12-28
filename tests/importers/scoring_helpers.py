"""A small scoring set deck, shared by the scoring set's tests."""

import datetime as dt

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format, Pitch, TurnOrder
from fab_sideboard_companion.importers.scoring.reading import ReadDeck
from fab_sideboard_companion.importers.scoring.schema import (
    CardCount,
    ScoringDeck,
    ScoringMatchup,
    Split,
    SplitKind,
)

DORINTHEA = CardKey("Dorinthea Ironsong")
GRAVY = CardKey("Gravy Bones, Shipwrecked Looter")
SINK = CardKey("Sink Below", Pitch.RED)
STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)
PARRY_BLADE = CardKey("Parry Blade")
TALISHAR = CardKey("Talishar, the Lost Prince")


def cards(key: CardKey, count: int = 1) -> tuple[CardCount, ...]:
    """Build a card list of one card."""
    return (CardCount(card=key, count=count),)


def small_deck() -> ScoringDeck:
    """Build an exact deck: 3 cards, 2 in the sideboard, one plan of 3 cards."""
    return ScoringDeck(
        version=1,
        split=Split(kind=SplitKind.EXACT),
        main=cards(SINK, 3),
        default_loadout=cards(TALISHAR),
        side_cards=cards(STEELBLADE, 2),
        side_equipment=cards(PARRY_BLADE),
        matchups=(
            ScoringMatchup(
                opponent=GRAVY,
                turn_order=TurnOrder.SECOND,
                deck_size=3,
                cards_in=(*cards(STEELBLADE, 2), *cards(PARRY_BLADE)),
                cards_out=(*cards(SINK, 2), *cards(TALISHAR)),
            ),
        ),
    )


def read_deck(deck: ScoringDeck | None = None) -> ReadDeck:
    """Build an importer's result around ``deck`` (default ``small_deck``)."""
    return ReadDeck(
        hero=DORINTHEA,
        format=Format.CC,
        updated=dt.date(2026, 1, 5),
        deck=deck or small_deck(),
        notes=("matchup 'Some Player': no clear opponent; left out",),
    )
