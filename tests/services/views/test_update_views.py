"""Tests for the update review's view (``services/views/update_views.py``)."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.changes.diff import diff
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.services.views import update_views

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase

HERO = CardKey("Dorinthea Ironsong")
SINK = CardKey("Sink Below", Pitch.RED)
BLOOD = CardKey("Blood on Her Hands", Pitch.YELLOW)


def test_change_groups_slice_the_summary(db: CardDatabase) -> None:
    approved = DeckList(HERO, db, main={SINK: 3})
    changed = DeckList(HERO, db, main={SINK: 2, BLOOD: 1}, side_cards={SINK: 1})
    groups = update_views.change_groups(diff(approved, changed))
    assert [(g.title, len(g.lines)) for g in groups] == [("Added", 1), ("Moved", 1)]
    assert BLOOD.name in groups[0].lines[0]


def test_no_change_has_no_groups(db: CardDatabase) -> None:
    approved = DeckList(HERO, db, main={SINK: 3})
    assert update_views.change_groups(diff(approved, approved)) == ()
