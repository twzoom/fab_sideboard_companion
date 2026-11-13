"""SQLite engine, session helper and the automatic upgrade to the newest schema.

The database is one file. Its location is, in order: the explicit ``path``
argument, the ``FAB_SIDEBOARD_DB`` environment variable, then ``library.db`` in
the OS user data folder (``platformdirs``). Foreign keys are switched on for
every connection (SQLite has them off by default), which the ``ON DELETE
CASCADE`` links of the deck tables rely on.
"""

import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from platformdirs import user_data_dir
from sqlalchemy import event
from sqlmodel import Session, create_engine

if TYPE_CHECKING:
    from sqlalchemy import Engine
    from sqlalchemy.engine.interfaces import DBAPIConnection
    from sqlalchemy.pool import ConnectionPoolEntry

DB_ENV_VAR = "FAB_SIDEBOARD_DB"
APP_DIR_NAME = "fab-sideboard-companion"
DB_FILE_NAME = "library.db"
_MIGRATIONS_DIR = Path(__file__).parent / "migrations"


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


def get_engine(path: str | Path | None = None) -> Engine:
    """Return an engine on the database file, creating its folder if needed.

    Every connection has ``PRAGMA foreign_keys=ON``.
    """
    db_path = resolve_db_path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    event.listen(engine, "connect", _enable_foreign_keys)
    return engine


def get_session(engine: Engine | None = None) -> Session:
    """Return a session; use it as a context manager. Opens the default DB if none."""
    return Session(engine if engine is not None else get_engine())


def alembic_config(path: str | Path | None = None) -> Config:
    """Return the Alembic config for the database file (resolved like get_engine)."""
    config = Config()
    config.set_main_option("script_location", str(_MIGRATIONS_DIR))
    config.attributes["db_path"] = resolve_db_path(path)
    return config


def head_revision() -> str | None:
    """Return the newest migration revision, or None while there are none."""
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def current_revision(path: str | Path | None = None) -> str | None:
    """Return the revision the database file is at (None: not versioned yet)."""
    engine = get_engine(path)
    try:
        with engine.connect() as connection:
            return MigrationContext.configure(connection).get_current_revision()
    finally:
        engine.dispose()


def _backup(db_path: Path) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    target = db_path.with_name(f"{db_path.name}.{stamp}.bak")
    # The sqlite3 backup API gives a consistent copy even if a journal exists.
    source = sqlite3.connect(db_path)
    copy = sqlite3.connect(target)
    try:
        source.backup(copy)
    finally:
        copy.close()
        source.close()
    return target


def upgrade_database(path: str | Path | None = None) -> Path | None:
    """Bring the database to the newest schema; return the backup path, if any.

    A missing file is created at head (no backup). An existing file that is not
    at head is first copied to ``<name>.<UTC timestamp>.bak`` next to it, then
    upgraded. A database already at head is left untouched.
    """
    db_path = resolve_db_path(path)
    backup: Path | None = None
    if db_path.exists() and current_revision(db_path) != head_revision():
        backup = _backup(db_path)
    command.upgrade(alembic_config(db_path), "head")
    return backup


__all__ = [
    "DB_ENV_VAR",
    "alembic_config",
    "current_revision",
    "default_db_path",
    "get_engine",
    "get_session",
    "head_revision",
    "resolve_db_path",
    "upgrade_database",
]
