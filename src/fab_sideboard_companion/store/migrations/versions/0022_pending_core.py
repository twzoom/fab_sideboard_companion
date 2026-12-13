"""A pending review keeps the user's answer on each suggested core lock.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-12

Adds ``pendingcorerow`` (one answer per card of a pending review: core or not),
cascading from ``deck``. The downgrade drops it.
"""

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade the schema."""
    op.create_table(
        "pendingcorerow",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("deck_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("pitch", sa.Integer(), nullable=False),
        sa.Column("core", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "pitch BETWEEN 0 AND 4", name=op.f("ck_pendingcorerow_pitch")
        ),
        sa.ForeignKeyConstraint(
            ["deck_id"],
            ["deck.id"],
            name=op.f("fk_pendingcorerow_deck_id_deck"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pendingcorerow")),
        sa.UniqueConstraint(
            "deck_id", "name", "pitch", name=op.f("uq_pendingcorerow_key")
        ),
    )


def downgrade() -> None:
    """Downgrade the schema."""
    op.drop_table("pendingcorerow")
