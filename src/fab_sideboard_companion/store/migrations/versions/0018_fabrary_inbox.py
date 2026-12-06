"""Fabrary matchups waiting for import, and the names the user skipped.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-06

Adds ``fabrarymatchuprow`` (per deck, cascading from ``deck``; unique name and
held flag) and ``skippedfabraryrow`` (cascading from ``deck``; unique name).
The downgrade drops both.
"""

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _deck_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["deck_id"],
        ["deck.id"],
        name=op.f(f"fk_{table}_deck_id_deck"),
        ondelete="CASCADE",
    )


def upgrade() -> None:
    """Upgrade the schema."""
    op.create_table(
        "fabrarymatchuprow",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("deck_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("matchup_json", sa.Text(), nullable=False),
        sa.Column("held", sa.Boolean(), nullable=False),
        sa.Column("problem", sa.String(), nullable=True),
        _deck_fk("fabrarymatchuprow"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fabrarymatchuprow")),
        sa.UniqueConstraint(
            "deck_id", "name", "held", name=op.f("uq_fabrarymatchuprow_key")
        ),
    )
    op.create_table(
        "skippedfabraryrow",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("deck_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        _deck_fk("skippedfabraryrow"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_skippedfabraryrow")),
        sa.UniqueConstraint("deck_id", "name", name=op.f("uq_skippedfabraryrow_key")),
    )


def downgrade() -> None:
    """Downgrade the schema."""
    op.drop_table("skippedfabraryrow")
    op.drop_table("fabrarymatchuprow")
