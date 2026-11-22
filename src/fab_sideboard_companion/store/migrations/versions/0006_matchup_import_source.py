"""Matchup import source: the Fabrary name and the import warnings.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-21

Adds the nullable ``matchuprow.fabrary_name`` (a plain ``add_column``, no
recreate: existing matchups get NULL, made by hand) and the child table
``importwarningrow`` (one row per line the import changed, in order;
cascades from ``matchuprow``). The downgrade drops the table and the column
(a batch recreate of ``matchuprow``; its child rows stay, foreign keys are
off during migrations).
"""

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade the schema."""
    op.add_column("matchuprow", sa.Column("fabrary_name", sa.String(), nullable=True))
    op.create_table(
        "importwarningrow",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("matchup_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.CheckConstraint("position >= 0", name=op.f("ck_importwarningrow_position")),
        sa.ForeignKeyConstraint(
            ["matchup_id"],
            ["matchuprow.id"],
            name=op.f("fk_importwarningrow_matchup_id_matchuprow"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_importwarningrow")),
        sa.UniqueConstraint(
            "matchup_id", "position", name=op.f("uq_importwarningrow_position")
        ),
    )


def downgrade() -> None:
    """Downgrade the schema."""
    op.drop_table("importwarningrow")
    with op.batch_alter_table("matchuprow") as batch_op:
        batch_op.drop_column("fabrary_name")
