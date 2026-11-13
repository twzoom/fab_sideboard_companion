"""Shared pytest fixtures."""

from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import event
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from fab_sideboard_companion.cards.database import DEFAULT_DATA_DIR, CardDatabase
from fab_sideboard_companion.store.db import DB_ENV_VAR, dispose_engines
from fab_sideboard_companion.store.models import Deck

if TYPE_CHECKING:
    from collections.abc import Iterator

    from sqlalchemy import Engine
    from sqlalchemy.engine.interfaces import DBAPIConnection
    from sqlalchemy.pool import ConnectionPoolEntry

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


@pytest.fixture(scope="session")
def pinned_card_db() -> CardDatabase:
    """Return the pinned card database; skip when card.json isn't downloaded.

    Tests using it are marked slow, like every test on the pinned data.
    """
    version = (DEFAULT_DATA_DIR / "VERSION").read_text(encoding="utf-8").strip()
    if not (DEFAULT_DATA_DIR / version / "card.json").is_file():
        pytest.skip("pinned card.json not downloaded (scripts/fetch_cards.py)")
    return CardDatabase.load(version)


@pytest.fixture
def engine() -> Iterator[Engine]:
    """Return an in-memory SQLite engine with the tables and foreign keys on."""
    memory = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )

    @event.listens_for(memory, "connect")
    def _foreign_keys(connection: DBAPIConnection, record: ConnectionPoolEntry) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Deck.metadata.create_all(memory)
    yield memory
    memory.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    """Return a session on the in-memory database."""
    with Session(engine) as db_session:
        yield db_session


@pytest.fixture(autouse=True)
def _isolated_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """Point the app database at a tmp file so no test touches the user folder."""
    monkeypatch.setenv(DB_ENV_VAR, str(tmp_path / "isolated" / "library.db"))
    yield
    dispose_engines()
