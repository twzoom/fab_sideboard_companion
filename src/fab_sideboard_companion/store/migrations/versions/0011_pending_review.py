"""Pending sync review, change log and the matchup archive flag.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-01

Adds the tables ``pendingreviewrow`` (one staged sync per deck, as JSON),
``pendingchoicerow`` (the Follow/Preserve choice per cause and matchup),
``pendingfixrow`` (the fix chosen per broken rule and card) and
``changelogrow`` (a deck's change log), all cascading from ``deck``, and
``matchuprow.archived`` (NOT NULL, false for every existing matchup; added with
a server default in one batch recreate, dropped in a second). The downgrade
drops them all.
"""

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _enum(name: str, table: str, *values: str) -> sa.Enum:
    return sa.Enum(
        *values,
        name=op.f(f"ck_{table}_{name}"),
        native_enum=False,
        create_constraint=True,
        length=16,
    )


def _deck_id(table: str) -> tuple[sa.Column[int], sa.ForeignKeyConstraint]:
    return (
        sa.Column("deck_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["deck_id"],
            ["deck.id"],
            name=op.f(f"fk_{table}_deck_id_deck"),
            ondelete="CASCADE",
        ),
    )


def upgrade() -> None:
    """Upgrade the schema."""
    deck_id, deck_fk = _deck_id("changelogrow")
    op.create_table(
        "changelogrow",
        sa.Column("id", sa.Integer(), nullable=False),
        deck_id,
        sa.Column("at", sa.DateTime(), nullable=False),
        sa.Column(
            "kind",
            _enum("kind", "changelogrow", "sync", "card_data"),
            nullable=False,
        ),
        sa.Column("summary_json", sa.Text(), nullable=False),
        deck_fk,
        sa.PrimaryKeyConstraint("id", name=op.f("pk_changelogrow")),
    )
    op.create_index(
        op.f("ix_changelogrow_deck_id"), "changelogrow", ["deck_id"], unique=False
    )

    deck_id, deck_fk = _deck_id("pendingchoicerow")
    op.create_table(
        "pendingchoicerow",
        sa.Column("id", sa.Integer(), nullable=False),
        deck_id,
        sa.Column("hero_name", sa.String(), nullable=False),
        sa.Column("cause_ref", sa.String(), nullable=False),
        sa.Column(
            "choice",
            _enum("choice", "pendingchoicerow", "follow", "preserve"),
            nullable=False,
        ),
        deck_fk,
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pendingchoicerow")),
        sa.UniqueConstraint(
            "deck_id",
            "hero_name",
            "cause_ref",
            name=op.f("uq_pendingchoicerow_key"),
        ),
    )

    deck_id, deck_fk = _deck_id("pendingfixrow")
    op.create_table(
        "pendingfixrow",
        sa.Column("id", sa.Integer(), nullable=False),
        deck_id,
        sa.Column("rule_id", sa.String(), nullable=False),
        sa.Column("card_name", sa.String(), nullable=False),
        sa.Column("card_pitch", sa.Integer(), nullable=False),
        sa.Column(
            "fix",
            _enum("fix", "pendingfixrow", "replace", "clamp", "fill", "drop"),
            nullable=False,
        ),
        sa.Column("replacement_name", sa.String(), nullable=True),
        sa.Column("replacement_pitch", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "card_pitch BETWEEN 0 AND 4", name=op.f("ck_pendingfixrow_card_pitch")
        ),
        sa.CheckConstraint(
            "replacement_pitch IS NULL OR replacement_pitch BETWEEN 0 AND 4",
            name=op.f("ck_pendingfixrow_replacement_pitch"),
        ),
        deck_fk,
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pendingfixrow")),
        sa.UniqueConstraint(
            "deck_id",
            "rule_id",
            "card_name",
            "card_pitch",
            name=op.f("uq_pendingfixrow_key"),
        ),
    )

    deck_id, deck_fk = _deck_id("pendingreviewrow")
    op.create_table(
        "pendingreviewrow",
        sa.Column("id", sa.Integer(), nullable=False),
        deck_id,
        sa.Column("at", sa.DateTime(), nullable=False),
        sa.Column("stage_json", sa.Text(), nullable=False),
        deck_fk,
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pendingreviewrow")),
        sa.UniqueConstraint("deck_id", name=op.f("uq_pendingreviewrow_deck")),
    )

    with op.batch_alter_table("matchuprow", recreate="always") as batch_op:
        batch_op.add_column(
            sa.Column(
                "archived", sa.Boolean(), nullable=False, server_default=sa.false()
            )
        )
    with op.batch_alter_table("matchuprow", recreate="always") as batch_op:
        batch_op.alter_column("archived", server_default=None)


def downgrade() -> None:
    """Downgrade the schema."""
    with op.batch_alter_table("matchuprow", recreate="always") as batch_op:
        batch_op.drop_column("archived")
    op.drop_table("pendingreviewrow")
    op.drop_table("pendingfixrow")
    op.drop_table("pendingchoicerow")
    op.drop_index(op.f("ix_changelogrow_deck_id"), table_name="changelogrow")
    op.drop_table("changelogrow")
