"""Tests for the real migrations: 0001 against the models, upgrade and backup."""

import shutil
import sqlite3
from contextlib import closing
from typing import TYPE_CHECKING, Any

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlmodel import SQLModel

from fab_sideboard_companion.store import db

if TYPE_CHECKING:
    from pathlib import Path

    from sqlalchemy import Engine

_REVISION_0002 = '''\
"""Test revision: recreates the deck table (the child tables point at it)."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("deck", recreate="always") as batch_op:
        batch_op.add_column(sa.Column("note", sa.String(), nullable=True))
{extra}


def downgrade() -> None:
    pass
'''


@pytest.fixture(autouse=True)
def _no_env_db(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(db.DB_ENV_VAR, raising=False)


@pytest.fixture
def versions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Use a copy of the migrations folder (with 0001); return its versions dir."""
    target = tmp_path / "migrations"
    shutil.copytree(
        db._MIGRATIONS_DIR, target, ignore=shutil.ignore_patterns("__pycache__")
    )
    monkeypatch.setattr(db, "_MIGRATIONS_DIR", target)
    return target / "versions"


def _write_0002(versions: Path, extra: str = "") -> None:
    (versions / "0002_test.py").write_text(_REVISION_0002.format(extra=extra))


def _insert_deck_with_children(path: Path) -> None:
    with closing(sqlite3.connect(path)) as connection:
        connection.execute(
            "INSERT INTO deck (id, name, format, hero_name, hero_pitch,"
            " turn_order_default, card_db_version)"
            " VALUES (1, 'D', 'CC', 'Dorinthea', 0, 'second', 'v1')"
        )
        connection.execute(
            "INSERT INTO deckversion (id, deck_id, imported_at)"
            " VALUES (1, 1, '2026-01-01 00:00:00')"
        )
        connection.execute(
            "INSERT INTO deckversioncard (version_id, zone, name, pitch, count)"
            " VALUES (1, 'main', 'Some Card', 1, 3)"
        )
        connection.commit()


def _count(path: Path, table: str) -> int:
    query = sa.select(sa.func.count()).select_from(sa.table(table))
    engine = sa.create_engine(f"sqlite:///{path.as_posix()}")
    try:
        with engine.connect() as connection:
            return connection.execute(query).scalar_one()
    finally:
        engine.dispose()


def _columns(path: Path, table: str) -> list[str]:
    with closing(sqlite3.connect(path)) as connection:
        return [r[1] for r in connection.execute(f"PRAGMA table_info({table})")]


def _schema(engine: Engine) -> dict[str, Any]:
    """Reflect tables, columns, constraints and indexes (check constraints included)."""
    inspector = sa.inspect(engine)
    result: dict[str, Any] = {}
    for table in sorted(inspector.get_table_names()):
        if table == "alembic_version":
            continue
        result[table] = {
            "columns": [
                (c["name"], str(c["type"]), c["nullable"], c["default"])
                for c in inspector.get_columns(table)
            ],
            "pk": inspector.get_pk_constraint(table),
            "fks": inspector.get_foreign_keys(table),
            "uniques": sorted(
                inspector.get_unique_constraints(table), key=lambda u: str(u["name"])
            ),
            "checks": sorted(
                inspector.get_check_constraints(table), key=lambda c: str(c["name"])
            ),
            "indexes": sorted(
                inspector.get_indexes(table), key=lambda i: str(i["name"])
            ),
        }
    return result


def _autogen_diff(engine: Engine) -> list[Any]:
    with engine.connect() as connection:
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "compare_server_default": True}
        )
        return compare_metadata(context, SQLModel.metadata)


def test_upgrade_downgrade(tmp_path: Path) -> None:
    target = tmp_path / "up.db"
    config = db.alembic_config(target)
    command.upgrade(config, "head")
    assert db.current_revision(target) == db.head_revision() == "0001"
    assert {"deck", "deckversion", "deckversioncard"} <= set(
        sa.inspect(db.get_engine(target)).get_table_names()
    )
    command.downgrade(config, "base")
    assert db.current_revision(target) is None
    db.dispose_engines()
    assert sa.inspect(db.get_engine(target)).get_table_names() == ["alembic_version"]
    command.upgrade(config, "head")
    assert db.current_revision(target) == "0001"


def test_no_pending_autogen_diff(tmp_path: Path) -> None:
    target = tmp_path / "diff.db"
    db.upgrade_database(target)
    assert _autogen_diff(db.get_engine(target)) == []


def test_check_constraints_at_head_match_the_models(tmp_path: Path) -> None:
    # Autogenerate does not compare CHECK constraints, so compare them here.
    target = tmp_path / "ck.db"
    db.upgrade_database(target)
    inspector = sa.inspect(db.get_engine(target))
    reflected = {
        table: {
            (c["name"], " ".join(c["sqltext"].split()))
            for c in inspector.get_check_constraints(table)
        }
        for table in inspector.get_table_names()
        if table != "alembic_version"
    }
    expected = {
        table.name: {
            (str(c.name), _sql(c, table.name))
            for c in table.constraints
            if isinstance(c, sa.CheckConstraint)
        }
        for table in SQLModel.metadata.sorted_tables
    }
    assert len(expected["deck"]) == 3  # format, turn order, hero pitch
    assert len(expected["deckversioncard"]) == 3  # zone, count, pitch
    assert reflected == expected


def test_head_schema_equals_create_all(tmp_path: Path) -> None:
    migrated = tmp_path / "migrated.db"
    db.upgrade_database(migrated)
    created = db.get_engine(tmp_path / "created.db")
    SQLModel.metadata.create_all(created)
    expected = _schema(created)
    assert set(expected) == {"deck", "deckversion", "deckversioncard"}
    assert _schema(db.get_engine(migrated)) == expected


def test_new_file_is_created_at_head(tmp_path: Path) -> None:
    target = tmp_path / "sub" / "new.db"
    assert db.upgrade_database(target) is None
    assert db.current_revision(target) == "0001"
    assert list(target.parent.glob("*.bak")) == []


def test_database_at_head_is_untouched(tmp_path: Path) -> None:
    target = tmp_path / "head.db"
    db.upgrade_database(target)
    _insert_deck_with_children(target)
    before = target.read_bytes()
    assert db.upgrade_database(target) is None
    assert target.read_bytes() == before
    assert list(tmp_path.glob("*.bak")) == []


def test_unversioned_database_is_backed_up_then_brought_to_head(
    tmp_path: Path,
) -> None:
    target = tmp_path / "old.db"
    with closing(sqlite3.connect(target)) as old:
        old.execute("CREATE TABLE marker (x)")
        old.execute("INSERT INTO marker VALUES (1)")
        old.commit()
    backup = db.upgrade_database(target)
    assert backup is not None
    assert db.current_revision(target) == "0001"
    assert db.current_revision(backup) is None
    with closing(sqlite3.connect(backup)) as copy:
        assert copy.execute("SELECT x FROM marker").fetchall() == [(1,)]
    assert "deck" not in _tables(backup)


def _tables(path: Path) -> list[str]:
    with closing(sqlite3.connect(path)) as connection:
        return [r[0] for r in connection.execute("SELECT name FROM sqlite_master")]


def test_backup_holds_the_pre_upgrade_data(tmp_path: Path, versions: Path) -> None:
    target = tmp_path / "data.db"
    command.upgrade(db.alembic_config(target), "0001")
    _insert_deck_with_children(target)
    _write_0002(versions)
    backup = db.upgrade_database(target)
    assert backup is not None
    assert db.current_revision(backup) == "0001"
    assert _count(backup, "deckversioncard") == 1
    assert "note" not in _columns(backup, "deck")
    assert db.current_revision(target) == "0002"
    assert "note" in _columns(target, "deck")


def test_child_rows_survive_a_batch_migration(tmp_path: Path, versions: Path) -> None:
    target = tmp_path / "batch.db"
    command.upgrade(db.alembic_config(target), "0001")
    _insert_deck_with_children(target)
    _write_0002(versions)
    db.upgrade_database(target)
    assert _count(target, "deck") == 1
    assert _count(target, "deckversion") == 1
    assert _count(target, "deckversioncard") == 1
    with closing(sqlite3.connect(target)) as connection:
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_failed_migration_keeps_the_database_at_the_old_state(
    tmp_path: Path, versions: Path
) -> None:
    target = tmp_path / "fail.db"
    command.upgrade(db.alembic_config(target), "0001")
    _insert_deck_with_children(target)
    _write_0002(versions, '    msg = "boom"\n    raise RuntimeError(msg)')
    with pytest.raises(db.DatabaseUpgradeError, match="boom") as info:
        db.upgrade_database(target)
    assert info.value.backup is not None
    assert db.current_revision(target) == "0001"
    assert _count(target, "deck") == 1
    assert _count(target, "deckversioncard") == 1
    assert "note" not in _columns(target, "deck")
    assert _autogen_diff(db.get_engine(target)) == []


def _fake_backups(directory: Path, name: str, stamps: list[str]) -> list[Path]:
    paths = [directory / f"{name}.{stamp}.bak" for stamp in stamps]
    for path in paths:
        path.write_text("old")
    return paths


_STAMPS = [f"2026010{n}T000000000000Z" for n in range(1, 7)]


def test_only_the_five_newest_backups_are_kept(tmp_path: Path) -> None:
    target = tmp_path / "keep.db"
    with closing(sqlite3.connect(target)) as connection:
        connection.execute("CREATE TABLE marker (x)")
    old = _fake_backups(tmp_path, "keep.db", _STAMPS)
    other = tmp_path / "other.db.20260101T000000000000Z.bak"
    other.write_text("x")
    notes = tmp_path / "keep.db.notes.txt"
    notes.write_text("x")
    backup = db.upgrade_database(target)
    assert backup is not None
    remaining = sorted(tmp_path.glob("keep.db.*.bak"))
    assert len(remaining) == db.KEEP_BACKUPS
    assert backup in remaining
    assert not old[0].exists()
    assert not old[1].exists()
    assert old[2].exists()
    assert other.exists()
    assert notes.exists()


def test_failed_upgrade_deletes_no_backups(tmp_path: Path, versions: Path) -> None:
    target = tmp_path / "fail.db"
    command.upgrade(db.alembic_config(target), "0001")
    old = _fake_backups(tmp_path, "fail.db", _STAMPS)
    _write_0002(versions, '    msg = "boom"\n    raise RuntimeError(msg)')
    with pytest.raises(db.DatabaseUpgradeError):
        db.upgrade_database(target)
    assert all(path.exists() for path in old)
    assert len(list(tmp_path.glob("fail.db.*.bak"))) == len(old) + 1


def _sql(check: sa.CheckConstraint, table: str) -> str:
    compiled = check.sqltext.compile(compile_kwargs={"literal_binds": True})
    return " ".join(str(compiled).replace(f"{table}.", "").split())
