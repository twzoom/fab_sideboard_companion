"""Shared pytest fixtures."""

from pathlib import Path

import pytest

from fab_sideboard_companion.cards.database import CardDatabase

SAMPLE_CARDS = Path(__file__).parent / "fixtures" / "cards_sample.json"
SAMPLE_LEGALITY = Path(__file__).parent / "fixtures" / "legality_sample.json"


@pytest.fixture(scope="session")
def card_db() -> CardDatabase:
    """Return the sample card database with the sample vault legality.

    Cards from ``tests/fixtures/cards_sample.json``; legality and bans from
    ``tests/fixtures/legality_sample.json`` (entries copied from the pinned
    vault snapshot).
    """
    return CardDatabase.from_path(SAMPLE_CARDS, SAMPLE_LEGALITY)
