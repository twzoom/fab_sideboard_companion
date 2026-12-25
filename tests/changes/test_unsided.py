"""Tests for reading an ``UnsidedReport`` again."""

from collections import Counter
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes.unsided import current_report
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.importers.fabrary.deck import UnsidedReport
from tests.changes.sync_helpers import (
    BLOOD,
    DORINTHEA,
    HALA,
    SINK,
    STEELBLADE,
    VERSION,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.domain.cards import CardKey


@pytest.fixture(scope="module")
def db(card_db: CardDatabase) -> CardDatabase:
    return CardDatabase({card.key: card for card in card_db}, version=VERSION)


@pytest.mark.parametrize("default", [6, None])
def test_report_after_a_move(db: CardDatabase, default: int | None) -> None:
    """Moved copies leave the report; the surplus falls by every card moved.

    The deck has 8 deck cards in main; Glistening Steelblade is a card some
    matchup mentions.
    """

    def surplus(left: int) -> int | None:
        return None if default is None else left

    report = UnsidedReport(surplus(2), default, ((BLOOD, 2), (HALA, 1)))
    main = Counter({SINK: 3, STEELBLADE: 2, BLOOD: 2, HALA: 1})

    def now(moved: dict[CardKey, int]) -> UnsidedReport | None:
        out = Counter(moved)
        deck = DeckList(DORINTHEA, db, main=main - out, side_cards=out)
        return current_report(report, deck)

    assert now({}) == report
    left = ((BLOOD, 1), (HALA, 1))
    assert now({BLOOD: 1}) == UnsidedReport(surplus(1), default, left)
    assert now({BLOOD: 1, STEELBLADE: 1}) == UnsidedReport(surplus(0), default, left)
    assert now({BLOOD: 2, STEELBLADE: 1, HALA: 1}) is None
    assert current_report(None, DeckList(DORINTHEA, db, main=main)) is None
