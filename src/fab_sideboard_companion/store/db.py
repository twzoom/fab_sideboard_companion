"""SQLite engine, session helper and the automatic upgrade to the newest schema.

The database is one file. Its location is, in order: the explicit ``path``
argument, the ``FAB_SIDEBOARD_DB`` environment variable, then ``library.db`` in
the OS user data folder (``platformdirs``). Foreign keys are switched on for
every connection (SQLite has them off by default), which the ``ON DELETE
CASCADE`` links of the deck tables rely on.
"""

import os
import re
import sqlite3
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
from sqlmodel import Session, create_engine

if TYPE_CHECKING:
    from sqlalchemy import Connection, Engine
    from sqlalchemy.engine.interfaces import DBAPIConnection
    from sqlalchemy.pool import ConnectionPoolEntry

DB_ENV_VAR = "FAB_SIDEBOARD_DB"
APP_DIR_NAME = "fab-sideboard-companion"
DB_FILE_NAME = "library.db"
_MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_ENGINES: dict[Path, Engine] = {}
KEEP_BACKUPS = 5


class DatabaseUpgradeError(RuntimeError):
    """The schema upgrade failed; the database was restored from its backup."""

    def __init__(self, message: str, backup: Path | None = None) -> None:
        """Keep the backup file the old data was restored from (if any)."""
        super().__init__(message)
        self.backup = backup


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
    """Close the connections of every cached engine and forget them."""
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


def _prune_backups(db_path: Path, keep: int = KEEP_BACKUPS) -> None:
    """Delete all but the ``keep`` newest backups of this database file."""
    pattern = re.compile(
        rf"{re.escape(db_path.name)}\.(\d{{8}}T\d{{12}}Z)(?:-(\d+))?\.bak"
    )
    found: list[tuple[str, int, Path]] = []
    for candidate in db_path.parent.iterdir():
        match = pattern.fullmatch(candidate.name)
        if match and candidate.is_file():
            found.append((match.group(1), int(match.group(2) or 0), candidate))
    found.sort()
    for _stamp, _number, old in found[: max(len(found) - keep, 0)]:
        old.unlink(missing_ok=True)


def upgrade_database(path: str | Path | None = None) -> Path | None:
    """Bring the database to the newest schema; return the backup path, if any.

    A missing file is created at head (no backup). An existing file that is not
    at head is first copied to ``<name>.<UTC timestamp>.bak`` next to it, then
    upgraded in one transaction. A database already at head is left untouched.
    A database from a newer app version raises ``DatabaseTooNewError`` without a
    backup. If the upgrade fails, the backup is restored over the file and
    ``DatabaseUpgradeError`` (naming the backup) is raised, so the app stays on
    the old data. A failed creation of a new file removes the file. After a
    successful upgrade only the newest ``KEEP_BACKUPS`` (5) backups of this file
    are kept; nothing is deleted after a failure.
    """
    db_path = resolve_db_path(path)
    existed = db_path.exists()
    backup: Path | None = None
    if existed:
        current = current_revision(db_path)
        _check_known_revision(current, db_path)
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
                    f"Upgrading the database {db_path} failed ({error}) and "
                    f"restoring it failed too ({restore_error}). The old data is "
                    f"in the backup {backup}."
                )
                raise DatabaseUpgradeError(msg, backup) from error
            msg = (
                f"Upgrading the database {db_path} failed ({error}). The old data "
                f"was restored from the backup {backup}."
            )
        else:
            if not existed:
                db_path.unlink(missing_ok=True)
            msg = f"Creating the database {db_path} failed ({error})."
        raise DatabaseUpgradeError(msg, backup) from error
    if backup is not None:
        _prune_backups(db_path)
    return backup


__all__ = [
    "DB_ENV_VAR",
    "KEEP_BACKUPS",
    "DatabaseTooNewError",
    "DatabaseUpgradeError",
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
]
