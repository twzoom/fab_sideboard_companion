"""Deck: Fabrary name, last modified, and a shareable Fabrary link.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-21

Hand-written batch migration (the ``deck`` recreate must keep
``sqlite_autoincrement`` and the deck sequence, see ``0002``). Adds the
nullable ``fabrary_name`` and the NOT NULL ``modified_at`` (a server default in
the first recreate, dropped by a second), and replaces the UNIQUE constraint on
``fabrary_link`` with a plain index: several decks may share a link.

Backfill: a deck with a link gets ``fabrary_name = name`` (its name came from
a card list txt); ``modified_at`` is the ``imported_at`` text of the deck's
newest version (highest id), else the migration time.
"""

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "0005"
down_revision: str | None = "0004"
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
_BACKFILL_NAME = sa.text(
    "UPDATE deck SET fabrary_name = name WHERE fabrary_link IS NOT NULL"
)
_BACKFILL_MODIFIED = sa.text(
    "UPDATE deck SET modified_at = coalesce("
    "(SELECT imported_at FROM deckversion WHERE deckversion.deck_id = deck.id"
    " ORDER BY deckversion.id DESC LIMIT 1), CURRENT_TIMESTAMP)"
)
_SHARED_LINKS = sa.text(
    "SELECT fabrary_link FROM deck WHERE fabrary_link IS NOT NULL"
    " GROUP BY fabrary_link HAVING count(*) > 1 ORDER BY fabrary_link"
)
_AUTOINCREMENT = {"sqlite_autoincrement": True}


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
    saved = _saved_deck_seq()
    with op.batch_alter_table(
        "deck", recreate="always", table_kwargs=_AUTOINCREMENT
    ) as batch_op:
        batch_op.add_column(sa.Column("fabrary_name", sa.String(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "modified_at",
                sa.DateTime(),
                nullable=False,
                server_default=sa.text("CURRENT_TIMESTAMP"),
            )
        )
        batch_op.drop_constraint(op.f("uq_deck_fabrary_link"), type_="unique")
        batch_op.create_index(op.f("ix_deck_fabrary_link"), ["fabrary_link"])
    bind = op.get_bind()
    bind.execute(_BACKFILL_NAME)
    bind.execute(_BACKFILL_MODIFIED)
    with op.batch_alter_table(
        "deck", recreate="always", table_kwargs=_AUTOINCREMENT
    ) as batch_op:
        batch_op.alter_column("modified_at", server_default=None)
    _restore_deck_seq(saved)


def downgrade() -> None:
    """Downgrade the schema (refused while two decks share a Fabrary link)."""
    shared = op.get_bind().execute(_SHARED_LINKS).scalars().all()
    if shared:
        msg = (
            "Cannot downgrade: several decks share a Fabrary link "
            f"({', '.join(shared[:3])}); keep each Fabrary link on at most one deck first"
        )
        raise RuntimeError(msg)
    saved = _saved_deck_seq()
    with op.batch_alter_table(
        "deck", recreate="always", table_kwargs=_AUTOINCREMENT
    ) as batch_op:
        batch_op.drop_index(op.f("ix_deck_fabrary_link"))
        batch_op.drop_column("modified_at")
        batch_op.drop_column("fabrary_name")
        batch_op.create_unique_constraint(
            op.f("uq_deck_fabrary_link"), ["fabrary_link"]
        )
    _restore_deck_seq(saved)
