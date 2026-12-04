"""Modular zones: the slots the user chose for modular equipment.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-03

Adds the nullable JSON column ``deck.default_modular_zones``. The downgrade
drops it; the slots are only a placement preference.
"""

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the column."""
    op.add_column("deck", sa.Column("default_modular_zones", sa.JSON(), nullable=True))


def downgrade() -> None:
    """Drop the column (a plain drop keeps the id sequence of ``deck``)."""
    op.drop_column("deck", "default_modular_zones")
