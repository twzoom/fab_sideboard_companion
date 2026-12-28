"""Tests for the engine, the session helper and opening a library file.

``fixtures/library_0023.sql`` is the schema of the libraries that exist from
when migrations made them, ``fixtures/library_combined_tags.sql`` the same with the
table of combined tags. Both are frozen: never regenerate them, or these tests no
longer show that existing files keep working.
"""

import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from typing import TYPE_CHECKING, Any

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import OperationalError
from sqlmodel import SQLModel, select

from fab_sideboard_companion.domain.enums import Format, Pitch, TurnOrder
from fab_sideboard_companion.pdf.settings import PdfSettings, load_layout
from fab_sideboard_companion.store import db, repo
from fab_sideboard_companion.store.models import Deck, PendingReviewRow, RuleRow
from tests.store.plans_helpers import new_deck

if TYPE_CHECKING:
    from sqlalchemy import Engine

    from fab_sideboard_companion.cards.database import CardDatabase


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
    db.open_library(target)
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


def test_get_engine_is_cached_per_file_and_disposable(tmp_path: Path) -> None:
    first = db.get_engine(tmp_path / "c.db")
    assert db.get_engine(tmp_path / "c.db") is first
    assert db.get_engine(tmp_path / "d.db") is not first
    db.dispose_engines()
    assert db.get_engine(tmp_path / "c.db") is not first


def test_relative_and_absolute_paths_share_one_engine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert db.get_engine("rel.db") is db.get_engine(tmp_path / "rel.db")


_FIXTURES = Path(__file__).parents[1] / "fixtures"
_EXISTING = _FIXTURES / "library_0023.sql"
_WITH_COMBINED_TAGS = _FIXTURES / "library_combined_tags.sql"


def _script(path: Path, script: str) -> Path:
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(script)
    return path


def _existing(path: Path) -> Path:
    return _script(path, _EXISTING.read_text(encoding="utf-8"))


def _new_deck(name: str) -> Deck:
    return Deck(
        name=name,
        format=Format.CC,
        hero_name="Dorinthea",
        hero_pitch=Pitch.WHITE,
        turn_order_default=TurnOrder.FIRST,
        card_db_version="v1",
    )


def _tables(path: Path) -> set[str]:
    with closing(sqlite3.connect(path)) as connection:
        rows = connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        return {row[0] for row in rows}


def _model_tables() -> set[str]:
    return set(SQLModel.metadata.tables)


@pytest.mark.parametrize("empty_file", [False, True])
def test_a_new_library_is_created_from_the_models(
    tmp_path: Path, *, empty_file: bool
) -> None:
    target = tmp_path / "new" / "library.db"
    if empty_file:
        target.parent.mkdir()
        target.touch()
    db.open_library(target)
    assert _tables(target) - {"sqlite_sequence"} == _model_tables()
    before = target.read_bytes()
    db.open_library(target)
    assert target.read_bytes() == before


def test_a_failed_creation_can_be_repeated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "half.db"
    create_all = SQLModel.metadata.create_all

    def fail(connection: sa.Connection) -> None:
        create_all(connection)
        msg = "disk full"
        raise OSError(msg)

    with monkeypatch.context() as patch:
        patch.setattr(SQLModel.metadata, "create_all", fail)
        with pytest.raises(db.LibraryFileError, match=r"disk full"):
            db.open_library(target)
    assert _tables(target) == set()
    db.open_library(target)
    assert _tables(target) - {"sqlite_sequence"} == _model_tables()


def test_an_existing_library_gets_added_tables(tmp_path: Path) -> None:
    target = _existing(tmp_path / "an old #1.db")  # the path is used in a URI
    script = "INSERT INTO appsetting (name, value) VALUES ('kept', 'yes')"
    _script(target, script)
    had = _tables(target)
    assert had.isdisjoint(db.ADDED_TABLES)
    db.open_library(target)
    assert _tables(target) == had | db.ADDED_TABLES
    with closing(sqlite3.connect(target)) as connection:
        assert connection.execute("SELECT name, value FROM appsetting").fetchall() == [
            ("kept", "yes")
        ]
        assert not connection.execute("SELECT * FROM combinedtagrow").fetchall()
    before = target.read_bytes()
    db.open_library(target)
    assert target.read_bytes() == before


def test_two_opens_at_once_add_the_tables_once(tmp_path: Path) -> None:
    target = _existing(tmp_path / "old.db")
    had = _tables(target)
    with ThreadPoolExecutor(8) as pool:
        for opened in [pool.submit(db.open_library, target) for _ in range(8)]:
            opened.result()
    assert _tables(target) == had | db.ADDED_TABLES


def test_a_failed_update_can_be_repeated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _existing(tmp_path / "old.db")
    had = _tables(target)
    create_all = SQLModel.metadata.create_all

    def fail(connection: sa.Connection, tables: list[sa.Table]) -> None:
        create_all(connection, tables=tables)
        msg = "disk full"
        raise OSError(msg)

    with monkeypatch.context() as patch:
        patch.setattr(SQLModel.metadata, "create_all", fail)
        with pytest.raises(db.LibraryFileError, match=r"updated once.*disk full"):
            db.open_library(target)
    assert _tables(target) == had
    db.open_library(target)
    assert _tables(target) == had | db.ADDED_TABLES


def test_a_read_only_library_that_needs_an_update_is_refused(tmp_path: Path) -> None:
    target = _existing(tmp_path / "old.db")
    before = target.read_bytes()
    target.chmod(0o444)
    try:
        with pytest.raises(db.LibraryFileError) as info:
            db.open_library(target)
    finally:
        target.chmod(0o644)
    assert "has to be updated once" in str(info.value)
    assert "readonly" in info.value.reason
    assert target.read_bytes() == before
    db.open_library(target)
    target.chmod(0o444)
    try:
        db.open_library(target)  # nothing to update: reading is enough
    finally:
        target.chmod(0o644)


@pytest.mark.parametrize(
    ("path", "uri"),
    [
        (PureWindowsPath(r"C:\my decks\a #1.db"), "file:///C:/my%20decks/a%20%231.db"),
        (PureWindowsPath(r"\\server\share\a.db"), "file:////server/share/a.db"),
        (PurePosixPath("/home/me/a?.db"), "file:///home/me/a%3F.db"),
    ],
    ids=["drive", "network", "posix"],
)
def test_the_uri_has_no_host(path: PurePath, uri: str) -> None:
    """SQLite refuses a URI with one, so a library on a share could not be updated."""
    assert db._existing_file_uri(path) == f"{uri}?mode=rw"


def test_a_vanished_library_is_not_created_half(tmp_path: Path) -> None:
    gone = tmp_path / "gone.db"
    with pytest.raises(OperationalError):
        db._add_tables(gone)
    assert not gone.exists()


def test_an_existing_library_opens_reads_and_writes(tmp_path: Path) -> None:
    target = _existing(tmp_path / "old.db")
    db.open_library(target)
    with db.get_session(db.get_engine(target)) as session:
        deck = _new_deck("D")
        session.add(deck)
        session.flush()
        assert deck.id is not None
        session.add(RuleRow(id="r1", deck_id=deck.id, rule_json="{}"))
        session.add(PendingReviewRow(deck_id=deck.id, stage_json="{}"))
        session.commit()
    db.dispose_engines()
    db.open_library(target)
    with db.get_session(db.get_engine(target)) as session:
        assert [d.name for d in session.exec(select(Deck))] == ["D"]
        assert session.exec(select(RuleRow.id)).all() == ["r1"]
        assert session.exec(select(PendingReviewRow.stage_json)).all() == ["{}"]


_REMOVED_ROWS = """
INSERT INTO matchupnoticerow (deck_id, kind, hero_name) VALUES (1, 'suggested', 'Kano');
INSERT INTO skippedfabraryrow (deck_id, name) VALUES (1, 'Aggro');
INSERT INTO appsetting (name, value) VALUES ('pitch_display', 'dots');
INSERT INTO appsetting (name, value)
VALUES ('pdf_layout', '{"base_font_pt": 9, "min_font_pt": 6}');
"""


def test_a_library_with_removed_tables_works(
    tmp_path: Path, card_db: CardDatabase
) -> None:
    """Tables, rows and settings no model knows anymore do no harm."""
    target = _existing(tmp_path / "old.db")
    db.open_library(target)
    with db.get_session(db.get_engine(target)) as session:
        new_deck(session, card_db, "Old")
        session.commit()
    db.dispose_engines()
    _script(target, _REMOVED_ROWS)
    db.open_library(target)
    with db.get_session(db.get_engine(target)) as session:
        (deck,) = repo.list_decks(session)
        assert load_layout(repo.get_pdf_layout(session)) == PdfSettings.defaults()
        repo.set_pdf_layout(session, PdfSettings.defaults().layout_json())
        repo.delete_deck(session, deck)
        session.commit()
        assert repo.list_decks(session) == []
    with closing(sqlite3.connect(target)) as connection:
        left = connection.execute(
            "SELECT deck_id FROM matchupnoticerow "
            "UNION ALL SELECT deck_id FROM skippedfabraryrow"
        )
        assert left.fetchall() == []


@pytest.mark.parametrize(
    ("script", "missing"),
    [
        ("ALTER TABLE deck DROP COLUMN fabrary_name", "it lacks deck.fabrary_name"),
        ("CREATE TABLE deck (id INTEGER)", "it lacks"),
        ("CREATE TABLE marker (x)", "it lacks"),
        ("CREATE VIEW deck AS SELECT 1 AS id", "it lacks"),
        ("CREATE VIEW combinedtagrow AS SELECT 1 AS id", "it lacks combinedtagrow"),
        ("", "not a database"),
    ],
    ids=["column", "one app table", "unrelated", "view", "added", "not a database"],
)
def test_other_files_are_refused_untouched(
    tmp_path: Path, script: str, missing: str
) -> None:
    target = tmp_path / "other.db"
    if "DROP COLUMN" in script or "combinedtagrow" in script:
        _existing(target)
    if script:
        _script(target, script)
    else:
        target.write_bytes(b"not a database" * 100)
    before = target.read_bytes()
    with pytest.raises(db.LibraryFileError) as info:
        db.open_library(target)
    message = str(info.value)
    assert str(target) in message
    assert missing in message
    # The table the app would add isn't what is wrong with the file.
    assert "combinedtagrow" in script or "combinedtagrow" not in message
    assert "\n" not in message
    assert target.read_bytes() == before
    assert list(tmp_path.iterdir()) == [target]


def test_extra_tables_and_columns_are_ignored(tmp_path: Path) -> None:
    target = _existing(tmp_path / "extra.db")
    _script(target, "CREATE TABLE zz (x); ALTER TABLE deck ADD COLUMN zz VARCHAR;")
    db.open_library(target)
    with db.get_session(db.get_engine(target)) as session:
        session.add(_new_deck("D"))
        session.commit()


@pytest.mark.parametrize("existing", [False, True])
def test_deck_ids_are_never_reused(tmp_path: Path, *, existing: bool) -> None:
    target = tmp_path / "ids.db"
    if existing:
        _existing(target)
    db.open_library(target)
    with db.get_session(db.get_engine(target)) as session:
        first = _new_deck("first")
        session.add(first)
        session.commit()
        given = first.id
        session.delete(first)
        session.commit()
        second = _new_deck("second")
        session.add(second)
        session.commit()
        assert given is not None
        assert second.id is not None
        assert second.id > given


def _autoincrement(engine: Engine, table: str) -> bool:
    """Return whether the table's id is AUTOINCREMENT (reflection doesn't say)."""
    query = sa.text("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = :t")
    with engine.connect() as connection:
        sql = connection.execute(query, {"t": table}).scalar_one()
    return "AUTOINCREMENT" in sql.upper()


def _constraints(engine: Engine, table: str) -> dict[str, Any]:
    """Reflect what decides whether a row can be written and what a delete does."""
    inspector = sa.inspect(engine)
    return {
        "autoincrement": _autoincrement(engine, table),
        "columns": sorted(
            (c["name"], str(c["type"]), c["nullable"], c["default"])
            for c in inspector.get_columns(table)
        ),
        "pk": inspector.get_pk_constraint(table),
        "fks": sorted(inspector.get_foreign_keys(table), key=str),
        "uniques": sorted(inspector.get_unique_constraints(table), key=str),
        "checks": sorted(inspector.get_check_constraints(table), key=str),
    }


@pytest.mark.parametrize("library", [_EXISTING, _WITH_COMBINED_TAGS])
def test_the_models_fit_an_existing_library(tmp_path: Path, library: Path) -> None:
    """A failure means existing files need more than a model change.

    ``docs/README.md`` "Database" says what. Only the models' columns and the
    constraints on them count: a dropped table or nullable column may stay.
    """
    target = _script(tmp_path / "old.db", library.read_text(encoding="utf-8"))
    db.open_library(target)
    old = db.get_engine(target)
    new = db.get_engine(tmp_path / "new.db")
    SQLModel.metadata.create_all(new)
    for table in SQLModel.metadata.sorted_tables:
        was = _constraints(old, table.name)
        now = _constraints(new, table.name)
        columns = {column.name for column in table.columns}
        dropped: list[str] = []
        for name, _type, nullable, default in was["columns"]:
            if name not in columns:
                assert nullable or default is not None, f"{table.name}.{name}"
                dropped.append(name)
        was["checks"] = [
            check
            for check in was["checks"]
            if not any(re.search(rf"\b{name}\b", check["sqltext"]) for name in dropped)
        ]
        was["columns"] = [c for c in was["columns"] if c[0] in columns]
        for key in ("fks", "uniques"):
            field = "constrained_columns" if key == "fks" else "column_names"
            was[key] = [c for c in was[key] if set(c[field]) <= columns]
        assert was == now, table.name


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (ValueError("first\nsecond"), "ValueError: first"),
        (ValueError(), "ValueError"),
        (OperationalError("SELECT 1", {}, OSError("locked")), "OSError: locked"),
        (ValueError("x" * 300), "ValueError: " + "x" * 197 + "..."),
    ],
    ids=["first line", "no message", "no SQL", "cut"],
)
def test_failure_reason_is_type_and_first_line(error: Exception, expected: str) -> None:
    assert db._reason(error) == expected
