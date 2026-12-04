"""Drop the change log and the unread import time of deck versions.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-04

Drops the table ``changelogrow`` and the column ``deckversion.imported_at``;
nothing read either. The downgrade recreates the table empty (as in ``0011``) and
the column NOT NULL with a fixed time (added with a server default in one batch
recreate, dropped in a second).
"""

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UNKNOWN_TIME = "1970-01-01 00:00:00.000000"


def upgrade() -> None:
    """Drop the log table and the column."""
    op.drop_index(op.f("ix_changelogrow_deck_id"), table_name="changelogrow")
    op.drop_table("changelogrow")
    with op.batch_alter_table("deckversion") as batch:
        batch.drop_column("imported_at")


def downgrade() -> None:
    """Recreate both, without their old contents."""
    with op.batch_alter_table("deckversion", recreate="always") as batch:
        batch.add_column(
            sa.Column(
                "imported_at",
                sa.DateTime(),
                nullable=False,
                server_default=_UNKNOWN_TIME,
            )
        )
    with op.batch_alter_table("deckversion", recreate="always") as batch:
        batch.alter_column("imported_at", server_default=None)
    op.create_table(
        "changelogrow",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("deck_id", sa.Integer(), nullable=False),
        sa.Column("at", sa.DateTime(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "sync",
                "card_data",
                name=op.f("ck_changelogrow_kind"),
                native_enum=False,
                create_constraint=True,
                length=16,
            ),
            nullable=False,
        ),
        sa.Column("summary_json", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["deck_id"],
            ["deck.id"],
            name=op.f("fk_changelogrow_deck_id_deck"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_changelogrow")),
    )
    op.create_index(
        op.f("ix_changelogrow_deck_id"), "changelogrow", ["deck_id"], unique=False
    )
