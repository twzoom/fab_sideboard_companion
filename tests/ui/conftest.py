"""Fixtures for the UI tests: the services on the sample card data."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.ui import services

if TYPE_CHECKING:
    from sqlalchemy import Engine

SAMPLE_VERSION = "sample-1"


@pytest.fixture(scope="session")
def db(card_db: CardDatabase) -> CardDatabase:
    """Return the sample card database with a version, as ``load`` gives it."""
    return CardDatabase({card.key: card for card in card_db}, version=SAMPLE_VERSION)


@pytest.fixture
def library(
    monkeypatch: pytest.MonkeyPatch, engine: Engine, db: CardDatabase
) -> services.Library:
    """Point the services at the in-memory database and the sample cards."""
    found = services.Library(engine, db)
    monkeypatch.setattr(services, "library", lambda: found)
    return found
