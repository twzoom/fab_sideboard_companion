"""New sideboard cards a sync added, and their per-matchup dismissals.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-03

Adds ``newcardrow`` (per deck, cascading from ``deck``; unique card) and
``newcarddismissalrow`` (cascading from ``newcardrow``; unique card and hero).
The downgrade drops both.
"""

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade the schema."""
    op.create_table(
        "newcardrow",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("deck_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("pitch", sa.Integer(), nullable=False),
        sa.CheckConstraint("pitch BETWEEN 0 AND 4", name=op.f("ck_newcardrow_pitch")),
        sa.ForeignKeyConstraint(
            ["deck_id"],
            ["deck.id"],
            name=op.f("fk_newcardrow_deck_id_deck"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_newcardrow")),
        sa.UniqueConstraint("deck_id", "name", "pitch", name=op.f("uq_newcardrow_key")),
    )
    op.create_table(
        "newcarddismissalrow",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("new_card_id", sa.Integer(), nullable=False),
        sa.Column("hero_name", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["new_card_id"],
            ["newcardrow.id"],
            name=op.f("fk_newcarddismissalrow_new_card_id_newcardrow"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_newcarddismissalrow")),
        sa.UniqueConstraint(
            "new_card_id", "hero_name", name=op.f("uq_newcarddismissalrow_key")
        ),
    )


def downgrade() -> None:
    """Downgrade the schema."""
    op.drop_table("newcarddismissalrow")
    op.drop_table("newcardrow")
