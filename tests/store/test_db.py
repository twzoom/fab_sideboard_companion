"""Tests for the engine, session helper and the automatic upgrade."""

import sqlite3
from typing import TYPE_CHECKING

import pytest
from alembic import command
from sqlmodel import select

from fab_sideboard_companion.store import db
from fab_sideboard_companion.store.models import Deck

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(autouse=True)
def _no_env_db(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(db.DB_ENV_VAR, raising=False)


def test_foreign_keys_are_on_for_every_connection(tmp_path: Path) -> None:
    engine = db.get_engine(tmp_path / "a.db")
    for _ in range(2):
        with engine.connect() as connection:
            row = connection.exec_driver_sql("PRAGMA foreign_keys").one()
            assert row[0] == 1
    engine.dispose()


def test_path_argument_beats_env_var(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(db.DB_ENV_VAR, str(tmp_path / "env.db"))
    assert db.resolve_db_path(tmp_path / "arg.db") == tmp_path / "arg.db"
    assert db.resolve_db_path() == tmp_path / "env.db"


def test_default_is_in_the_user_data_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(db, "user_data_dir", lambda *_a, **_k: "/data/app")
    path = db.resolve_db_path()
    assert path.name == "library.db"
    assert path.parent.name == "app"


def test_blank_env_var_falls_back_to_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(db.DB_ENV_VAR, "  ")
    monkeypatch.setattr(db, "user_data_dir", lambda *_a, **_k: str(tmp_path))
    assert db.resolve_db_path() == tmp_path / "library.db"


def test_get_engine_creates_the_folder_via_env_var(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "new" / "folder" / "lib.db"
    monkeypatch.setenv(db.DB_ENV_VAR, str(target))
    engine = db.get_engine()
    with engine.connect():
        pass
    engine.dispose()
    assert target.parent.is_dir()
    assert target.exists()


def test_session_helper_uses_the_given_engine(tmp_path: Path) -> None:
    engine = db.get_engine(tmp_path / "s.db")
    Deck.metadata.create_all(engine)
    with db.get_session(engine) as session:
        assert session.exec(select(Deck)).all() == []
    engine.dispose()


def test_foreign_keys_enforced_through_the_engine(tmp_path: Path) -> None:
    engine = db.get_engine(tmp_path / "f.db")
    Deck.metadata.create_all(engine)
    with engine.begin() as connection, pytest.raises(Exception, match="FOREIGN KEY"):
        connection.exec_driver_sql(
            "INSERT INTO deckversion (deck_id, imported_at) VALUES (99, 'x')"
        )
    engine.dispose()


def test_alembic_command_runs_on_a_temp_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "cli.db"
    monkeypatch.setenv(db.DB_ENV_VAR, str(target))
    assert db.current_revision() is None
    assert target.exists()


def test_new_database_is_created_without_backup(tmp_path: Path) -> None:
    target = tmp_path / "fresh.db"
    assert db.upgrade_database(target) is None
    assert target.exists()
    assert list(tmp_path.glob("*.bak")) == []
    assert db.current_revision(target) == db.head_revision()


def test_no_backup_when_already_at_head(tmp_path: Path) -> None:
    target = tmp_path / "head.db"
    db.upgrade_database(target)
    assert db.upgrade_database(target) is None
    assert list(tmp_path.glob("*.bak")) == []


def test_backup_made_when_upgrade_pending(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "old.db"
    with sqlite3.connect(target) as old:
        old.execute("CREATE TABLE marker (x)")
        old.execute("INSERT INTO marker VALUES (1)")
    monkeypatch.setattr(db, "head_revision", lambda: "pending")
    ran: list[object] = []
    monkeypatch.setattr(db.command, "upgrade", lambda *args: ran.append(args))
    backup = db.upgrade_database(target)
    assert ran
    assert backup is not None
    assert backup.parent == tmp_path
    assert backup.name.startswith("old.db.")
    assert backup.suffix == ".bak"
    with sqlite3.connect(backup) as copy:
        assert copy.execute("SELECT x FROM marker").fetchall() == [(1,)]


def test_env_py_runs_through_the_alembic_api(tmp_path: Path) -> None:
    config = db.alembic_config(tmp_path / "api.db")
    command.current(config)
    command.upgrade(config, "head")
    assert db.current_revision(tmp_path / "api.db") == db.head_revision()
