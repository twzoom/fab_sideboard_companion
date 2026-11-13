"""Initial schema: decks, their imported versions and the version cards.

Revision ID: 0001
Revises:
Create Date: 2026-11-13
"""

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade the schema."""
    op.create_table(
        "deck",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("fabrary_link", sa.String(), nullable=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column(
            "format",
            sa.Enum(
                "CC",
                "SAGE",
                name=op.f("ck_deck_format"),
                native_enum=False,
                create_constraint=True,
                length=16,
            ),
            nullable=False,
        ),
        sa.Column("hero_name", sa.String(), nullable=False),
        sa.Column("hero_pitch", sa.Integer(), nullable=False),
        sa.Column(
            "turn_order_default",
            sa.Enum(
                "first",
                "second",
                name=op.f("ck_deck_turn_order_default"),
                native_enum=False,
                create_constraint=True,
                length=16,
            ),
            nullable=False,
        ),
        sa.Column("default_loadout_choice", sa.JSON(), nullable=True),
        sa.Column("card_db_version", sa.String(), nullable=False),
        sa.CheckConstraint(
            "hero_pitch BETWEEN 0 AND 4", name=op.f("ck_deck_hero_pitch")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_deck")),
        sa.UniqueConstraint("fabrary_link", name=op.f("uq_deck_fabrary_link")),
    )
    op.create_table(
        "deckversion",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("deck_id", sa.Integer(), nullable=False),
        sa.Column("imported_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["deck_id"],
            ["deck.id"],
            name=op.f("fk_deckversion_deck_id_deck"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_deckversion")),
    )
    with op.batch_alter_table("deckversion", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_deckversion_deck_id"), ["deck_id"], unique=False
        )

    op.create_table(
        "deckversioncard",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("version_id", sa.Integer(), nullable=False),
        sa.Column(
            "zone",
            sa.Enum(
                "main",
                "default_loadout",
                "side_cards",
                "side_equipment",
                "demi_heroes",
                name=op.f("ck_deckversioncard_zone"),
                native_enum=False,
                create_constraint=True,
                length=16,
            ),
            nullable=False,
        ),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("pitch", sa.Integer(), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.CheckConstraint("count > 0", name=op.f("ck_deckversioncard_count")),
        sa.CheckConstraint(
            "pitch BETWEEN 0 AND 4", name=op.f("ck_deckversioncard_pitch")
        ),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["deckversion.id"],
            name=op.f("fk_deckversioncard_version_id_deckversion"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_deckversioncard")),
        sa.UniqueConstraint(
            "version_id", "zone", "name", "pitch", name=op.f("uq_deckversioncard_key")
        ),
    )


def downgrade() -> None:
    """Downgrade the schema."""
    op.drop_table("deckversioncard")
    with op.batch_alter_table("deckversion", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_deckversion_deck_id"))

    op.drop_table("deckversion")
    op.drop_table("deck")
