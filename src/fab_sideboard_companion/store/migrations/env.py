"""Alembic environment: online migrations on the app database.

The database file comes from ``config.attributes["db_path"]`` (set by
``upgrade_database``) or, for the ``alembic`` command line, from the same
default and env-var logic as the app (``FAB_SIDEBOARD_DB``). Offline mode,
``sqlalchemy.url`` and ``-x`` arguments are not supported and raise an error.

Transactions: pysqlite does not wrap DDL in a transaction by itself, and Alembic
commits after each SQLite migration by default. The migration engine
(``get_migration_engine``) uses driver-level autocommit plus an explicit ``BEGIN``,
and ``transactional_ddl=True`` is set without ``begin_transaction()``, so all
pending migrations run in one autobegun transaction that is committed here after
the foreign key check. A failure in any of them rolls back the whole run.

Foreign keys: the app engine turns them ON for every connection, but a migration
runs with them OFF (the PRAGMA cannot change inside a transaction, so it is set
on connect). SQLite batch operations copy a table by dropping and renaming it,
which would fire ``ON DELETE CASCADE`` on child rows if keys were enforced.
Before the commit ``foreign_key_check`` must be clean, otherwise the whole
upgrade is rolled back and fails. The connection is then closed, so the
app engine's ON setting is never affected.
"""

from typing import TYPE_CHECKING, Literal

from alembic import context
from sqlmodel.sql.sqltypes import AutoString

from fab_sideboard_companion.store.db import DB_ENV_VAR, get_migration_engine
from fab_sideboard_companion.store.models import Deck, UtcDateTime

if TYPE_CHECKING:
    from pathlib import Path

    from alembic.autogenerate.api import AutogenContext

config = context.config
# Deck.metadata is SQLModel.metadata; importing models registers all the tables.
target_metadata = Deck.metadata


def render_item(
    type_: str, obj: object, autogen_context: AutogenContext
) -> str | Literal[False]:
    """Render app types as plain SQLAlchemy ones, so migrations stay self-contained.

    Autogenerate would otherwise emit ``sqlmodel...AutoString`` and the app's
    ``UtcDateTime``, which a migration file should not import. In the database
    they are the same column types as ``String`` and ``DateTime``.
    """
    del autogen_context
    if type_ == "type" and isinstance(obj, AutoString):
        return f"sa.String({obj.length})" if obj.length else "sa.String()"
    if type_ == "type" and isinstance(obj, UtcDateTime):
        return "sa.DateTime()"
    return False


def run_migrations_online() -> None:
    """Run all migrations in one transaction on the database file."""
    if config.get_main_option("sqlalchemy.url") or context.get_x_argument():
        msg = (
            "sqlalchemy.url and -x arguments are not supported: set the database "
            f"file with the {DB_ENV_VAR} environment variable."
        )
        raise RuntimeError(msg)
    db_path: Path | None = config.attributes.get("db_path")
    engine = get_migration_engine(db_path)
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                render_as_batch=True,
                render_item=render_item,
                transactional_ddl=True,
            )
            context.run_migrations()
            violations = connection.exec_driver_sql("PRAGMA foreign_key_check").all()
            if violations:
                connection.rollback()
                msg = f"Migration left foreign key violations: {violations}"
                raise RuntimeError(msg)
            connection.commit()
    finally:
        engine.dispose()


if context.is_offline_mode():
    _msg = "Offline migrations are not supported."
    raise RuntimeError(_msg)
run_migrations_online()
