"""Deck: the PDF split mode column and AUTOINCREMENT deck ids.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-13

Hand-written batch migration: autogenerate emits neither ``sqlite_autoincrement``
nor a CHECK added to an existing table. The ``deck`` table is recreated with
``id INTEGER PRIMARY KEY AUTOINCREMENT`` (a deleted deck's id is never given
again) and the NOT NULL ``pdf_split_mode`` column with its named CHECK. Existing
decks get ``infer`` through a server default that a second recreate drops (the
model's default is Python-side, like every other default).

A recreate of an AUTOINCREMENT table resets its ``sqlite_sequence`` row to the
highest remaining id (the drop deletes the row, the copy reseeds it), which
would hand a deleted deck's id out again. Every recreate of ``deck`` once it is
AUTOINCREMENT saves the sequence before (``_saved_deck_seq``) and restores it
after (``_restore_deck_seq``); later revisions copy the two statements, since a
revision must not import the app.
"""

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_SEQUENCE_EXISTS = sa.text(
    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sqlite_sequence'"
)
_SAVED_SEQ = sa.text("SELECT seq FROM sqlite_sequence WHERE name = 'deck'")
_DROP_SEQ = sa.text("DELETE FROM sqlite_sequence WHERE name = 'deck'")
_RESTORE_SEQ = sa.text(
    "INSERT INTO sqlite_sequence (name, seq)"
    " SELECT 'deck', max(:saved, coalesce(max(id), 0)) FROM deck"
)


def _saved_deck_seq() -> int | None:
    """Return the deck table's sequence (highest id ever given), if any."""
    bind = op.get_bind()
    if bind.execute(_SEQUENCE_EXISTS).first() is None:
        return None
    return bind.execute(_SAVED_SEQ).scalar()


def _restore_deck_seq(saved: int | None) -> None:
    """Put back a sequence that a recreate lowered (or dropped, if no rows)."""
    if saved is None:
        return
    bind = op.get_bind()
    bind.execute(_DROP_SEQ)
    bind.execute(_RESTORE_SEQ, {"saved": saved})


def upgrade() -> None:
    """Upgrade the schema."""
    mode = sa.Enum(
        "infer",
        "keep",
        name=op.f("ck_deck_pdf_split_mode"),
        native_enum=False,
        create_constraint=True,
        length=16,
    )
    autoincrement = {"sqlite_autoincrement": True}
    with op.batch_alter_table(
        "deck", recreate="always", table_kwargs=autoincrement
    ) as batch_op:
        batch_op.add_column(
            sa.Column("pdf_split_mode", mode, nullable=False, server_default="infer")
        )
    # Not AUTOINCREMENT before the first recreate, so its sequence is max(id)
    # now and the restore below changes nothing here: in 0002 it only shows
    # the pattern later revisions must copy. The real guard is
    # test_deleted_deck_ids_stay_used_through_later_migrations.
    saved = _saved_deck_seq()
    with op.batch_alter_table(
        "deck", recreate="always", table_kwargs=autoincrement
    ) as batch_op:
        batch_op.alter_column("pdf_split_mode", server_default=None)
    _restore_deck_seq(saved)


def downgrade() -> None:
    """Downgrade the schema."""
    with op.batch_alter_table(
        "deck", recreate="always", table_kwargs={"sqlite_autoincrement": False}
    ) as batch_op:
        batch_op.drop_constraint(op.f("ck_deck_pdf_split_mode"), type_="check")
        batch_op.drop_column("pdf_split_mode")
