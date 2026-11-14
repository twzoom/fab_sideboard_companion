"""Fixtures for the UI tests: the services on the sample card data."""

import sys
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.ui import services

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from sqlalchemy import Engine

SAMPLE_VERSION = "sample-1"


@pytest.fixture(autouse=True)
def _app_argv(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Give the app no script arguments, and a fresh ``--test-db`` holder.

    In tests ``sys.argv`` is pytest's own (the app would refuse it as unknown
    arguments). Any test database goes in this test's tmp folder.
    """
    monkeypatch.setattr(sys, "argv", ["app.py"])
    monkeypatch.setattr(
        services, "_TEST_DATABASE", services._TestDatabase(base=tmp_path)
    )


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


def _text_export(
    *, name: str = "Test deck", arena: str = "1x Talishar, the Lost Prince"
) -> str:
    return f"""Name: {name}
Hero: Dorinthea Ironsong
Format: Classic Constructed

Arena cards
{arena}

Deck cards
3x Sink Below (red)
2x Glistening Steelblade (yellow)
2x Blood on Her Hands (yellow)
1x Hala Goldenhelm

See the full deck @ https://fabrary.net/decks/01ARZ3NDEKTSV4RRFFQ69G5FAV
"""


@pytest.fixture(scope="session")
def text_export() -> Callable[..., str]:
    """Return a builder of Dorinthea text exports of sample cards.

    Keywords ``name`` and ``arena`` (the Arena cards lines); the footer holds
    the placeholder deck link. A fixture, not a helper module: pyrefly can't
    resolve imports between test modules (no import root for ``tests``).
    """
    return _text_export
