"""SQLite engine, session helper and the check that a file is a deck library.

The database is one file. Its location is, in order: the explicit ``path``
argument, the ``FAB_SIDEBOARD_DB`` environment variable, then ``library.db`` in
the OS user data folder (``platformdirs``). Foreign keys are switched on for
every connection (SQLite has them off by default), which the ``ON DELETE
CASCADE`` links of the deck tables rely on.

The models are the schema: a new file is created from them, and there are no
migrations. An existing file only gets the tables of ``ADDED_TABLES`` it lacks
(``docs/README.md`` "Database": what a schema change has to do).
"""

import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote

from platformdirs import user_data_dir
from sqlalchemy import event
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.pool import NullPool
from sqlmodel import Session, create_engine

from fab_sideboard_companion.store.models import Deck

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import PurePath

    from sqlalchemy import Connection, Engine
    from sqlalchemy.engine.interfaces import DBAPIConnection
    from sqlalchemy.pool import ConnectionPoolEntry

DB_ENV_VAR = "FAB_SIDEBOARD_DB"
APP_DIR_NAME = "fab-sideboard-companion"
DB_FILE_NAME = "library.db"
ADDED_TABLES = frozenset({"combinedtagrow"})
"""Tables newer than the first libraries: opening an existing file adds them, empty.

Only whole tables: a new column of an existing table needs its own step.
"""
_ENGINES: dict[Path, Engine] = {}
_MAX_REASON_LENGTH = 200
_MAX_LISTED = 3
"""A refused file's error names at most this many missing tables and columns."""


class LibraryFileError(RuntimeError):
    """The file can't be created or opened, or isn't a library of this app."""

    def __init__(self, message: str, reason: str) -> None:
        """Keep the reason alone, without the file and the advice."""
        super().__init__(message)
        self.reason = reason


def default_db_path() -> Path:
    """Return the default database file in the OS user data folder."""
    return Path(user_data_dir(APP_DIR_NAME, appauthor=False)) / DB_FILE_NAME


def resolve_db_path(path: str | Path | None = None) -> Path:
    """Return the database file: the argument, else the env var, else the default."""
    if path is not None:
        return Path(path)
    from_env = os.environ.get(DB_ENV_VAR, "").strip()
    return Path(from_env) if from_env else default_db_path()


def _enable_foreign_keys(
    connection: DBAPIConnection, _record: ConnectionPoolEntry
) -> None:
    cursor = connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def _new_engine(db_path: Path) -> Engine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    event.listen(engine, "connect", _enable_foreign_keys)
    return engine


def get_engine(path: str | Path | None = None) -> Engine:
    """Return the engine for the database file, creating its folder if needed.

    One engine is kept per file (a new engine per call would leave connections
    open, which locks the file on Windows). Every connection has
    ``PRAGMA foreign_keys=ON``. See ``dispose_engines``.
    """
    db_path = resolve_db_path(path).resolve()
    if db_path not in _ENGINES:
        _ENGINES[db_path] = _new_engine(db_path)
    return _ENGINES[db_path]


def dispose_engines() -> None:
    """Close the connections of every cached engine and forget them.

    Needed before deleting or replacing a database file on Windows.
    """
    for engine in _ENGINES.values():
        engine.dispose()
    _ENGINES.clear()


def get_session(engine: Engine | None = None) -> Session:
    """Return a session; use it as a context manager. Opens the default DB if none.

    Objects expire on commit (``expire_on_commit=True``): return domain objects
    from a repository, or read the fields before the session closes.
    """
    return Session(engine if engine is not None else get_engine())


@contextmanager
def write_session(engine: Engine | None = None) -> Iterator[Session]:
    """Open a session that holds the database's write lock from its first read.

    For an edit that reads, changes and writes back: SQLite only locks at the
    first write, so of two such edits at once the later one would write back
    what it read before the other's change. A second one waits here (up to the
    driver's timeout). Commit as usual; without a commit nothing is written.

    Trap: never open one inside another, the inner one can only time out.
    """
    with get_session(engine) as session:
        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        yield session


def _reason(error: BaseException) -> str:
    """Return a one-line summary: the error type and its message's first line.

    A ``DBAPIError`` is summarized by its ``orig`` (no SQL text).
    """
    cause = error
    if isinstance(error, DBAPIError) and error.orig is not None:
        cause = error.orig
    lines = str(cause).strip().splitlines()
    first = lines[0].strip() if lines else ""
    if len(first) > _MAX_REASON_LENGTH:
        first = first[: _MAX_REASON_LENGTH - 3] + "..."
    name = type(cause).__name__
    return f"{name}: {first}" if first else name


def _read_schema(db_path: Path) -> dict[str, set[str]] | None:
    """Return each table's columns (lower case); ``None``: the file holds nothing."""
    # A plain connection that only reads. Closing it can still checkpoint a
    # leftover WAL file; ``mode=ro`` could not recover a hot journal.
    with closing(sqlite3.connect(db_path)) as connection:
        objects = connection.execute("SELECT 1 FROM sqlite_master").fetchone()
        return _columns(connection) if objects else None


def _columns(connection: sqlite3.Connection) -> dict[str, set[str]]:
    """Return each table's columns (lower case)."""
    # A view can't stand for a table.
    tables = connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    query = "SELECT name FROM pragma_table_info(?)"
    return {
        name.lower(): {row[0].lower() for row in connection.execute(query, (name,))}
        for (name,) in tables.fetchall()
    }


def _create_tables(db_path: Path) -> None:
    """Create the models' tables in one transaction (a failure leaves none)."""
    engine = _new_engine(db_path)
    try:
        with engine.connect() as connection:
            # The write lock first: a second process waits, then finds them there.
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            Deck.metadata.create_all(connection)
            connection.commit()
    finally:
        engine.dispose()


def _existing_file_uri(path: PurePath) -> str:
    """Return the URI that opens the file for writing but never creates it.

    Trap: not ``path.as_uri()``. For a network path that names the server as the
    URI's host, which SQLite refuses; here the host stays empty.
    """
    text = path.as_posix()
    root = "" if text.startswith("/") else "/"
    return f"file://{root}{quote(text, safe='/:')}?mode=rw"


def _add_tables(db_path: Path) -> list[str]:
    """Add the ``ADDED_TABLES`` the file lacks; return what it still lacks.

    All or nothing: when something else is missing too, nothing is written.
    """
    # Never creates the file: it can vanish after it was read.
    uri = _existing_file_uri(db_path.absolute())
    engine = create_engine(
        "sqlite://",
        creator=lambda: sqlite3.connect(uri, uri=True),
        poolclass=NullPool,
    )
    try:
        with engine.connect() as connection:
            # The write lock first, then a new look: a second process waits, then
            # finds the tables there.
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            missing = _missing(_connected_columns(connection))
            if missing and ADDED_TABLES.issuperset(missing):
                tables = [Deck.metadata.tables[name] for name in missing]
                Deck.metadata.create_all(connection, tables=tables)
                # ``create_all`` skips a table whose name a view has.
                missing = _missing(_connected_columns(connection))
                if not missing:
                    connection.commit()
            return missing
    finally:
        engine.dispose()


def _connected_columns(connection: Connection) -> dict[str, set[str]]:
    """Return ``_columns`` as this connection's transaction sees them."""
    driver = connection.connection.driver_connection
    if not isinstance(driver, sqlite3.Connection):
        msg = f"expected a sqlite3 connection, got {driver!r}"
        raise TypeError(msg)
    return _columns(driver)


def _missing(schema: dict[str, set[str]]) -> list[str]:
    """Return the models' tables and ``table.column`` names the schema lacks."""
    missing: list[str] = []
    for table in Deck.metadata.sorted_tables:
        found = schema.get(table.name.lower())
        if found is None:
            missing.append(table.name)
        else:
            missing.extend(
                f"{table.name}.{column.name}"
                for column in table.columns
                if column.name.lower() not in found
            )
    return missing


def open_library(path: str | Path | None = None) -> None:
    """Create the library if there is none, else check that the file is one.

    A missing file, or one that holds nothing at all (owner decision: an
    interrupted creation leaves one, and a second process can see one while the
    first creates it), gets the models' tables. A library that lacks only
    ``ADDED_TABLES`` gets those (owner decision: no backup copy). Any other file
    must have every table and column of the models; extra ones are ignored. It is
    only read.

    Raises:
        LibraryFileError: The file lacks another table or column, or it can't be
            created, read or given the added tables. It is left unchanged.
    """
    db_path = resolve_db_path(path)
    try:
        schema = _read_schema(db_path) if db_path.exists() else None
        if schema is None:
            _create_tables(db_path)
            return
    except (OSError, sqlite3.Error, SQLAlchemyError) as error:
        reason = _reason(error)
        msg = f"Opening the database {db_path} failed ({reason})."
        raise LibraryFileError(msg, reason) from error
    missing = _missing(schema)
    if missing and ADDED_TABLES.issuperset(missing):
        try:
            missing = _add_tables(db_path)
        except (OSError, sqlite3.Error, SQLAlchemyError) as error:
            reason = _reason(error)
            msg = (
                f"The database {db_path} has to be updated once for this version of "
                f"the app, and that failed ({reason}). It was left unchanged. Make "
                f"sure the file can be written and no other program is using it."
            )
            raise LibraryFileError(msg, reason) from error
    if missing:
        # Name what is wrong, not the tables the app would have added.
        missing = [name for name in missing if name not in ADDED_TABLES] or missing
        listed = ", ".join(missing[:_MAX_LISTED])
        if len(missing) > _MAX_LISTED:
            listed += f", and {len(missing) - _MAX_LISTED} more"
        reason = f"it lacks {listed}"
        msg = (
            f"The database {db_path} is not a library this version of the app can "
            f"use: {reason}. It was left unchanged. Move it away, or set "
            f"{DB_ENV_VAR} to another file."
        )
        raise LibraryFileError(msg, reason)


__all__ = [
    "ADDED_TABLES",
    "DB_ENV_VAR",
    "LibraryFileError",
    "default_db_path",
    "dispose_engines",
    "get_engine",
    "get_session",
    "open_library",
    "resolve_db_path",
    "write_session",
]
