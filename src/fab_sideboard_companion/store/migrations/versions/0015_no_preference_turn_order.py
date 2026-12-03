"""Turn order: the "No preference" value.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-03

Hand-written batch migration: autogenerate does not detect a changed CHECK.
``deck`` and ``matchuprow`` are recreated with ``ck_deck_turn_order_default``
and ``ck_matchuprow_turn_order`` allowing ``no_preference`` too; data is
untouched. ``deck`` keeps ``sqlite_autoincrement`` and its sequence (see
``0002``). Child rows stay: foreign keys are off during migrations. The
downgrade is refused while a deck default or a matchup holds the value.
"""

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "0015"
down_revision: str | None = "0014"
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
_USING_DECKS = sa.text(
    "SELECT name FROM deck WHERE turn_order_default = 'no_preference'"
    " OR id IN (SELECT deck_id FROM matchuprow WHERE turn_order = 'no_preference')"
    " ORDER BY id"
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


def _set_checks(values: str) -> None:
    """Recreate both tables with ``values`` as the allowed turn orders."""
    saved = _saved_deck_seq()
    with op.batch_alter_table(
        "deck", recreate="always", table_kwargs={"sqlite_autoincrement": True}
    ) as batch_op:
        name = op.f("ck_deck_turn_order_default")
        batch_op.drop_constraint(name, type_="check")
        batch_op.create_check_constraint(name, f"turn_order_default IN ({values})")
    _restore_deck_seq(saved)
    with op.batch_alter_table("matchuprow", recreate="always") as batch_op:
        name = op.f("ck_matchuprow_turn_order")
        batch_op.drop_constraint(name, type_="check")
        batch_op.create_check_constraint(name, f"turn_order IN ({values})")


def upgrade() -> None:
    """Upgrade the schema."""
    _set_checks("'first', 'second', 'no_preference'")


def downgrade() -> None:
    """Downgrade the schema (refused while "No preference" is stored)."""
    decks = op.get_bind().execute(_USING_DECKS).scalars().all()
    if decks:
        msg = (
            'Cannot downgrade: decks use the "No preference" turn order '
            f"({', '.join(decks[:3])}); change it first"
        )
        raise RuntimeError(msg)
    _set_checks("'first', 'second'")
