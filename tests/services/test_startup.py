"""Tests of the startup problems: database, test database, card data and its update."""

import sqlite3
import threading
import time
from contextlib import closing
from typing import TYPE_CHECKING

import pytest
import sqlalchemy as sa
from sqlmodel import SQLModel

from fab_sideboard_companion import services
from fab_sideboard_companion.cards.database import CardDataMissingError
from fab_sideboard_companion.cards.legality import OverrideError
from fab_sideboard_companion.cards.schema import CardDataError
from fab_sideboard_companion.services import startup
from fab_sideboard_companion.services.options import AppOptions
from fab_sideboard_companion.services.startup import ProblemCode
from fab_sideboard_companion.store import db as store_db

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path


@pytest.fixture(autouse=True)
def _fresh_caches() -> Iterator[None]:
    """Forget the upgrades and the remembered problems of other tests."""
    startup._opened.clear()
    services.core._upgraded.clear()
    yield
    startup._opened.clear()
    services.core._upgraded.clear()


def _library_file(build: Callable[[Path], object]) -> None:
    path = store_db.resolve_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    build(path)


def test_no_problem(library: services.core.Library) -> None:
    assert startup.startup_problem() is None
    status = startup.app_status()
    assert status.problem is None
    assert status.database == startup.LIBRARY
    assert status.path == store_db.resolve_db_path()
    assert status.card_data == "sample-1"
    assert (status.note, status.backup) == (None, None)


def _too_new(path: Path) -> None:
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(32))")
        connection.execute("INSERT INTO alembic_version VALUES ('zzz')")
        connection.commit()


def test_database_too_new(library: services.core.Library) -> None:
    _library_file(_too_new)
    problem = startup.startup_problem()
    assert problem is not None
    assert problem.code is ProblemCode.DATABASE
    assert "newer version" in problem.message
    assert problem.backup is None
    assert "start the app again" in problem.hint.lower()
    assert startup.app_status().card_data is None


def _unversioned(path: Path) -> None:
    engine = sa.create_engine(f"sqlite:///{path.as_posix()}")
    SQLModel.metadata.create_all(engine)
    engine.dispose()


def test_unversioned_database(library: services.core.Library) -> None:
    _library_file(_unversioned)
    problem = startup.startup_problem()
    assert problem is not None
    assert problem.code is ProblemCode.DATABASE


def test_file_that_is_not_a_database(library: services.core.Library) -> None:
    _library_file(lambda path: path.write_bytes(b"not a database" * 100))
    problem = startup.startup_problem()
    assert problem is not None
    assert problem.code is ProblemCode.DATABASE


def test_failed_upgrade_is_tried_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, library: services.core.Library
) -> None:
    calls: list[str] = []

    def upgrade(path: str) -> None:
        backup = tmp_path / f"library.db.{len(calls)}.bak"
        backup.write_bytes(b"")
        calls.append(path)
        msg = "the upgrade failed"
        raise store_db.DatabaseUpgradeError(msg, backup)

    monkeypatch.setattr(services.core, "upgrade_database", upgrade)
    problems = [startup.startup_problem() for _ in range(3)]
    assert len(calls) == 1
    assert len(list(tmp_path.glob("*.bak"))) == 1
    assert problems[0] == problems[2]
    assert problems[0] is not None
    assert problems[0].backup == tmp_path / "library.db.0.bak"
    assert "Keep the backup file." in problems[0].hint
    assert startup.app_status().backup == problems[0].backup


def test_missing_card_data_then_fetched(
    monkeypatch: pytest.MonkeyPatch, library: services.core.Library
) -> None:
    missing = CardDataMissingError("Run uv run python scripts/fetch_cards.py")

    def load() -> None:
        raise missing

    monkeypatch.setattr(services.core, "load_card_data", load)
    problem = startup.startup_problem()
    assert problem is not None
    assert problem.code is ProblemCode.CARD_DATA
    assert problem.message == str(missing)
    assert problem.hint.startswith("Decks can't be read")
    assert "Run the command named above" in problem.hint
    assert problem.hint.endswith("then reload this page.")
    assert startup.app_status().card_data is None
    monkeypatch.setattr(services.core, "load_card_data", lambda: None)
    assert startup.startup_problem() is None


def test_override_error_hint(
    monkeypatch: pytest.MonkeyPatch, library: services.core.Library
) -> None:
    def load() -> None:
        msg = "legality_overrides.toml: bad line"
        raise OverrideError(msg)

    monkeypatch.setattr(services.core, "load_card_data", load)
    problem = startup.startup_problem()
    assert problem is not None
    assert problem.code is ProblemCode.CARD_DATA
    assert "Fix or remove the override file named above" in problem.hint


def test_failing_card_update(
    monkeypatch: pytest.MonkeyPatch,
    library: services.core.Library,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def release() -> None:
        msg = "the matchups can't be released"
        raise RuntimeError(msg)

    monkeypatch.setattr(services.core, "release_waiting", release)
    problem = startup.startup_problem()
    assert problem is not None
    assert problem.code is ProblemCode.CARD_UPDATE
    assert problem.message == "the matchups can't be released"
    assert problem.hint.endswith("then reload this page.")
    assert "Applying the card data failed" in caplog.text
    assert startup.app_status().card_data == "sample-1"


def test_unwritable_temp_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    services.core.use_options(AppOptions(test_db=True))

    def choice() -> None:
        msg = "the temp folder can't be written"
        raise OSError(msg)

    monkeypatch.setattr(services.core, "test_db_choice", choice)
    problem = startup.startup_problem()
    assert problem is not None
    assert problem.code is ProblemCode.TEST_DATABASE
    assert "TEMP or TMPDIR" in problem.hint
    status = startup.app_status()  # never asks for the database path
    assert (status.database, status.path, status.problem) == ("test", None, problem)


def test_parallel_calls_apply_once(
    monkeypatch: pytest.MonkeyPatch, library: services.core.Library
) -> None:
    moved: list[int] = []

    def apply() -> None:
        """Move the decks unless done: without the lock both calls would move them."""
        if not moved:
            time.sleep(0.05)
            moved.append(1)

    monkeypatch.setattr(services.core, "apply_card_data", apply)
    startup.startup_problem()  # the database is upgraded before the race
    moved.clear()
    found: list[object] = []
    threads = [
        threading.Thread(target=lambda: found.append(startup.startup_problem()))
        for _ in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert found == [None, None]
    assert moved == [1]


def test_failed_review_database_is_named_a_copy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    services.core.use_options(AppOptions(review_db=True))

    def choice() -> None:
        msg = "the temp folder can't be written"
        raise OSError(msg)

    monkeypatch.setattr(services.core, "test_db_choice", choice)
    status = startup.app_status()
    assert (status.database, status.path) == ("copy", None)


def test_only_never_downloaded_card_data_is_missing(
    monkeypatch: pytest.MonkeyPatch, library: services.core.Library
) -> None:
    def never() -> None:
        msg = "no card data"
        raise CardDataMissingError(msg)

    def broken() -> None:
        msg = "bad hash"
        raise CardDataError(msg)

    monkeypatch.setattr(services.core, "load_card_data", never)
    problem = startup.startup_problem()
    assert problem is not None
    assert problem.missing
    monkeypatch.setattr(services.core, "load_card_data", broken)
    problem = startup.startup_problem()
    assert problem is not None
    assert problem.code is ProblemCode.CARD_DATA
    assert not problem.missing
