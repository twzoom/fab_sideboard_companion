"""One saved PDF layout.

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-28

Deletes the layouts saved per PDF version (the app settings ``pdf_layout_full``
and ``pdf_layout_compact``); the app now saves one layout, ``pdf_layout``. No
schema change.

The downgrade does nothing: these are display settings, and the old app falls
back to its defaults.
"""

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_DELETE_LAYOUTS = sa.text(
    "DELETE FROM appsetting WHERE name IN ('pdf_layout_full', 'pdf_layout_compact')"
)


def upgrade() -> None:
    """Delete the layouts saved per PDF version."""
    op.execute(_DELETE_LAYOUTS)


def downgrade() -> None:
    """Keep the settings as they are."""
