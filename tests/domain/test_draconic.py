"""Tests for the cards that want to be Draconic (``domain/draconic.py``)."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.draconic import (
    DRACONIC_PHRASE,
    WANTS_DRACONIC,
    wants_draconic,
)
from fab_sideboard_companion.engine.tags import inferred_tags
from tests.factories import make_card

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.cards.schema import RawCard


def test_wants_draconic_by_name() -> None:
    assert wants_draconic(make_card("Dragon Power"))
    assert not wants_draconic(make_card("Grow Claws"))
    assert set(WANTS_DRACONIC.values()) == {DRACONIC_PHRASE}


@pytest.mark.slow
def test_table_matches_card_data(downloaded_raw_cards: tuple[RawCard, ...]) -> None:
    """Every listed card has the phrase and isn't Draconic; none is missing."""
    faces = [raw.front for raw in downloaded_raw_cards]
    texts = {face.name: face for face in faces}
    for name, phrase in WANTS_DRACONIC.items():
        face = texts[name]
        assert phrase in face.textbox, name
        assert "Draconic" not in face.typebox, name
    found = {
        face.name
        for face in faces
        if DRACONIC_PHRASE in face.textbox and "Draconic" not in face.typebox
    }
    assert found == set(WANTS_DRACONIC)


@pytest.mark.slow
def test_real_cards_use_fealty(pinned_card_db: CardDatabase) -> None:
    """Every printing of a listed card gets ``token-uses:fealty``."""
    for name in WANTS_DRACONIC:
        cards = pinned_card_db.by_name(name)
        assert cards, name
        for card in cards:
            assert "token-uses:fealty" in inferred_tags(card), card.key
