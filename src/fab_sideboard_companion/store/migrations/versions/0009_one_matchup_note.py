"""One notes field per matchup.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-28

Replaces ``matchuprow.short_note`` and ``full_note`` with ``note``. The upgrade
combines them per matchup: a note that is empty or whitespace only adds nothing,
two equal notes are kept once, otherwise the short note comes first and the full
note follows on a new line; a kept note is copied unchanged.

The downgrade is lossy: both old columns get a copy of ``note`` (so the old
app's status stays as it is now); which text was the short one is gone.

Each way, the new columns are added with a server default in one batch recreate
of ``matchuprow`` (which also drops the old ones after the rows are filled), and
a second recreate drops the default. The matchups' child rows stay: foreign keys
are off during migrations.
"""

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_OLD_NOTES = sa.text("SELECT id, short_note, full_note FROM matchuprow")
_SET_NOTE = sa.text("UPDATE matchuprow SET note = :note WHERE id = :id")
_COPY_NOTE = sa.text("UPDATE matchuprow SET short_note = note, full_note = note")


def _combined(short: str, full: str) -> str:
    """Return the one note for a matchup's short and full note."""
    notes = [note for note in (short, full) if note.strip()]
    if len(notes) > 1 and short == full:
        return short
    return "\n".join(notes)


def _add_text_column(name: str) -> sa.Column[str]:
    return sa.Column(name, sa.Text(), nullable=False, server_default="")


def upgrade() -> None:
    """Upgrade the schema."""
    with op.batch_alter_table("matchuprow", recreate="always") as batch_op:
        batch_op.add_column(_add_text_column("note"))
    bind = op.get_bind()
    for matchup_id, short, full in bind.execute(_OLD_NOTES).all():
        bind.execute(_SET_NOTE, {"id": matchup_id, "note": _combined(short, full)})
    with op.batch_alter_table("matchuprow", recreate="always") as batch_op:
        batch_op.alter_column("note", server_default=None)
        batch_op.drop_column("short_note")
        batch_op.drop_column("full_note")


def downgrade() -> None:
    """Downgrade the schema."""
    with op.batch_alter_table("matchuprow", recreate="always") as batch_op:
        batch_op.add_column(_add_text_column("short_note"))
        batch_op.add_column(_add_text_column("full_note"))
    op.get_bind().execute(_COPY_NOTE)
    with op.batch_alter_table("matchuprow", recreate="always") as batch_op:
        batch_op.alter_column("short_note", server_default=None)
        batch_op.alter_column("full_note", server_default=None)
        batch_op.drop_column("note")
