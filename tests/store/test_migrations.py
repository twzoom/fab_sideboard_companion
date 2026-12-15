"""Tests for the real migrations against the models, upgrade and backup.

Nothing here is pinned to a revision id: the head comes from
``db.head_revision()``, and the throwaway revision ``zz_test`` (written into a
copied migrations folder) sits on top of whatever the real head is. Test data is
inserted at ``0001`` and then upgraded through every real revision, so the data
tests keep working with any number of real migrations, and a new migration must
cope with those rows.

Also guarded: upgrade and downgrade, an empty ``compare_metadata``, check
constraints, frozen constraint names and head equal to ``create_all`` (columns
compared by name, not order: a batch ``add_column`` appends). A raw SQL insert
into ``deck`` needs ``modified_at``.
"""

import json
import logging
import shutil
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlmodel import Session, SQLModel, select

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    Condition,
    HeroScope,
    Line,
    Rule,
    Side,
)
from fab_sideboard_companion.store import db
from fab_sideboard_companion.store.models import Deck

if TYPE_CHECKING:
    from sqlalchemy import Engine

_TEST_REVISION = "zz_test"
_TEST_COLUMN = "zz_test_note"
_REVISION_TEMPLATE = '''\
"""Test revision: recreates the deck table (the child tables point at it)."""

import sqlalchemy as sa
from alembic import op

revision = {revision!r}
down_revision = {down!r}
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Keep AUTOINCREMENT and the sequence (migration 0002).
    bind = op.get_bind()
    saved = bind.execute(
        sa.text("SELECT seq FROM sqlite_sequence WHERE name = 'deck'")
    ).scalar()
    with op.batch_alter_table(
        "deck", recreate="always", table_kwargs={{"sqlite_autoincrement": True}}
    ) as batch_op:
        batch_op.add_column(sa.Column({column!r}, sa.String(), nullable=True))
    if saved is not None:
        bind.execute(sa.text("DELETE FROM sqlite_sequence WHERE name = 'deck'"))
        bind.execute(
            sa.text(
                "INSERT INTO sqlite_sequence (name, seq)"
                " SELECT 'deck', max(:saved, coalesce(max(id), 0)) FROM deck"
            ),
            {{"saved": saved}},
        )
{extra}


def downgrade() -> None:
    pass
'''
_FAIL = '    msg = "boom"\n    raise RuntimeError(msg)'


@pytest.fixture
def versions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Use a copy of the real migrations folder; return its versions dir."""
    target = tmp_path / "migrations"
    shutil.copytree(
        db._MIGRATIONS_DIR, target, ignore=shutil.ignore_patterns("__pycache__")
    )
    monkeypatch.setattr(db, "_MIGRATIONS_DIR", target)
    return target / "versions"


def _write_test_revision(versions: Path, extra: str = "") -> str:
    """Add ``zz_test`` on top of the current real head; return that real head."""
    real_head = db.head_revision()
    assert real_head is not None
    source = _REVISION_TEMPLATE.format(
        revision=_TEST_REVISION, down=real_head, column=_TEST_COLUMN, extra=extra
    )
    (versions / f"{_TEST_REVISION}.py").write_text(source)
    return real_head


def _insert_deck_with_children(path: Path) -> None:
    """Insert one deck, version and card (the 0001 schema)."""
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


def _real_head_with_data(path: Path) -> None:
    """Create the file at 0001, add a deck with children, upgrade to the real head."""
    config = db.alembic_config(path)
    command.upgrade(config, "0001")
    _insert_deck_with_children(path)
    command.upgrade(config, "head")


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


def _tables(path: Path) -> list[str]:
    with closing(sqlite3.connect(path)) as connection:
        return [r[0] for r in connection.execute("SELECT name FROM sqlite_master")]


def _autoincrement(engine: Engine, table: str) -> bool:
    """Return whether the table's id is AUTOINCREMENT (reflection doesn't say)."""
    query = sa.text("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = :t")
    with engine.connect() as connection:
        sql = connection.execute(query, {"t": table}).scalar_one()
    return "AUTOINCREMENT" in sql.upper()


def _schema(engine: Engine) -> dict[str, Any]:
    """Reflect tables, columns, constraints and indexes (check constraints included).

    Also whether each table's id is AUTOINCREMENT: a batch migration that
    recreates a table without ``table_kwargs={"sqlite_autoincrement": True}``
    silently drops it.
    """
    inspector = sa.inspect(engine)
    result: dict[str, Any] = {}
    for table in sorted(inspector.get_table_names()):
        if table in {"alembic_version", "sqlite_sequence"}:
            continue
        result[table] = {
            "autoincrement": _autoincrement(engine, table),
            # Order-insensitive: a batch add_column appends, the model may not.
            "columns": sorted(
                (c["name"], str(c["type"]), c["nullable"], c["default"])
                for c in inspector.get_columns(table)
            ),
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


def _sql(check: sa.CheckConstraint, table: str) -> str:
    compiled = check.sqltext.compile(compile_kwargs={"literal_binds": True})
    return " ".join(str(compiled).replace(f"{table}.", "").split())


def test_upgrade_downgrade(tmp_path: Path) -> None:
    target = tmp_path / "up.db"
    config = db.alembic_config(target)
    command.upgrade(config, "head")
    head = db.head_revision()
    assert head is not None
    assert db.current_revision(target) == head
    assert {"deck", "deckversion", "deckversioncard"} <= set(
        sa.inspect(db.get_engine(target)).get_table_names()
    )
    command.downgrade(config, "base")
    assert db.current_revision(target) is None
    db.dispose_engines()
    assert sa.inspect(db.get_engine(target)).get_table_names() == ["alembic_version"]
    command.upgrade(config, "head")
    assert db.current_revision(target) == head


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
    assert len(expected["deck"]) == 4  # format, turn order, hero pitch, split mode
    assert len(expected["deckversioncard"]) == 3  # zone, count, pitch
    for table in ("roletagrow", "corecardrow"):
        assert len(expected[table]) == 1  # pitch
    assert len(expected["rankingrow"]) == 2  # position, pitch
    assert len(expected["matchuprow"]) == 2  # turn order, plan kind
    assert len(expected["pairackrow"]) == 1  # pair order
    assert len(expected["importwarningrow"]) == 1  # position
    assert len(expected["stattagrow"]) == 1  # position
    assert reflected == expected


def test_migration_constraint_names_do_not_use_the_live_convention(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Migrations are frozen: changing the models' naming convention later must
    # not rename what an old revision creates.
    monkeypatch.setattr(
        SQLModel.metadata, "naming_convention", {"ck": "changed_%(constraint_name)s"}
    )
    target = tmp_path / "frozen.db"
    command.upgrade(db.alembic_config(target), "head")
    inspector = sa.inspect(db.get_engine(target))
    names = {
        str(c["name"])
        for table in inspector.get_table_names()
        for c in inspector.get_check_constraints(table)
    }
    assert names == {
        "ck_deck_format",
        "ck_deck_turn_order_default",
        "ck_deck_hero_pitch",
        "ck_deck_pdf_split_mode",
        "ck_deckversioncard_zone",
        "ck_deckversioncard_count",
        "ck_deckversioncard_pitch",
        "ck_roletagrow_pitch",
        "ck_corecardrow_pitch",
        "ck_rankingrow_position",
        "ck_rankingrow_pitch",
        "ck_matchuprow_turn_order",
        "ck_pairackrow_pair_order",
        "ck_importwarningrow_position",
        "ck_matchupnoticerow_kind",
        "ck_newcardrow_pitch",
        "ck_stattagrow_position",
        "ck_pendingchoicerow_choice",
        "ck_pendingfixrow_fix",
        "ck_pendingfixrow_card_pitch",
        "ck_pendingfixrow_replacement_pitch",
        "ck_pendingcorerow_pitch",
        "ck_matchuprow_kind",
        "ck_pendingchoicerow_kind",
        "ck_newcarddismissalrow_kind",
    }


def test_head_schema_equals_create_all(tmp_path: Path) -> None:
    migrated = tmp_path / "migrated.db"
    db.upgrade_database(migrated)
    created = db.get_engine(tmp_path / "created.db")
    SQLModel.metadata.create_all(created)
    expected = _schema(created)
    assert set(expected) == {
        "ackfingerprintrow",
        "appsetting",
        "corecardrow",
        "deck",
        "deckversion",
        "deckversioncard",
        "disabledrulerow",
        "fabrarymatchuprow",
        "importwarningrow",
        "matchupnoticerow",
        "matchuprow",
        "newcarddismissalrow",
        "newcardrow",
        "opponenttagrow",
        "pairackrow",
        "rankingrow",
        "roletagrow",
        "skippedfabraryrow",
        "rulerow",
        "stattagrow",
        "pendingchoicerow",
        "pendingfixrow",
        "pendingcorerow",
        "pendingreviewrow",
    }
    assert expected["deck"]["autoincrement"]
    assert _schema(db.get_engine(migrated)) == expected


_DECK_0001 = (
    "INSERT INTO deck (id, fabrary_link, name, format, hero_name, hero_pitch,"
    " turn_order_default, default_loadout_choice, card_db_version)"
    " VALUES (?, ?, ?, 'CC', 'Dorinthea', 0, 'first', ?, 'v1')"
)
_LINK = "01ARZ3NDEKTSV4RRFFQ69G5FAV"


def _insert_decks_at_0001(path: Path) -> None:
    """Insert three decks (ids 1, 2, 7) with versions and cards (0001 schema)."""
    with closing(sqlite3.connect(path)) as connection:
        connection.executemany(
            _DECK_0001,
            [
                (1, _LINK, "One", '[["Sink Below", 1, 1]]'),
                (2, None, "Two", None),
                (7, None, "Seven", None),
            ],
        )
        connection.executemany(
            "INSERT INTO deckversion (id, deck_id, imported_at)"
            " VALUES (?, ?, '2026-01-01 00:00:00')",
            [(1, 1), (2, 1), (3, 2), (4, 7)],
        )
        connection.executemany(
            "INSERT INTO deckversioncard (version_id, zone, name, pitch, count)"
            " VALUES (?, 'main', 'Sink Below', 1, ?)",
            [(1, 3), (2, 2), (3, 1), (4, 3)],
        )
        connection.commit()


def _rows(path: Path, sql: str) -> list[tuple[Any, ...]]:
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute(sql).fetchall()


_DECK_COLUMNS = (
    "SELECT id, fabrary_link, name, format, hero_name, hero_pitch,"
    " turn_order_default, default_loadout_choice, card_db_version FROM deck"
)


def test_decks_at_0001_upgrade_to_head(tmp_path: Path) -> None:
    """0002: every row kept, split mode INFER, ids never reused after it."""
    target = tmp_path / "decks.db"
    command.upgrade(db.alembic_config(target), "0001")
    _insert_decks_at_0001(target)
    decks = _rows(target, _DECK_COLUMNS)
    versions = _rows(target, "SELECT id, deck_id FROM deckversion")
    cards = _rows(target, "SELECT * FROM deckversioncard")
    assert db.upgrade_database(target) is not None
    assert db.current_revision(target) == db.head_revision()
    assert _rows(target, _DECK_COLUMNS) == decks
    assert _rows(target, "SELECT id, deck_id FROM deckversion") == versions
    assert _rows(target, "SELECT * FROM deckversioncard") == cards
    assert _rows(target, "SELECT DISTINCT pdf_split_mode FROM deck") == [("infer",)]
    assert _autogen_diff(db.get_engine(target)) == []
    db.dispose_engines()

    # The highest id (7) is deleted: the next deck still gets 8.
    with closing(sqlite3.connect(target)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("DELETE FROM deck WHERE id = 7")
        cursor = connection.execute(
            "INSERT INTO deck (name, format, hero_name, hero_pitch,"
            " turn_order_default, card_db_version, pdf_split_mode, modified_at)"
            " VALUES ('New', 'CC', 'Dorinthea', 0, 'second', 'v2', 'keep',"
            " CURRENT_TIMESTAMP)"
        )
        connection.commit()
        assert cursor.lastrowid == 8
    assert _rows(target, "SELECT deck_id FROM deckversion WHERE id = 4") == []
    assert _rows(target, "SELECT * FROM deckversioncard WHERE version_id = 4") == []
    assert _count(target, "deckversioncard") == len(cards) - 1


_NEW_DECK = (
    "INSERT INTO deck (name, format, hero_name, hero_pitch, turn_order_default,"
    " card_db_version, pdf_split_mode)"
    " VALUES ('D', 'CC', 'Dorinthea', 0, 'second', 'v1', 'infer')"
)


_NEW_DECK_AT_HEAD = _NEW_DECK.replace(
    "pdf_split_mode)", "pdf_split_mode, modified_at)"
).replace("'infer')", "'infer', CURRENT_TIMESTAMP)")


@pytest.mark.parametrize(
    "deleted", [(3,), (1, 2, 3)], ids=["highest-deleted", "all-deleted"]
)
def test_deleted_deck_ids_stay_used_through_later_migrations(
    tmp_path: Path, versions: Path, deleted: tuple[int, ...]
) -> None:
    """A recreate of ``deck`` must restore ``sqlite_sequence`` (it lowers it).

    Decks are saved at ``0002`` (the first AUTOINCREMENT revision), the newest
    ones deleted, then every later real revision and ``zz_test`` run: the next
    deck must still get a new id. A revision that forgets the restore fails.
    """
    target = tmp_path / "seq.db"
    command.upgrade(db.alembic_config(target), "0002")
    with closing(sqlite3.connect(target)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        for _ in range(3):
            connection.execute(_NEW_DECK)
        connection.executemany("DELETE FROM deck WHERE id = ?", [(i,) for i in deleted])
        connection.commit()
    _write_test_revision(versions)
    db.upgrade_database(target)
    assert db.current_revision(target) == _TEST_REVISION
    db.dispose_engines()
    with closing(sqlite3.connect(target)) as connection:
        cursor = connection.execute(_NEW_DECK_AT_HEAD)
        connection.commit()
        assert cursor.lastrowid == 4


def test_downgrade_to_0001_keeps_the_decks(tmp_path: Path) -> None:
    target = tmp_path / "down.db"
    config = db.alembic_config(target)
    command.upgrade(config, "0001")
    _insert_decks_at_0001(target)
    decks = _rows(target, _DECK_COLUMNS)
    command.upgrade(config, "head")
    command.downgrade(config, "0001")
    assert db.current_revision(target) == "0001"
    assert _rows(target, _DECK_COLUMNS) == decks
    assert "pdf_split_mode" not in _columns(target, "deck")
    assert not _autoincrement(db.get_engine(target), "deck")
    assert _count(target, "deckversioncard") == 4
    command.upgrade(config, "head")
    assert _rows(target, _DECK_COLUMNS) == decks


def test_0003_adds_the_settings_table_and_keeps_the_decks(tmp_path: Path) -> None:
    """0003: an empty ``appsetting`` table; the decks are untouched."""
    target = tmp_path / "settings.db"
    config = db.alembic_config(target)
    command.upgrade(config, "0001")
    _insert_decks_at_0001(target)
    command.upgrade(config, "0002")
    decks = _rows(target, _DECK_COLUMNS)
    command.upgrade(config, "0003")
    assert "appsetting" in _tables(target)
    assert _count(target, "appsetting") == 0
    assert _rows(target, _DECK_COLUMNS) == decks
    with closing(sqlite3.connect(target)) as connection:
        connection.execute(
            "INSERT INTO appsetting (name, value) VALUES ('pitch_display', 'dots')"
        )
        connection.commit()
    command.downgrade(config, "0002")
    assert "appsetting" not in _tables(target)
    assert _rows(target, _DECK_COLUMNS) == decks
    command.upgrade(config, "head")
    assert _count(target, "appsetting") == 0


def test_new_file_is_created_at_head(tmp_path: Path) -> None:
    target = tmp_path / "sub" / "new.db"
    assert db.upgrade_database(target) is None
    assert db.current_revision(target) == db.head_revision()
    assert list(target.parent.glob("*.bak")) == []


def test_database_at_head_is_untouched(tmp_path: Path) -> None:
    target = tmp_path / "head.db"
    _real_head_with_data(target)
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
    assert db.current_revision(target) == db.head_revision()
    assert db.current_revision(backup) is None
    with closing(sqlite3.connect(backup)) as copy:
        assert copy.execute("SELECT x FROM marker").fetchall() == [(1,)]
    assert "deck" not in _tables(backup)


def test_empty_file_is_brought_to_head(tmp_path: Path) -> None:
    target = tmp_path / "empty.db"
    target.touch()
    db.upgrade_database(target)
    assert db.current_revision(target) == db.head_revision()


def test_database_made_without_migrations_is_refused(tmp_path: Path) -> None:
    target = tmp_path / "created.db"
    engine = sa.create_engine(f"sqlite:///{target.as_posix()}")
    SQLModel.metadata.create_all(engine)
    engine.dispose()
    before = target.read_bytes()
    with pytest.raises(db.UnversionedDatabaseError) as info:
        db.upgrade_database(target)
    message = str(info.value)
    assert isinstance(info.value, db.DatabaseUpgradeError)
    assert info.value.backup is None
    assert str(target) in message
    assert "not created by this app's migrations" in message
    tables = sorted(SQLModel.metadata.tables)
    listed = ", ".join(tables[: db._MAX_LISTED_TABLES])
    more = len(tables) - db._MAX_LISTED_TABLES
    assert f"({listed}, and {more} more)" in message
    assert len(message.replace(str(target), "")) < 400  # the path varies
    assert target.read_bytes() == before
    assert list(tmp_path.glob("*.bak")) == []


@pytest.mark.parametrize(
    "statements",
    [
        ["CREATE TABLE deck (id INTEGER PRIMARY KEY)", "CREATE TABLE marker (x)"],
        [
            "CREATE TABLE deckversion (id INTEGER)",
            "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)",
        ],
        ["CREATE TABLE DeckVersionCard (id INTEGER)"],
        ["CREATE TABLE marker (x)", "CREATE VIEW deck AS SELECT x FROM marker"],
    ],
    ids=["one-app-table", "empty-version-table", "other-case", "view"],
)
def test_any_app_table_without_a_version_is_refused(
    tmp_path: Path, statements: list[str]
) -> None:
    target = tmp_path / "partial.db"
    with closing(sqlite3.connect(target)) as connection:
        for statement in statements:
            connection.execute(statement)
        connection.commit()
    before = target.read_bytes()
    with pytest.raises(db.UnversionedDatabaseError):
        db.upgrade_database(target)
    assert target.read_bytes() == before
    assert list(tmp_path.glob("*.bak")) == []


def test_backup_holds_the_pre_upgrade_data(tmp_path: Path, versions: Path) -> None:
    target = tmp_path / "data.db"
    _real_head_with_data(target)
    real_head = _write_test_revision(versions)
    backup = db.upgrade_database(target)
    assert backup is not None
    assert db.current_revision(backup) == real_head
    assert _count(backup, "deckversioncard") == 1
    assert _TEST_COLUMN not in _columns(backup, "deck")
    assert db.current_revision(target) == _TEST_REVISION
    assert _TEST_COLUMN in _columns(target, "deck")


def test_child_rows_survive_a_batch_migration(tmp_path: Path, versions: Path) -> None:
    target = tmp_path / "batch.db"
    _real_head_with_data(target)
    _write_test_revision(versions)
    db.upgrade_database(target)
    assert db.current_revision(target) == _TEST_REVISION
    assert _count(target, "deck") == 1
    assert _count(target, "deckversion") == 1
    assert _count(target, "deckversioncard") == 1
    with closing(sqlite3.connect(target)) as connection:
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_failed_migration_keeps_the_database_at_the_old_state(
    tmp_path: Path, versions: Path
) -> None:
    target = tmp_path / "fail.db"
    _real_head_with_data(target)
    real_head = _write_test_revision(versions, _FAIL)
    with pytest.raises(db.DatabaseUpgradeError, match="RuntimeError: boom") as info:
        db.upgrade_database(target)
    assert info.value.backup is not None
    assert db.current_revision(target) == real_head
    assert _count(target, "deck") == 1
    assert _count(target, "deckversioncard") == 1
    assert _TEST_COLUMN not in _columns(target, "deck")
    assert _autogen_diff(db.get_engine(target)) == []


def test_failure_message_is_one_line_and_chains_the_error(
    tmp_path: Path, versions: Path
) -> None:
    target = tmp_path / "sqlfail.db"
    _real_head_with_data(target)
    _write_test_revision(versions, '    op.execute("CREATE TABLE deck (x INTEGER)")')
    with pytest.raises(db.DatabaseUpgradeError) as info:
        db.upgrade_database(target)
    message = str(info.value)
    assert "(OperationalError: table deck already exists)" in message
    assert "[SQL" not in message
    assert "\n" not in message
    assert isinstance(info.value.__cause__, OperationalError)


def test_failure_reason_is_type_and_first_line() -> None:
    assert db._reason(ValueError("first\nsecond")) == "ValueError: first"
    assert db._reason(ValueError()) == "ValueError"
    wrapped = DBAPIError("SELECT 1", None, ValueError("inner"))
    assert db._reason(wrapped) == "ValueError: inner"
    wrapped.orig = None
    assert db._reason(wrapped).startswith("DBAPIError: ")
    assert "NoneType" not in db._reason(wrapped)
    long = db._reason(ValueError("x" * 1000))
    assert len(long) <= len("ValueError: ") + 200
    assert long.endswith("...")


def _fake_backups(directory: Path, name: str, stamps: list[str]) -> list[Path]:
    paths = [directory / f"{name}.{stamp}.bak" for stamp in stamps]
    for path in paths:
        path.write_text("old")
    return paths


def _unversioned(path: Path) -> None:
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("CREATE TABLE marker (x)")


_STAMPS = [f"2026010{n}T000000000000Z" for n in range(1, 7)]


def test_only_the_five_newest_backups_are_kept(tmp_path: Path) -> None:
    target = tmp_path / "keep.db"
    _unversioned(target)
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


def test_new_backup_is_kept_despite_future_stamps(tmp_path: Path) -> None:
    # The clock once ran ahead: five older backups have stamps in the future.
    target = tmp_path / "clock.db"
    _unversioned(target)
    future = _fake_backups(
        tmp_path, "clock.db", [f"2099010{n}T000000000000Z" for n in range(1, 6)]
    )
    backup = db.upgrade_database(target)
    assert backup is not None
    assert backup.exists()
    assert not future[0].exists()
    assert all(path.exists() for path in future[1:])
    assert len(list(tmp_path.glob("clock.db.*.bak"))) == db.KEEP_BACKUPS


def test_a_backup_that_cannot_be_deleted_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    target = tmp_path / "locked.db"
    _unversioned(target)
    old = _fake_backups(tmp_path, "locked.db", _STAMPS)
    original = Path.unlink

    def unlink(self: Path, *, missing_ok: bool = False) -> None:
        if self == old[0]:
            msg = "The file is being used by another process"
            raise PermissionError(msg)
        original(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    with caplog.at_level(logging.WARNING, logger=db.__name__):
        backup = db.upgrade_database(target)
    assert backup is not None
    assert backup.exists()
    assert old[0].exists()
    assert not old[1].exists()
    assert all(path.exists() for path in old[2:])
    assert db.current_revision(target) == db.head_revision()
    assert str(old[0]) in caplog.text


_A = "20260101T000000000000Z"
_B = "20260102T000000000000Z"
_NEW = "20260109T000000000000Z"


@pytest.mark.parametrize(
    ("db_name", "others", "keep", "deleted"),
    [
        pytest.param(
            "lib.db",
            [
                f"lib.db.{_A}.bak",
                f"lib.db.{_A}-1.bak",
                f"lib.db.{_A}-2.bak",
                f"lib.db.{_A}-10.bak",
            ],
            2,
            {f"lib.db.{_A}.bak", f"lib.db.{_A}-1.bak", f"lib.db.{_A}-2.bak"},
            id="numeric-suffix-order",
        ),
        pytest.param(
            "library.db",
            [
                f"library.db.{_A}.bak",
                f"library.db.{_B}.bak",
                f"library.db2.{_A}.bak",
                f"library.db.old.{_A}.bak",
                f"library.db.{_A}.bak.txt",
                f"xlibrary.db.{_A}.bak",
            ],
            2,
            {f"library.db.{_A}.bak"},
            id="similar-names",
        ),
        pytest.param(
            "lib (1)+[a].db",
            [
                f"lib (1)+[a].db.{_A}.bak",
                f"lib (1)+[a].db.{_B}.bak",
                f"lib 1a.db.{_A}.bak",
                f"lib (1)+[a]xdb.{_A}.bak",
            ],
            2,
            {f"lib (1)+[a].db.{_A}.bak"},
            id="regex-characters",
        ),
        pytest.param(
            "lib.db",
            [
                f"lib.db.{_A}.bak",
                "lib.db.2026.bak",
                "lib.db.20260101T000000Z.bak",
                f"lib.db.{_A}-x.bak",
                f"lib.db.{_A}--1.bak",
                "lib.db.latest.bak",
            ],
            1,
            {f"lib.db.{_A}.bak"},
            id="unparsable-stamps",
        ),
    ],
)
def test_prune_matches_only_this_files_backups(
    tmp_path: Path, db_name: str, others: list[str], keep: int, deleted: set[str]
) -> None:
    newest = tmp_path / f"{db_name}.{_NEW}.bak"
    for name in [*others, newest.name]:
        (tmp_path / name).write_text("x")
    db._prune_backups(tmp_path / db_name, newest, keep)
    remaining = {path.name for path in tmp_path.iterdir()}
    assert remaining == ({*others, newest.name} - deleted)


def test_failed_upgrade_deletes_no_backups(tmp_path: Path, versions: Path) -> None:
    target = tmp_path / "fail.db"
    command.upgrade(db.alembic_config(target), "head")
    old = _fake_backups(tmp_path, "fail.db", _STAMPS)
    _write_test_revision(versions, _FAIL)
    with pytest.raises(db.DatabaseUpgradeError):
        db.upgrade_database(target)
    assert all(path.exists() for path in old)
    assert len(list(tmp_path.glob("fail.db.*.bak"))) == len(old) + 1


def test_0005_backfills_fabrary_name_and_modified_at(tmp_path: Path) -> None:
    """0005: linked decks get their name as Fabrary name, modified = newest import."""
    target = tmp_path / "identity.db"
    config = db.alembic_config(target)
    command.upgrade(config, "0001")
    _insert_decks_at_0001(target)
    with closing(sqlite3.connect(target)) as connection:
        connection.execute(
            "UPDATE deckversion SET imported_at = '2026-03-04 05:06:07.000008'"
            " WHERE id = 2"
        )
        connection.execute("DELETE FROM deckversioncard WHERE version_id = 4")
        connection.execute("DELETE FROM deckversion WHERE deck_id = 7")
        connection.commit()
    command.upgrade(config, "0004")
    decks = _rows(target, _DECK_COLUMNS)
    before = datetime.now(UTC) - timedelta(seconds=5)
    command.upgrade(config, "0005")
    assert _rows(target, _DECK_COLUMNS) == decks
    assert _rows(target, "SELECT id, fabrary_name FROM deck ORDER BY id") == [
        (1, "One"),
        (2, None),
        (7, None),
    ]
    modified = dict(_rows(target, "SELECT id, modified_at FROM deck"))
    assert modified[1] == "2026-03-04 05:06:07.000008"
    assert modified[2] == "2026-01-01 00:00:00"
    assert modified[7] is not None  # no version: the migration time
    # The models describe the head, not 0005: compare them after the later revisions.
    command.upgrade(config, "head")
    assert _autogen_diff(db.get_engine(target)) == []
    db.dispose_engines()
    with Session(db.get_engine(target)) as session:
        stored = {deck.id: deck.modified_at for deck in session.exec(select(Deck))}
    assert stored[1] == datetime(2026, 3, 4, 5, 6, 7, 8, tzinfo=UTC)
    assert stored[7].tzinfo is not None
    assert before <= stored[7] <= datetime.now(UTC) + timedelta(seconds=5)


def test_0005_downgrade_refuses_shared_links(tmp_path: Path) -> None:
    target = tmp_path / "shared.db"
    config = db.alembic_config(target)
    command.upgrade(config, "0001")
    _insert_decks_at_0001(target)
    command.upgrade(config, "head")
    with closing(sqlite3.connect(target)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("DELETE FROM deck WHERE id = 7")
        connection.commit()
    decks = _rows(target, _DECK_COLUMNS)
    with closing(sqlite3.connect(target)) as connection:
        connection.execute("UPDATE deck SET fabrary_link = ? WHERE id = 2", (_LINK,))
        connection.commit()
    with pytest.raises(RuntimeError, match="share a Fabrary link"):
        command.downgrade(config, "0004")
    assert db.current_revision(target) == db.head_revision()
    with closing(sqlite3.connect(target)) as connection:
        connection.execute("UPDATE deck SET fabrary_link = NULL WHERE id = 2")
        connection.commit()
    command.downgrade(config, "0004")
    assert "modified_at" not in _columns(target, "deck")
    assert _rows(target, _DECK_COLUMNS) == decks
    assert _autoincrement(db.get_engine(target), "deck")
    db.dispose_engines()
    with closing(sqlite3.connect(target)) as connection:
        cursor = connection.execute(_NEW_DECK)
        connection.commit()
        assert cursor.lastrowid == 8


_MATCHUPS = "SELECT id, deck_id, hero_name, turn_order, short_note, full_note, fat_deck FROM matchuprow"


def test_0006_adds_the_import_source_and_keeps_the_matchups(tmp_path: Path) -> None:
    """0006: matchups keep their rows (no Fabrary name, no warnings); downgrade drops both."""
    target = tmp_path / "source.db"
    config = db.alembic_config(target)
    command.upgrade(config, "0001")
    _insert_decks_at_0001(target)
    command.upgrade(config, "0005")
    with closing(sqlite3.connect(target)) as connection:
        connection.executemany(
            "INSERT INTO matchuprow (id, deck_id, hero_name, turn_order, short_note,"
            " full_note, fat_deck) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(1, 1, "Kano", "first", "Race", "", 1), (2, 2, "Bravo", None, "", "x", 0)],
        )
        connection.execute(
            "INSERT INTO ackfingerprintrow (matchup_id, fingerprint) VALUES (1, 'f')"
        )
        connection.commit()
    matchups = _rows(target, _MATCHUPS)
    command.upgrade(config, "0006")
    assert _rows(target, _MATCHUPS) == matchups
    assert _rows(target, "SELECT fabrary_name FROM matchuprow") == [(None,), (None,)]
    assert _count(target, "importwarningrow") == 0
    with closing(sqlite3.connect(target)) as connection:
        connection.execute(
            "INSERT INTO importwarningrow (matchup_id, position, message)"
            " VALUES (1, 0, '-1x A: left out')"
        )
        connection.execute("UPDATE matchuprow SET fabrary_name = 'Kano' WHERE id = 1")
        connection.commit()
    command.upgrade(config, "head")
    assert _autogen_diff(db.get_engine(target)) == []
    db.dispose_engines()
    command.downgrade(config, "0005")
    assert "importwarningrow" not in _tables(target)
    assert "fabrary_name" not in _columns(target, "matchuprow")
    # Back through 0009, whose downgrade copies the one note into both columns.
    assert _rows(target, _MATCHUPS) == [
        (1, 1, "Kano", "first", "Race", "Race", 1),
        (2, 2, "Bravo", None, "x", "x", 0),
    ]
    assert _count(target, "ackfingerprintrow") == 1


_OLD_NOTES = [
    (1, "Race", "", "Race"),
    (2, "", "Block early.", "Block early."),
    (3, "Race", "Block early.\nThen attack.", "Race\nBlock early.\nThen attack."),
    (4, " Same\ntext ", " Same\ntext ", " Same\ntext "),
    (5, "", "", ""),
    (6, " \n\t", "  Kept as typed \n", "  Kept as typed \n"),
]
"""Matchup id, short and full note at 0008, and the note 0009 makes of them."""


def _matchups_at_0008(path: Path) -> None:
    """Upgrade a new file to 0008 with the ``_OLD_NOTES`` matchups and child rows."""
    config = db.alembic_config(path)
    command.upgrade(config, "0001")
    _insert_decks_at_0001(path)
    command.upgrade(config, "0008")
    with closing(sqlite3.connect(path)) as connection:
        connection.executemany(
            "INSERT INTO matchuprow (id, deck_id, hero_name, short_note, full_note,"
            " fat_deck) VALUES (?, 1, 'Hero ' || ?, ?, ?, 0)",
            [(number, number, short, full) for number, short, full, _ in _OLD_NOTES],
        )
        connection.execute(
            "INSERT INTO rulerow (id, deck_id, rule_json) VALUES ('r', 1, '{}')"
        )
        connection.execute(
            "INSERT INTO disabledrulerow (matchup_id, rule_id) VALUES (1, 'r')"
        )
        connection.execute(
            "INSERT INTO ackfingerprintrow (matchup_id, fingerprint) VALUES (2, 'f')"
        )
        connection.execute(
            "INSERT INTO importwarningrow (matchup_id, position, message)"
            " VALUES (3, 0, '-1x A: left out')"
        )
        connection.commit()


_CHILD_TABLES = ("disabledrulerow", "ackfingerprintrow", "importwarningrow")


def test_0009_combines_the_notes(tmp_path: Path) -> None:
    target = tmp_path / "notes.db"
    _matchups_at_0008(target)
    command.upgrade(db.alembic_config(target), "0009")
    assert _rows(target, "SELECT id, note FROM matchuprow ORDER BY id") == [
        (number, note) for number, _, _, note in _OLD_NOTES
    ]
    assert {"short_note", "full_note"}.isdisjoint(_columns(target, "matchuprow"))
    assert [_count(target, table) for table in _CHILD_TABLES] == [1, 1, 1]
    db.dispose_engines()


def test_0009_downgrade_copies_the_note_to_both(tmp_path: Path) -> None:
    target = tmp_path / "notes_down.db"
    _matchups_at_0008(target)
    config = db.alembic_config(target)
    command.upgrade(config, "0009")
    command.downgrade(config, "0008")
    assert "note" not in _columns(target, "matchuprow")
    assert _rows(
        target, "SELECT id, short_note, full_note FROM matchuprow ORDER BY id"
    ) == [(number, note, note) for number, _, _, note in _OLD_NOTES]
    assert [_count(target, table) for table in _CHILD_TABLES] == [1, 1, 1]
    db.dispose_engines()


def test_0010_drops_the_per_version_layouts(tmp_path: Path) -> None:
    target = tmp_path / "layouts.db"
    config = db.alembic_config(target)
    command.upgrade(config, "0009")
    with closing(sqlite3.connect(target)) as connection:
        connection.executemany(
            "INSERT INTO appsetting (name, value) VALUES (?, ?)",
            [
                ("pdf_layout_full", "{}"),
                ("pdf_layout_compact", "{}"),
                ("pitch_display", "dots"),
            ],
        )
        connection.commit()
    command.upgrade(config, "0010")
    assert _rows(target, "SELECT name, value FROM appsetting") == [
        ("pitch_display", "dots")
    ]
    db.dispose_engines()


_NEW_LL_DECK = _NEW_DECK_AT_HEAD.replace("'CC'", "'LL'")


def test_0008_accepts_living_legend_and_keeps_the_decks(tmp_path: Path) -> None:
    target = tmp_path / "ll.db"
    config = db.alembic_config(target)
    command.upgrade(config, "0001")
    _insert_decks_at_0001(target)
    command.upgrade(config, "0007")
    decks = _rows(target, _DECK_COLUMNS)
    with (
        closing(sqlite3.connect(target)) as connection,
        pytest.raises(sqlite3.IntegrityError, match="ck_deck_format"),
    ):
        connection.execute(_NEW_LL_DECK)
    assert db.upgrade_database(target) is not None
    assert _rows(target, _DECK_COLUMNS) == decks
    assert _count(target, "deckversioncard") == 4
    db.dispose_engines()
    with closing(sqlite3.connect(target)) as connection:
        assert connection.execute(_NEW_LL_DECK).lastrowid == 8
        connection.commit()


def test_0008_downgrade_refuses_living_legend_decks(tmp_path: Path) -> None:
    target = tmp_path / "ll_down.db"
    config = db.alembic_config(target)
    db.upgrade_database(target)
    db.dispose_engines()
    with closing(sqlite3.connect(target)) as connection:
        connection.execute(_NEW_DECK_AT_HEAD)
        connection.execute(_NEW_LL_DECK)
        connection.commit()
    with pytest.raises(RuntimeError, match=r"Living Legend decks \(D\)"):
        command.downgrade(config, "0007")
    assert db.current_revision(target) == db.head_revision()
    with closing(sqlite3.connect(target)) as connection:
        connection.execute("DELETE FROM deck WHERE format = 'LL'")
        connection.commit()
    command.downgrade(config, "0007")
    assert db.current_revision(target) == "0007"
    assert _rows(target, "SELECT id, format FROM deck") == [(1, "CC")]
    assert _autoincrement(db.get_engine(target), "deck")
    db.dispose_engines()
    with closing(sqlite3.connect(target)) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="ck_deck_format"):
            connection.execute(_NEW_LL_DECK)
        # The deleted LL deck's id (2) stays used.
        assert connection.execute(_NEW_DECK_AT_HEAD).lastrowid == 3


def test_0011_adds_the_review_tables_and_the_archive_flag(tmp_path: Path) -> None:
    """0011: matchups and their child rows stay, none is archived; downgrade drops all."""
    target = tmp_path / "review.db"
    _matchups_at_0008(target)
    config = db.alembic_config(target)
    command.upgrade(config, "0010")
    before = _rows(target, "SELECT id, deck_id, hero_name, note FROM matchuprow")
    command.upgrade(config, "0011")
    assert (
        _rows(target, "SELECT id, deck_id, hero_name, note FROM matchuprow") == before
    )
    assert {
        archived for (archived,) in _rows(target, "SELECT archived FROM matchuprow")
    } == {0}
    assert [_count(target, table) for table in _CHILD_TABLES] == [1, 1, 1]
    for table in (
        "pendingreviewrow",
        "pendingchoicerow",
        "pendingfixrow",
        "changelogrow",
    ):
        assert _count(target, table) == 0
    with (
        closing(sqlite3.connect(target)) as connection,
        pytest.raises(sqlite3.IntegrityError),  # no default is left behind
    ):
        connection.execute(
            "INSERT INTO matchuprow (deck_id, hero_name, note, fat_deck)"
            " VALUES (1, 'New', '', 0)"
        )
    later = {d[0] for d in _autogen_diff(db.get_engine(target))}
    # Only what 0012 and 0014 add is missing and what 0017 drops is left over.
    assert later <= {
        "add_table",
        "add_column",
        "add_constraint",
        "remove_constraint",
        "remove_table",
        "remove_index",
        "remove_column",
    }
    db.dispose_engines()
    command.downgrade(config, "0010")
    assert "archived" not in _columns(target, "matchuprow")
    assert "pendingreviewrow" not in _tables(target)
    assert "changelogrow" not in _tables(target)
    assert (
        _rows(target, "SELECT id, deck_id, hero_name, note FROM matchuprow") == before
    )
    assert [_count(target, table) for table in _CHILD_TABLES] == [1, 1, 1]
    db.dispose_engines()


def test_variants_upgrade_keeps_matchups_and_child_rows(tmp_path: Path) -> None:
    target = tmp_path / "variants.db"
    _matchups_at_0008(target)
    config = db.alembic_config(target)
    command.upgrade(config, "0013")
    query = "SELECT id, deck_id, hero_name, note FROM matchuprow ORDER BY id"
    before = _rows(target, query)
    command.upgrade(config, "0014")
    assert _rows(target, query) == before
    assert set(_rows(target, "SELECT kind, variant_name FROM matchuprow")) == {
        ("plain", "")
    }
    assert [_count(target, table) for table in _CHILD_TABLES] == [1, 1, 1]
    db.dispose_engines()
    command.downgrade(config, "0013")
    assert _rows(target, query) == before
    assert "kind" not in _columns(target, "matchuprow")
    assert [_count(target, table) for table in _CHILD_TABLES] == [1, 1, 1]
    db.dispose_engines()


def test_variants_downgrade_refused_while_one_exists(tmp_path: Path) -> None:
    target = tmp_path / "variants_down.db"
    _matchups_at_0008(target)
    config = db.alembic_config(target)
    command.upgrade(config, "0014")
    with closing(sqlite3.connect(target)) as connection:
        connection.execute("UPDATE matchuprow SET kind = 'first' WHERE id = 1")
        connection.commit()
    with pytest.raises(RuntimeError, match="variants"):
        command.downgrade(config, "0013")
    assert "kind" in _columns(target, "matchuprow")
    db.dispose_engines()


def _turn_orders_at_0014(path: Path) -> None:
    """Make a 0014 file with turn-order choices, child rows and used-up deck ids."""
    _matchups_at_0008(path)
    command.upgrade(db.alembic_config(path), "0014")
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("UPDATE matchuprow SET turn_order = 'first' WHERE id = 1")
        connection.execute("UPDATE matchuprow SET turn_order = 'second' WHERE id = 2")
        connection.execute("UPDATE sqlite_sequence SET seq = 40 WHERE name = 'deck'")
        connection.commit()


_TURNS = (
    "SELECT id, turn_order FROM matchuprow ORDER BY id",
    "SELECT id, turn_order_default FROM deck ORDER BY id",
    "SELECT seq FROM sqlite_sequence WHERE name = 'deck'",
)


def test_no_preference_upgrade_keeps_data(tmp_path: Path) -> None:
    target = tmp_path / "turns.db"
    _turn_orders_at_0014(target)
    before = [_rows(target, query) for query in _TURNS]
    config = db.alembic_config(target)
    command.upgrade(config, "0015")
    assert [_rows(target, query) for query in _TURNS] == before
    assert [_count(target, table) for table in _CHILD_TABLES] == [1, 1, 1]
    db.dispose_engines()
    command.downgrade(config, "0014")
    assert [_rows(target, query) for query in _TURNS] == before
    assert [_count(target, table) for table in _CHILD_TABLES] == [1, 1, 1]
    db.dispose_engines()


@pytest.mark.parametrize(
    "update",
    [
        "UPDATE matchuprow SET turn_order = 'no_preference' WHERE id = 1",
        "UPDATE deck SET turn_order_default = 'no_preference' WHERE id = 1",
    ],
)
def test_no_preference_downgrade_refused_while_used(
    tmp_path: Path, update: str
) -> None:
    target = tmp_path / "turns_down.db"
    _turn_orders_at_0014(target)
    config = db.alembic_config(target)
    command.upgrade(config, "0015")
    with closing(sqlite3.connect(target)) as connection:
        connection.execute(update)
        connection.commit()
    with pytest.raises(RuntimeError, match="No preference"):
        command.downgrade(config, "0014")
    assert db.current_revision(target) == "0015"
    db.dispose_engines()


def test_0017_keeps_versions_and_drops_the_log(tmp_path: Path) -> None:
    target = tmp_path / "log.db"
    _matchups_at_0008(target)
    config = db.alembic_config(target)
    command.upgrade(config, "0016")
    with closing(sqlite3.connect(target)) as connection:
        connection.execute(
            "INSERT INTO changelogrow (deck_id, at, kind, summary_json)"
            " VALUES (1, '2026-12-01 00:00:00', 'sync', '{}')"
        )
        connection.commit()
    queries = (
        "SELECT id, deck_id FROM deckversion ORDER BY id",
        "SELECT * FROM deckversioncard ORDER BY id",
        _DECK_COLUMNS,
        "SELECT seq FROM sqlite_sequence WHERE name = 'deck'",
    )
    before = [_rows(target, query) for query in queries]
    assert before[0]
    assert before[1]
    command.upgrade(config, "0017")
    assert [_rows(target, query) for query in queries] == before
    assert "changelogrow" not in _tables(target)
    assert "imported_at" not in _columns(target, "deckversion")
    db.dispose_engines()
    command.downgrade(config, "0016")
    assert [_rows(target, query) for query in queries] == before
    assert _count(target, "changelogrow") == 0
    assert "imported_at" in _columns(target, "deckversion")
    db.dispose_engines()


def test_0019_drops_rules(tmp_path: Path) -> None:
    target = tmp_path / "lines.db"
    _matchups_at_0008(target)
    config = db.alembic_config(target)
    command.upgrade(config, "0018")
    with closing(sqlite3.connect(target)) as connection:
        connection.execute(
            "INSERT INTO rulerow (id, deck_id, rule_json) VALUES ('s', 1, '{}')"
        )
        connection.execute(
            "INSERT INTO pairackrow (deck_id, first_rule_id, second_rule_id)"
            " VALUES (1, 'r', 's')"
        )
        connection.execute(
            "INSERT INTO pendingfixrow (deck_id, rule_id, card_name, card_pitch,"
            " fix) VALUES (1, 'r', 'A', 1, 'drop')"
        )
        connection.commit()
    tables = ("rulerow", "disabledrulerow", "pairackrow", "pendingfixrow")
    assert [_count(target, table) for table in tables] == [2, 1, 1, 1]
    command.upgrade(config, "0019")
    assert [_count(target, table) for table in tables] == [0, 0, 0, 0]
    assert _count(target, "matchuprow") > 0
    assert _count(target, "ackfingerprintrow") == 1  # stale, inert
    db.dispose_engines()
    command.downgrade(config, "0018")
    assert [_count(target, table) for table in tables] == [0, 0, 0, 0]
    db.dispose_engines()


def test_0020_keeps_waiting_matchups(tmp_path: Path) -> None:
    """The old inbox's entries wait for release, also beside a held row of their name."""
    target = tmp_path / "unasked.db"
    _matchups_at_0008(target)
    config = db.alembic_config(target)
    command.upgrade(config, "0019")
    with closing(sqlite3.connect(target)) as connection:
        connection.executemany(
            "INSERT INTO fabrarymatchuprow (deck_id, name, matchup_json, held,"
            " problem) VALUES (1, ?, ?, ?, ?)",
            [
                ("Aggro", "{}", 0, "unknown card"),
                ("Bravo", '{"old": 1}', 0, None),
                ("Bravo", '{"new": 1}', 1, None),
            ],
        )
        connection.commit()
    command.upgrade(config, "0020")
    sql = "SELECT name, matchup_json, held FROM fabrarymatchuprow ORDER BY id"
    assert _rows(target, sql) == [
        ("Aggro", "{}", 0),
        ("Bravo", '{"old": 1}', 0),
        ("Bravo", '{"new": 1}', 1),
    ]
    assert "problem" not in _columns(target, "fabrarymatchuprow")
    with closing(sqlite3.connect(target)) as connection:
        connection.execute(
            "INSERT INTO fabrarymatchuprow (deck_id, name, matchup_json, held)"
            " VALUES (1, 'Aggro', '{\"second\": 1}', 0)"
        )
        connection.commit()
    db.dispose_engines()
    command.downgrade(config, "0019")
    assert _rows(target, sql) == [
        ("Aggro", "{}", 0),
        ("Bravo", '{"old": 1}', 0),
        ("Bravo", '{"new": 1}', 1),
    ]
    assert "problem" in _columns(target, "fabrarymatchuprow")
    db.dispose_engines()


def _v2_json(rule: Rule) -> str:
    """Return ``rule`` as version 2 stored it (no listed heroes)."""
    data = json.loads(rule.to_json())
    data["version"] = 2
    if data["condition"] is not None:
        del data["condition"]["heroes"]
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def test_0021_rule_json_version_3(tmp_path: Path) -> None:
    target = tmp_path / "heroes.db"
    _matchups_at_0008(target)
    config = db.alembic_config(target)
    command.upgrade(config, "0020")
    general = Rule(
        id="01968a2e-4c1d-7a3b-9f00-0123456789a1",
        name="Ira's Ü plan",
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"aggro"})),
        lines=(Line.card(Side.ADD, CardKey("Ira's Ü", Pitch.RED), 2),),
        priority=0,
    )
    hero = Rule(
        id="01968a2e-4c1d-7a3b-9f00-0123456789a2",
        scope=HeroScope(hero=CardKey("Kano")),
        lines=(Line.card(Side.REMOVE, CardKey("A", Pitch.BLUE), 1),),
        priority=0,
    )
    old = [(r.id, _v2_json(r)) for r in (general, hero)]
    with closing(sqlite3.connect(target)) as connection:
        connection.executemany(
            "INSERT INTO rulerow (id, deck_id, rule_json) VALUES (?, 1, ?)", old
        )
        connection.commit()
    command.upgrade(config, "0021")
    sql = "SELECT id, rule_json FROM rulerow ORDER BY id"
    assert _rows(target, sql) == [
        (general.id, general.to_json()),
        (hero.id, hero.to_json()),
    ]

    listed = general.replace(
        id="01968a2e-4c1d-7a3b-9f00-0123456789a3",
        condition=Condition(heroes=frozenset({CardKey("Kano")})),
    )
    with closing(sqlite3.connect(target)) as connection:
        connection.execute(
            "INSERT INTO rulerow (id, deck_id, rule_json) VALUES (?, 1, ?)",
            (listed.id, listed.to_json()),
        )
        connection.execute(
            "INSERT INTO disabledrulerow (matchup_id, rule_id) VALUES (1, ?)",
            (listed.id,),
        )
        connection.execute(
            "INSERT INTO pairackrow (deck_id, first_rule_id, second_rule_id)"
            " VALUES (1, ?, ?)",
            (general.id, listed.id),
        )
        connection.execute(
            "INSERT INTO pendingfixrow (deck_id, rule_id, card_name, card_pitch,"
            " fix) VALUES (1, ?, 'A', 1, 'drop')",
            (listed.id,),
        )
        connection.commit()
    db.dispose_engines()
    command.downgrade(config, "0020")
    assert _rows(target, sql) == old
    disabled = "SELECT rule_id FROM disabledrulerow"
    assert _rows(target, disabled) == []
    assert _count(target, "pairackrow") == 0
    assert _count(target, "pendingfixrow") == 0
    db.dispose_engines()


def test_0021_refuses_a_rule_of_another_version(tmp_path: Path) -> None:
    target = tmp_path / "odd.db"
    _matchups_at_0008(target)
    config = db.alembic_config(target)
    command.upgrade(config, "0020")
    with closing(sqlite3.connect(target)) as connection:
        connection.execute(
            "INSERT INTO rulerow (id, deck_id, rule_json)"
            ' VALUES (\'r\', 1, \'{"version": 1, "id": "r"}\')'
        )
        connection.commit()
    with pytest.raises(ValueError, match="version 1, not 2"):
        command.upgrade(config, "0021")
    db.dispose_engines()


def _setting(path: Path, name: str) -> str | None:
    with closing(sqlite3.connect(path)) as connection:
        row = connection.execute(
            "SELECT value FROM appsetting WHERE name = ?", (name,)
        ).fetchone()
    return None if row is None else row[0]


def test_0023_turns_nicknames_into_selected_aliases(tmp_path: Path) -> None:
    """0023: each nickname becomes the one selected alias; the downgrade keeps those."""
    target = tmp_path / "aliases.db"
    config = db.alembic_config(target)
    command.upgrade(config, "0022")
    nicknames = {"Arakni, Marionette": "Mario", "Kano, Dracai of Aether": "Wiz"}
    with closing(sqlite3.connect(target)) as connection:
        connection.execute(
            "INSERT INTO appsetting (name, value) VALUES ('hero_nicknames', ?)",
            (json.dumps({"nicknames": nicknames}),),
        )
        connection.commit()
    command.upgrade(config, "0023")
    assert _setting(target, "hero_nicknames") is None
    assert json.loads(_setting(target, "hero_aliases") or "") == {
        "aliases": {hero: [nick] for hero, nick in nicknames.items()},
        "selected": nicknames,
    }
    with closing(sqlite3.connect(target)) as connection:
        connection.execute(
            "UPDATE appsetting SET value = ? WHERE name = 'hero_aliases'",
            (
                json.dumps(
                    {
                        "aliases": {"Kano, Dracai of Aether": ["Wiz", "Wizard"]},
                        "selected": {"Kano, Dracai of Aether": "Wizard"},
                    }
                ),
            ),
        )
        connection.commit()
    command.downgrade(config, "0022")
    assert _setting(target, "hero_aliases") is None
    assert json.loads(_setting(target, "hero_nicknames") or "") == {
        "nicknames": {"Kano, Dracai of Aether": "Wizard"}
    }


def test_0023_leaves_no_setting_and_drops_an_unreadable_one(tmp_path: Path) -> None:
    """0023: no row stays no row (the defaults apply); junk is dropped."""
    target = tmp_path / "none.db"
    config = db.alembic_config(target)
    command.upgrade(config, "0022")
    command.upgrade(config, "0023")
    assert _count(target, "appsetting") == 0
    command.downgrade(config, "0022")
    with closing(sqlite3.connect(target)) as connection:
        connection.execute(
            "INSERT INTO appsetting (name, value) VALUES ('hero_nicknames', 'junk')"
        )
        connection.commit()
    command.upgrade(config, "0023")
    assert _count(target, "appsetting") == 0


def test_0023_skips_only_the_nicknames_the_new_rules_refuse(tmp_path: Path) -> None:
    """0023: "Mirror" and a loosely repeated nickname go; the others stay."""
    target = tmp_path / "skips.db"
    config = db.alembic_config(target)
    command.upgrade(config, "0022")
    nicknames = {"A": "Mirror", "B": "Jo-Jo", "C": "jo jo", "D": "Fine"}
    with closing(sqlite3.connect(target)) as connection:
        connection.execute(
            "INSERT INTO appsetting (name, value) VALUES ('hero_nicknames', ?)",
            (json.dumps({"nicknames": nicknames}),),
        )
        connection.commit()
    command.upgrade(config, "0023")
    kept = {"B": "Jo-Jo", "D": "Fine"}
    assert json.loads(_setting(target, "hero_aliases") or "") == {
        "aliases": {hero: [nick] for hero, nick in kept.items()},
        "selected": kept,
    }
