"""Shared pytest fixtures."""

import sys
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import event
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from fab_sideboard_companion.cards import overrides
from fab_sideboard_companion.cards.database import (
    CARD_FILE,
    DEFAULT_DATA_DIR,
    CardDatabase,
    CardDataMissingError,
    installed_version,
)
from fab_sideboard_companion.cards.schema import load_raw_cards
from fab_sideboard_companion.domain.enums import Format
from fab_sideboard_companion.paths import HOME_VARIABLE, SCORING_VARIABLE
from fab_sideboard_companion.store import throwaway_db
from fab_sideboard_companion.store.db import DB_ENV_VAR, dispose_engines
from fab_sideboard_companion.store.models import Deck
from tests.factories import hero_texts_of, no_card_data

# The services' fixtures, shared by the services, API and browser tests.
pytest_plugins = ["tests.services.library_helpers"]

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping
    from types import SimpleNamespace

    from sqlalchemy import Engine
    from sqlalchemy.engine.interfaces import DBAPIConnection
    from sqlalchemy.pool import ConnectionPoolEntry

    from fab_sideboard_companion.cards.schema import RawCard

SAMPLE_CARDS = Path(__file__).parent / "fixtures" / "cards_sample.csv"
SAMPLE_LEGALITY = Path(__file__).parent / "fixtures" / "legality_sample.json"


@pytest.fixture(scope="session")
def card_db() -> CardDatabase:
    """Return the sample card database with the sample legality lists.

    Cards from ``tests/fixtures/cards_sample.csv`` (real English rows of the
    card vault CSV); legality and bans from ``tests/fixtures/legality_sample.json``
    (hand-made policy lists and release dates for these cards).
    """
    return CardDatabase.from_path(SAMPLE_CARDS, SAMPLE_LEGALITY)


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Mark downloaded data before pytest evaluates its marker expression."""
    for item in items:
        # fixturenames includes dependencies of higher-level fixtures.
        if isinstance(item, pytest.Function) and {
            "pinned_card_db",
            "downloaded_raw_cards",
        }.intersection(item.fixturenames):
            item.add_marker(pytest.mark.local_only)


@pytest.fixture(scope="session")
def pinned_card_db() -> CardDatabase:
    """Return the downloaded card database; skip when it isn't downloaded.

    Tests using it are marked slow, like every test on the real data. The data
    changes with each download, so they check invariants, never exact counts.
    """
    try:
        return CardDatabase.load(installed_version())
    except CardDataMissingError:
        no_card_data()


@pytest.fixture(scope="session")
def downloaded_raw_cards() -> tuple[RawCard, ...]:
    """Return the downloaded CSV's raw rows, read and validated once per session.

    Read-only use. Skips (or fails with ``FAB_REQUIRE_CARD_DATA=1``) when the
    data isn't downloaded.
    """
    try:
        path = DEFAULT_DATA_DIR / installed_version() / CARD_FILE
    except CardDataMissingError:
        no_card_data()
    if not path.is_file():
        no_card_data()
    return tuple(load_raw_cards(path))


@pytest.fixture(scope="session")
def downloaded_hero_texts(
    downloaded_raw_cards: tuple[RawCard, ...],
) -> Mapping[str, str]:
    """Return the downloaded hero names mapped to their text (read-only)."""
    return MappingProxyType(hero_texts_of(downloaded_raw_cards))


CINDRA = "Cindra, Dracai of Retribution"
"""The hero of the Cindra export fixtures."""

CC_FIXTURE_CARDS = frozenset(
    {
        CINDRA,
        "Kunai of Retribution",
        "Zyggy Starlight",
        "Levia, Shadowborn Abomination",
        "Gravy Bones, Shipwrecked Looter",
        "Marlynn, Treasure Hunter",
        "Puffin, Hightail",
    }
)
"""The hero (and for Cindra the weapon) of every CC fixture deck."""


@pytest.fixture(scope="session")
def pdf_card_db(pinned_card_db: CardDatabase) -> CardDatabase:
    """Return the downloaded card data with the fixture decks' heroes in CC.

    The PDF fixtures are CC decks of heroes that may have become Living Legends
    since. A decklist registration pdf alone of such a hero is inferred as Living
    Legend, and the cards are no longer CC legal, which is not what those tests are
    about. Here those heroes and their weapon (``CC_FIXTURE_CARDS``) are CC legal
    again, as in the data the fixtures were exported with (so a PDF alone leaves CC
    or LL open). Add a hero here when a new CC fixture deck's hero retires.
    """
    cards = {
        card.key: card.model_copy(
            update={
                "legality": card.legality | {Format.CC: True},
                "living_legend": False,
            }
        )
        if card.key.name in CC_FIXTURE_CARDS
        else card
        for card in pinned_card_db
    }
    return CardDatabase(cards, version=pinned_card_db.version)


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
    """Point the app database at a tmp file so no test touches the user folder.

    Never ``delenv`` it in a fixture: a test that must show an explicit path wins
    sets the variable to a sentinel and asserts that file is not created.
    """
    monkeypatch.setenv(DB_ENV_VAR, str(tmp_path / "isolated" / "library.db"))
    yield
    dispose_engines()


@pytest.fixture(autouse=True)
def _isolated_overrides(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the legality override file at a missing tmp file.

    The owner's ``data/legality_overrides.toml`` must not change test results.
    Every consumer reads this one global when it loads, so patching it covers
    the app and the fetch script.
    """
    missing = tmp_path / "isolated" / overrides.OVERRIDES_FILE
    monkeypatch.setattr(overrides, "DEFAULT_OVERRIDES_FILE", missing)


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the app's root folder at an empty tmp folder.

    Only ``paths`` calls read it (``tools_dir``, ``scoring_dir``); the card data and override
    constants are fixed at import, and tests patch those names. The scoring set
    follows it once its own variable is gone.
    """
    monkeypatch.setenv(HOME_VARIABLE, str(tmp_path / "isolated-home"))
    monkeypatch.delenv(SCORING_VARIABLE, raising=False)


@pytest.fixture
def throwaway_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[SimpleNamespace]:
    """Give ``store.throwaway_db`` fresh process state in this test's tmp folder.

    Its exit cleanup is recorded in ``.calls`` instead of a real ``atexit``
    handler; the folder (if made) is removed at teardown.
    """
    calls: list[object] = []
    state = throwaway_db.new_state(base=tmp_path, register=calls.append)
    state.calls = calls
    monkeypatch.setitem(vars(sys), throwaway_db.STATE_NAME, state)
    yield state
    throwaway_db.remove_own_folder()
