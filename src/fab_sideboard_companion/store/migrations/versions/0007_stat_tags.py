"""Match deck statistic tags.

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-26

Adds the table ``stattagrow`` (one row per tag of a deck's statistic list,
``position`` from 0; cascades from ``deck``). The downgrade drops it.
"""

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade the schema."""
    op.create_table(
        "stattagrow",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("deck_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("tag", sa.String(), nullable=False),
        sa.CheckConstraint("position >= 0", name=op.f("ck_stattagrow_position")),
        sa.ForeignKeyConstraint(
            ["deck_id"],
            ["deck.id"],
            name=op.f("fk_stattagrow_deck_id_deck"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stattagrow")),
        sa.UniqueConstraint("deck_id", "position", name=op.f("uq_stattagrow_position")),
        sa.UniqueConstraint("deck_id", "tag", name=op.f("uq_stattagrow_tag")),
    )


def downgrade() -> None:
    """Downgrade the schema."""
    op.drop_table("stattagrow")
