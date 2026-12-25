"""SQLite engine, session helper and the automatic upgrade to the newest schema.

The database is one file. Its location is, in order: the explicit ``path``
argument, the ``FAB_SIDEBOARD_DB`` environment variable, then ``library.db`` in
the OS user data folder (``platformdirs``). Foreign keys are switched on for
every connection (SQLite has them off by default), which the ``ON DELETE
CASCADE`` links of the deck tables rely on.
"""

import logging
import os
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.script.revision import RevisionError
from alembic.util.exc import CommandError
from platformdirs import user_data_dir
from sqlalchemy import event
from sqlalchemy.exc import DBAPIError
from sqlmodel import Session, create_engine

from fab_sideboard_companion.store.models import Deck

if TYPE_CHECKING:
    from collections.abc import Iterator

    from sqlalchemy import Connection, Engine
    from sqlalchemy.engine.interfaces import DBAPIConnection
    from sqlalchemy.pool import ConnectionPoolEntry

DB_ENV_VAR = "FAB_SIDEBOARD_DB"
APP_DIR_NAME = "fab-sideboard-companion"
DB_FILE_NAME = "library.db"
_MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_ENGINES: dict[Path, Engine] = {}
KEEP_BACKUPS = 5
BACKUP_SUFFIX = r"\.(\d{8}T\d{12}Z)(?:-(\d+))?\.bak"
"""Regex of a backup's name after the database name (``<stamp>[-N].bak``)."""
_MAX_REASON_LENGTH = 200
_MAX_LISTED_TABLES = 3
"""An unversioned file's error names at most this many of the app's tables."""
_LOG = logging.getLogger(__name__)


class DatabaseUpgradeError(RuntimeError):
    """The upgrade failed (old data restored from the backup) or was refused."""

    def __init__(self, message: str, backup: Path | None = None) -> None:
        """Keep the backup file the old data was restored from (if any)."""
        super().__init__(message)
        self.backup = backup


class UnversionedDatabaseError(DatabaseUpgradeError):
    """The file holds the app's tables but no schema version; it was not touched.

    It was not created by this app's migrations (no ``alembic_version`` row), so
    upgrading it would fail or guess. No backup is made (``backup`` is None) and
    the file is never stamped automatically.
    """


class DatabaseTooNewError(RuntimeError):
    """The database was written by a newer version of this app."""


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


def _migration_connect(
    connection: sqlite3.Connection, _record: ConnectionPoolEntry
) -> None:
    # Driver-level autocommit, so SQLAlchemy's "begin" event can issue a real
    # BEGIN: pysqlite would otherwise commit before every DDL statement.
    # Foreign keys stay OFF (the PRAGMA cannot change inside a transaction).
    connection.isolation_level = None
    connection.execute("PRAGMA foreign_keys=OFF")


def _migration_begin(connection: Connection) -> None:
    connection.exec_driver_sql("BEGIN")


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


def get_migration_engine(path: str | Path | None = None) -> Engine:
    """Return a throwaway engine whose connections run one real transaction.

    For migrations only (the caller disposes it): foreign keys are OFF so batch
    table copies cannot cascade-delete rows, and every transaction starts with
    an explicit ``BEGIN``, so a failed migration rolls back completely, DDL
    included.
    """
    db_path = resolve_db_path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    event.listen(engine, "connect", _migration_connect)
    event.listen(engine, "begin", _migration_begin)
    return engine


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


def alembic_config(path: str | Path | None = None) -> Config:
    """Return the Alembic config for the database file (resolved like get_engine)."""
    config = Config()
    config.set_main_option("script_location", str(_MIGRATIONS_DIR))
    config.attributes["db_path"] = resolve_db_path(path)
    return config


def _script() -> ScriptDirectory:
    return ScriptDirectory.from_config(alembic_config())


def head_revision() -> str | None:
    """Return the newest migration revision, or None while there are none."""
    return _script().get_current_head()


def current_revision(path: str | Path | None = None) -> str | None:
    """Return the revision the database file is at (None: not versioned yet)."""
    engine = _new_engine(resolve_db_path(path))
    try:
        with engine.connect() as connection:
            return MigrationContext.configure(connection).get_current_revision()
    finally:
        engine.dispose()


def _copy_database(source_path: Path, target_path: Path) -> None:
    # The sqlite3 backup API gives a consistent copy even if a journal exists,
    # and replaces the content of an existing target without replaying its journal.
    source = sqlite3.connect(source_path)
    target = sqlite3.connect(target_path)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()


def _backup(db_path: Path) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    target = db_path.with_name(f"{db_path.name}.{stamp}.bak")
    number = 1
    while target.exists():
        target = db_path.with_name(f"{db_path.name}.{stamp}-{number}.bak")
        number += 1
    _copy_database(db_path, target)
    return target


def _check_known_revision(current: str | None, db_path: Path) -> None:
    if current is None:
        return
    try:
        known = _script().get_revision(current)
    except RevisionError, CommandError:
        known = None
    if known is None:
        msg = (
            f"The database {db_path} is at schema revision {current}, which this "
            "version of the app does not know: it was written by a newer version. "
            "Update the app; the file was left untouched."
        )
        raise DatabaseTooNewError(msg)


def _table_names(db_path: Path) -> set[str]:
    """Return the names of the file's tables and views."""
    with closing(sqlite3.connect(db_path)) as connection:
        rows = connection.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
        ).fetchall()
    return {row[0] for row in rows}


def _check_versioned(current: str | None, db_path: Path) -> None:
    """Refuse a file that holds app tables but no schema version (nothing changed).

    Only the app's own table names (``SQLModel.metadata``, filled by importing
    ``store.models``) count, as a table or a view and in any case (SQLite names
    are case-insensitive): a file with no tables, or only unrelated ones, is
    upgraded normally.
    """
    if current is not None:
        return
    app_tables = {name.lower() for name in Deck.metadata.tables}
    found = sorted(n for n in _table_names(db_path) if n.lower() in app_tables)
    if found:
        listed = ", ".join(found[:_MAX_LISTED_TABLES])
        if len(found) > _MAX_LISTED_TABLES:
            listed += f", and {len(found) - _MAX_LISTED_TABLES} more"
        msg = (
            f"The database {db_path} holds this app's tables ({listed}) "
            "but no schema version: it was not created by this app's migrations. "
            "It was left untouched (no backup was made). Move it away, or set "
            f"{DB_ENV_VAR} to another file."
        )
        raise UnversionedDatabaseError(msg)


def _reason(error: BaseException) -> str:
    """Return a one-line summary: the error type and its message's first line.

    A ``DBAPIError`` is summarized by its ``orig``.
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


def _prune_backups(db_path: Path, newest: Path, keep: int = KEEP_BACKUPS) -> None:
    """Delete all but the ``keep`` newest backups of this file; best effort.

    ``newest`` (the backup just made) is always kept, plus the ``keep - 1``
    newest others, ordered by stamp then numeric ``-N`` suffix (a clock that
    once ran ahead cannot make it delete the new backup). A file that cannot be
    deleted (open elsewhere) is logged and skipped: the upgrade already
    succeeded, so pruning never raises.
    """
    pattern = re.compile(re.escape(db_path.name) + BACKUP_SUFFIX)
    found: list[tuple[str, int, Path]] = []
    try:
        for candidate in db_path.parent.iterdir():
            match = pattern.fullmatch(candidate.name)
            if match and candidate.name != newest.name and candidate.is_file():
                found.append((match.group(1), int(match.group(2) or 0), candidate))
    except OSError as error:
        _LOG.warning("Could not list old backups of %s: %s", db_path, error)
        return
    found.sort()
    for _stamp, _number, old in found[: max(len(found) - (keep - 1), 0)]:
        try:
            old.unlink(missing_ok=True)
        except OSError as error:
            _LOG.warning("Could not delete the old backup %s: %s", old, error)


def upgrade_database(path: str | Path | None = None) -> Path | None:
    """Bring the database to the newest schema; return the backup path, if any.

    A missing file is created at head (no backup). An existing file that is not
    at head is first copied to ``<name>.<UTC timestamp>.bak`` next to it, then
    upgraded in one transaction. A database already at head is left untouched.
    A database from a newer app version raises ``DatabaseTooNewError`` without a
    backup. A file holding the app's tables but no schema version (not made by
    these migrations) raises ``UnversionedDatabaseError`` (a
    ``DatabaseUpgradeError``) without a backup or any change. If the upgrade
    fails, the backup is restored over the file and ``DatabaseUpgradeError``
    (naming the backup; the message gives the error type and first line, the
    full error is its ``__cause__``) is raised, so the app stays on the old
    data. A failed creation of a new file removes the file. After a successful
    upgrade only the newest ``KEEP_BACKUPS`` (5) backups of this file are kept,
    the new one always among them; pruning is best effort (a backup that cannot
    be deleted is logged and kept). Nothing is deleted after a failure.
    """
    db_path = resolve_db_path(path)
    existed = db_path.exists()
    backup: Path | None = None
    if existed:
        current = current_revision(db_path)
        _check_known_revision(current, db_path)
        _check_versioned(current, db_path)
        if current != head_revision():
            backup = _backup(db_path)
    try:
        command.upgrade(alembic_config(db_path), "head")
    except Exception as error:
        dispose_engines()
        if backup is not None:
            try:
                _copy_database(backup, db_path)
            except (OSError, sqlite3.Error) as restore_error:
                msg = (
                    f"Upgrading the database {db_path} failed ({_reason(error)}) "
                    f"and restoring it failed too ({_reason(restore_error)}). The "
                    f"old data is in the backup {backup}."
                )
                raise DatabaseUpgradeError(msg, backup) from error
            msg = (
                f"Upgrading the database {db_path} failed ({_reason(error)}). The "
                f"old data was restored from the backup {backup}."
            )
        else:
            action = "Opening" if existed else "Creating"
            if not existed:
                db_path.unlink(missing_ok=True)
            msg = f"{action} the database {db_path} failed ({_reason(error)})."
        raise DatabaseUpgradeError(msg, backup) from error
    if backup is not None:
        _prune_backups(db_path, backup)
    return backup


__all__ = [
    "DB_ENV_VAR",
    "KEEP_BACKUPS",
    "DatabaseTooNewError",
    "DatabaseUpgradeError",
    "UnversionedDatabaseError",
    "alembic_config",
    "current_revision",
    "default_db_path",
    "dispose_engines",
    "get_engine",
    "get_migration_engine",
    "get_session",
    "head_revision",
    "resolve_db_path",
    "upgrade_database",
    "write_session",
]
