"""Fixtures for the store tests."""

from typing import TYPE_CHECKING

import pytest
from sqlalchemy import event
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from fab_sideboard_companion.store.models import Deck

if TYPE_CHECKING:
    from collections.abc import Iterator

    from sqlalchemy import Engine
    from sqlalchemy.engine.interfaces import DBAPIConnection
    from sqlalchemy.pool import ConnectionPoolEntry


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
