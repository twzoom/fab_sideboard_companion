## New revision: change the models, point FAB_SIDEBOARD_DB at a scratch file and run
## `uv run alembic revision --autogenerate -m "<msg>" --rev-id 000N`; rename the file
## to 000N_<slug>.py (the ini template adds a date), check it by hand and ruff it
## (import order).
## Autogenerate emits check constraints inside a new create_table but does not detect added or
## changed ones on existing tables: an enum value change needs a hand-written batch
## migration that recreates the named check. Batch migrations need names.
## Freeze every constraint name with op.f("<full name>"), also sa.Enum(name=...)
## (it names the enum's CHECK): a plain name picks up the live naming convention.
## A new NOT NULL column on an existing table: server_default in one batch recreate,
## dropped (alter_column(..., server_default=None)) in a second (see 0002).
## Every batch recreate of `deck` must pass
## table_kwargs={"sqlite_autoincrement": True} (reflection drops AUTOINCREMENT) and
## keep the sequence (the drop deletes its sqlite_sequence row, so a deleted deck's
## id would come back): copy _saved_deck_seq/_restore_deck_seq from 0002, since a
## revision must not import the app.
## tests/store/test_migrations.py carries rows from 0001 through every revision,
## so a new revision must cope with them.
"""Migration ${up_revision}.

${message}

Revises:${" " if down_revision else ""}${down_revision | comma,n}
Create Date: ${create_date}
"""

from typing import TYPE_CHECKING

from alembic import op
import sqlalchemy as sa
${imports if imports else ""}

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = ${repr(up_revision)}
down_revision: str | None = ${repr(down_revision)}
branch_labels: str | Sequence[str] | None = ${repr(branch_labels)}
depends_on: str | Sequence[str] | None = ${repr(depends_on)}


def upgrade() -> None:
    """Upgrade the schema."""
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    """Downgrade the schema."""
    ${downgrades if downgrades else "pass"}
