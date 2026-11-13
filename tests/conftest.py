"""Shared pytest fixtures."""

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.store.db import DB_ENV_VAR, dispose_engines

if TYPE_CHECKING:
    from collections.abc import Iterator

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


@pytest.fixture(autouse=True)
def _isolated_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """Point the app database at a tmp file so no test touches the user folder."""
    monkeypatch.setenv(DB_ENV_VAR, str(tmp_path / "isolated" / "library.db"))
    yield
    dispose_engines()
