"""Matchup notices: new-hero suggestions and archive/restore hints.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-02

Adds ``matchupnoticerow`` (per deck, cascading from ``deck``): the hint kind
(``suggested``, ``archived``, ``restored``) and the hero name, unique per deck.
The downgrade drops it.
"""

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade the schema."""
    op.create_table(
        "matchupnoticerow",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("deck_id", sa.Integer(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "suggested",
                "archived",
                "restored",
                name=op.f("ck_matchupnoticerow_kind"),
                native_enum=False,
                create_constraint=True,
                length=16,
            ),
            nullable=False,
        ),
        sa.Column("hero_name", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["deck_id"],
            ["deck.id"],
            name=op.f("fk_matchupnoticerow_deck_id_deck"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_matchupnoticerow")),
        sa.UniqueConstraint(
            "deck_id", "kind", "hero_name", name=op.f("uq_matchupnoticerow_key")
        ),
    )


def downgrade() -> None:
    """Downgrade the schema."""
    op.drop_table("matchupnoticerow")
