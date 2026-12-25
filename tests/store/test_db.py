"""Tests for the engine, session helper and the automatic upgrade."""

import argparse
import shutil
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
from alembic import command
from sqlmodel import select

from fab_sideboard_companion.store import db
from fab_sideboard_companion.store.models import Deck

if TYPE_CHECKING:
    from pathlib import Path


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


def test_path_argument_never_touches_the_env_var_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sentinel_db = tmp_path / "sentinel" / "env.db"
    monkeypatch.setenv(db.DB_ENV_VAR, str(sentinel_db))
    target = tmp_path / "arg.db"
    db.upgrade_database(target)
    assert db.current_revision(target) == db.head_revision()
    with db.get_session(db.get_engine(target)) as session:
        assert session.exec(select(Deck)).all() == []
    assert not sentinel_db.parent.exists()


def test_default_is_in_the_user_data_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    # Only resolves a path (nothing is opened), so dropping the env var is safe.
    monkeypatch.delenv(db.DB_ENV_VAR)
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
        connection.exec_driver_sql("INSERT INTO deckversion (deck_id) VALUES (99)")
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
    with closing(sqlite3.connect(target)) as old:
        old.execute("CREATE TABLE marker (x)")
        old.execute("INSERT INTO marker VALUES (1)")
        old.commit()
    monkeypatch.setattr(db, "head_revision", lambda: "pending")
    ran: list[object] = []
    monkeypatch.setattr(db.command, "upgrade", lambda *args: ran.append(args))
    backup = db.upgrade_database(target)
    assert ran
    assert backup is not None
    assert backup.parent == tmp_path
    assert backup.name.startswith("old.db.")
    assert backup.suffix == ".bak"
    with closing(sqlite3.connect(backup)) as copy:
        assert copy.execute("SELECT x FROM marker").fetchall() == [(1,)]


def test_env_py_runs_through_the_alembic_api(tmp_path: Path) -> None:
    config = db.alembic_config(tmp_path / "api.db")
    command.current(config)
    command.upgrade(config, "head")
    assert db.current_revision(tmp_path / "api.db") == db.head_revision()


def _revision_source(rev: str, down: str | None, body: str) -> str:
    return (
        f'"""Test revision."""\n\nfrom alembic import op\n\nrevision = "{rev}"\n'
        f"down_revision = {down!r}\nbranch_labels = None\ndepends_on = None\n\n\n"
        f"def upgrade() -> None:\n{body}\n\n\ndef downgrade() -> None:\n    pass\n"
    )


_CREATE_T3_THEN_FAIL = (
    '    op.execute("CREATE TABLE t3 (x INTEGER)")\n'
    '    msg = "boom"\n    raise RuntimeError(msg)'
)


@pytest.fixture
def fake_migrations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Use a copy of the migrations folder with revisions a1 and a2 only."""
    target = tmp_path / "migrations"
    shutil.copytree(
        db._MIGRATIONS_DIR,
        target,
        ignore=shutil.ignore_patterns("__pycache__", "versions"),
    )
    versions = target / "versions"
    versions.mkdir()
    (versions / "a1.py").write_text(
        _revision_source("a1", None, '    op.execute("CREATE TABLE t1 (x INTEGER)")')
    )
    (versions / "a2.py").write_text(
        _revision_source(
            "a2",
            "a1",
            '    op.execute("CREATE TABLE t2 (x INTEGER)")\n'
            '    op.execute("INSERT INTO t2 VALUES (7)")',
        )
    )
    monkeypatch.setattr(db, "_MIGRATIONS_DIR", target)
    return versions


def _tables(path: Path) -> set[str]:
    with closing(sqlite3.connect(path)) as connection:
        rows = connection.execute("SELECT name FROM sqlite_master").fetchall()
    return {row[0] for row in rows}


def test_failed_migration_rolls_back_completely(
    tmp_path: Path, fake_migrations: Path
) -> None:
    target = tmp_path / "tx.db"
    db.upgrade_database(target)
    (fake_migrations / "a3.py").write_text(
        _revision_source("a3", "a2", _CREATE_T3_THEN_FAIL)
    )
    with pytest.raises(RuntimeError, match="boom"):
        command.upgrade(db.alembic_config(target), "head")
    assert "t3" not in _tables(target)
    assert db.current_revision(target) == "a2"


def test_failed_upgrade_keeps_old_data_and_names_the_backup(
    tmp_path: Path, fake_migrations: Path
) -> None:
    target = tmp_path / "old.db"
    assert db.upgrade_database(target) is None
    (fake_migrations / "a3.py").write_text(
        _revision_source("a3", "a2", _CREATE_T3_THEN_FAIL)
    )
    with pytest.raises(db.DatabaseUpgradeError, match="restored") as info:
        db.upgrade_database(target)
    backup = info.value.backup
    assert backup is not None
    assert backup.exists()
    assert str(backup) in str(info.value)
    assert db.current_revision(target) == "a2"
    assert "t3" not in _tables(target)
    with closing(sqlite3.connect(target)) as connection:
        assert connection.execute("SELECT x FROM t2").fetchall() == [(7,)]


def test_backup_is_restored_when_the_file_was_damaged(
    tmp_path: Path, fake_migrations: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "dmg.db"
    db.upgrade_database(target)
    (fake_migrations / "a3.py").write_text(
        _revision_source("a3", "a2", '    op.execute("CREATE TABLE t3 (x INTEGER)")')
    )

    def damage(config: object, revision: str) -> None:
        del config, revision
        with closing(sqlite3.connect(target)) as connection:
            connection.execute("DROP TABLE t2")
            connection.commit()
        msg = "late failure"
        raise RuntimeError(msg)

    monkeypatch.setattr(db.command, "upgrade", damage)
    with pytest.raises(db.DatabaseUpgradeError) as info:
        db.upgrade_database(target)
    assert "t2" in _tables(target)
    assert info.value.backup is not None
    assert info.value.backup.parent == tmp_path


def test_failed_creation_removes_the_new_file(
    tmp_path: Path, fake_migrations: Path
) -> None:
    (fake_migrations / "a1.py").write_text(
        _revision_source("a1", None, _CREATE_T3_THEN_FAIL)
    )
    target = tmp_path / "newfail.db"
    with pytest.raises(db.DatabaseUpgradeError) as info:
        db.upgrade_database(target)
    assert info.value.backup is None
    assert not target.exists()


def test_failure_on_an_existing_file_is_not_called_a_creation(
    tmp_path: Path, fake_migrations: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del fake_migrations
    target = tmp_path / "there.db"
    db.upgrade_database(target)

    def fail(*_args: object) -> None:
        msg = "locked"
        raise OSError(msg)

    monkeypatch.setattr(command, "upgrade", fail)
    with pytest.raises(db.DatabaseUpgradeError) as info:
        db.upgrade_database(target)
    assert str(info.value).startswith(f"Opening the database {target} failed")
    assert target.exists()
    with pytest.raises(db.DatabaseUpgradeError, match=r"^Creating the database"):
        db.upgrade_database(tmp_path / "new.db")


def test_database_from_a_newer_app_is_rejected_without_backup(
    tmp_path: Path, fake_migrations: Path
) -> None:
    del fake_migrations
    target = tmp_path / "newer.db"
    with closing(sqlite3.connect(target)) as connection:
        connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(32))")
        connection.execute("INSERT INTO alembic_version VALUES ('zzz')")
        connection.commit()
    with pytest.raises(db.DatabaseTooNewError, match="newer version"):
        db.upgrade_database(target)
    assert list(tmp_path.glob("*.bak")) == []
    assert db.current_revision(target) == "zzz"


def test_backup_never_overwrites_an_existing_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "b.db"
    with closing(sqlite3.connect(target)) as connection:
        connection.execute("CREATE TABLE m (x)")
    fixed = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)

    class FixedDatetime:
        @staticmethod
        def now(tz: object) -> datetime:
            del tz
            return fixed

    monkeypatch.setattr(db, "datetime", FixedDatetime)
    first = db._backup(target)
    second = db._backup(target)
    assert first != second
    assert first.exists()
    assert second.exists()


def test_get_engine_is_cached_per_file_and_disposable(tmp_path: Path) -> None:
    first = db.get_engine(tmp_path / "c.db")
    assert db.get_engine(tmp_path / "c.db") is first
    assert db.get_engine(tmp_path / "d.db") is not first
    db.dispose_engines()
    assert db.get_engine(tmp_path / "c.db") is not first


def test_env_rejects_x_arguments(tmp_path: Path) -> None:
    config = db.alembic_config(tmp_path / "x.db")
    config.cmd_opts = argparse.Namespace(x=["db=other.db"])
    with pytest.raises(RuntimeError, match="not supported"):
        command.current(config)


def test_autogenerated_revision_uses_plain_sqlalchemy_types(
    tmp_path: Path, fake_migrations: Path
) -> None:
    for old in fake_migrations.glob("a*.py"):
        old.unlink()
    command.revision(db.alembic_config(tmp_path / "gen.db"), "probe", autogenerate=True)
    text = next(fake_migrations.glob("*probe.py")).read_text()
    assert "sqlmodel" not in text
    assert "UtcDateTime" not in text
    assert "sa.DateTime()" in text


def test_several_pending_migrations_are_one_transaction(
    tmp_path: Path, fake_migrations: Path
) -> None:
    (fake_migrations / "a2.py").unlink()
    (fake_migrations / "a1.py").write_text(
        _revision_source("a1", None, '    op.execute("CREATE TABLE t1 (x INTEGER)")')
    )
    target = tmp_path / "multi.db"
    command.upgrade(db.alembic_config(target), "a1")
    (fake_migrations / "a2.py").write_text(
        _revision_source("a2", "a1", '    op.execute("CREATE TABLE t2 (x INTEGER)")')
    )
    (fake_migrations / "a3.py").write_text(
        _revision_source("a3", "a2", _CREATE_T3_THEN_FAIL)
    )
    with pytest.raises(RuntimeError, match="boom"):
        command.upgrade(db.alembic_config(target), "head")
    assert db.current_revision(target) == "a1"
    assert {"t1"} <= _tables(target)
    assert not {"t2", "t3"} & _tables(target)


def test_failed_restore_still_names_the_backup(
    tmp_path: Path, fake_migrations: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "rf.db"
    db.upgrade_database(target)
    (fake_migrations / "a3.py").write_text(
        _revision_source("a3", "a2", _CREATE_T3_THEN_FAIL)
    )

    def locked(source: Path, destination: Path) -> None:
        del source, destination
        msg = "file is locked"
        raise OSError(msg)

    original = db._copy_database
    calls: list[Path] = []

    def copy(source: Path, destination: Path) -> None:
        calls.append(destination)
        if source.suffix == ".bak":
            locked(source, destination)
        original(source, destination)

    monkeypatch.setattr(db, "_copy_database", copy)
    with pytest.raises(db.DatabaseUpgradeError, match="restoring it failed") as info:
        db.upgrade_database(target)
    assert info.value.backup is not None
    assert str(info.value.backup) in str(info.value)
    assert info.value.backup.exists()


def test_relative_and_absolute_paths_share_one_engine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert db.get_engine("rel.db") is db.get_engine(tmp_path / "rel.db")
