"""Shared pytest fixtures."""

from pathlib import Path

import pytest

from fab_sideboard_companion.cards.database import CardDatabase

SAMPLE_CARDS = Path(__file__).parent / "fixtures" / "cards_sample.json"


@pytest.fixture(scope="session")
def card_db() -> CardDatabase:
    """Return the sample card database (``tests/fixtures/cards_sample.json``)."""
    return CardDatabase.from_path(SAMPLE_CARDS)
