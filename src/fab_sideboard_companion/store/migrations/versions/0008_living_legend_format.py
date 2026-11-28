"""Deck: the Living Legend format.

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-27

Hand-written batch migration: autogenerate does not detect a changed CHECK. The
``deck`` table is recreated with ``ck_deck_format`` allowing ``LL`` too, keeping
``sqlite_autoincrement`` and the deck sequence (see ``0002``). The downgrade is
refused while a Living Legend deck exists.
"""

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "0008"
down_revision: str | None = "0007"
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
_LL_DECKS = sa.text("SELECT name FROM deck WHERE format = 'LL' ORDER BY id")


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


def _set_format_check(condition: str) -> None:
    """Recreate ``deck`` with ``condition`` as its format CHECK."""
    saved = _saved_deck_seq()
    with op.batch_alter_table(
        "deck", recreate="always", table_kwargs={"sqlite_autoincrement": True}
    ) as batch_op:
        batch_op.drop_constraint(op.f("ck_deck_format"), type_="check")
        batch_op.create_check_constraint(op.f("ck_deck_format"), condition)
    _restore_deck_seq(saved)


def upgrade() -> None:
    """Upgrade the schema."""
    _set_format_check("format IN ('CC', 'SAGE', 'LL')")


def downgrade() -> None:
    """Downgrade the schema (refused while a Living Legend deck exists)."""
    decks = op.get_bind().execute(_LL_DECKS).scalars().all()
    if decks:
        msg = (
            "Cannot downgrade: there are Living Legend decks "
            f"({', '.join(decks[:3])}); delete them first"
        )
        raise RuntimeError(msg)
    _set_format_check("format IN ('CC', 'SAGE')")
