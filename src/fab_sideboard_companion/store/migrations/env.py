"""Alembic environment: online migrations on the app database.

The database file comes from ``config.attributes["db_path"]`` (set by
``upgrade_database``) or, for the ``alembic`` command line, from the same
default and env-var logic as the app (``FAB_SIDEBOARD_DB``). Offline mode is
not supported.

Foreign keys: the app engine turns them ON for every connection, but a
migration runs with them OFF. SQLite batch operations copy a table by dropping
and renaming it, which would fire ``ON DELETE CASCADE`` on child rows if keys
were enforced. The PRAGMA is a no-op inside a transaction, so it is set and
committed before the migration begins. Afterwards ``foreign_key_check`` must be
clean (a violation fails the upgrade) and the PRAGMA is set back to ON.
"""

from typing import TYPE_CHECKING, Literal

from alembic import context
from sqlmodel.sql.sqltypes import AutoString

from fab_sideboard_companion.store.db import get_engine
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
        return "sa.String()"
    if type_ == "type" and isinstance(obj, UtcDateTime):
        return "sa.DateTime()"
    return False


def run_migrations_online() -> None:
    """Run the migrations on the database file."""
    db_path: Path | None = config.attributes.get("db_path")
    engine = get_engine(db_path)
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
            connection.commit()
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                render_as_batch=True,
                render_item=render_item,
            )
            with context.begin_transaction():
                context.run_migrations()
            connection.commit()
            violations = connection.exec_driver_sql("PRAGMA foreign_key_check").all()
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            if violations:
                msg = f"Migration left foreign key violations: {violations}"
                raise RuntimeError(msg)
    finally:
        engine.dispose()


if context.is_offline_mode():
    _msg = "Offline migrations are not supported."
    raise RuntimeError(_msg)
run_migrations_online()
