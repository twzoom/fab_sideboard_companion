"""Fabrary matchups no longer wait for answers: they only wait to import.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-10

``fabrarymatchuprow`` loses ``problem`` and its unique name: one PDF can hold
a name twice, and every row imports in ``id`` order. ``held`` now means "held
for the pending review" (a discard drops it); the former visible entries
(``held = 0``) become rows waiting for release, unless a held row of the same
deck and name exists (it is newer: the visible one is deleted). Hand-written
batch migration (``0015``); foreign keys are off, so nothing cascades. The
downgrade keeps the first row per deck, name and flag and restores
``problem`` (empty) and the unique key.
"""

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_KEY = "uq_fabrarymatchuprow_key"


def upgrade() -> None:
    """Drop the visible rows a held one replaces, then ``problem`` and the key."""
    op.execute(
        "DELETE FROM fabrarymatchuprow WHERE held = 0 AND EXISTS ("
        "SELECT 1 FROM fabrarymatchuprow AS newer WHERE newer.held = 1 "
        "AND newer.deck_id = fabrarymatchuprow.deck_id "
        "AND newer.name = fabrarymatchuprow.name)"
    )
    with op.batch_alter_table("fabrarymatchuprow", recreate="always") as batch_op:
        batch_op.drop_constraint(op.f(_KEY), type_="unique")
        batch_op.drop_column("problem")


def downgrade() -> None:
    """Keep the first row per deck, name and flag; restore ``problem`` and the key."""
    op.execute(
        "DELETE FROM fabrarymatchuprow WHERE id NOT IN ("
        "SELECT MIN(id) FROM fabrarymatchuprow GROUP BY deck_id, name, held)"
    )
    with op.batch_alter_table("fabrarymatchuprow", recreate="always") as batch_op:
        batch_op.add_column(sa.Column("problem", sa.String(), nullable=True))
        batch_op.create_unique_constraint(op.f(_KEY), ["deck_id", "name", "held"])
