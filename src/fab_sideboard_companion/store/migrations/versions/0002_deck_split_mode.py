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
    with op.batch_alter_table(
        "deck", recreate="always", table_kwargs=autoincrement
    ) as batch_op:
        batch_op.alter_column("pdf_split_mode", server_default=None)


def downgrade() -> None:
    """Downgrade the schema."""
    with op.batch_alter_table(
        "deck", recreate="always", table_kwargs={"sqlite_autoincrement": False}
    ) as batch_op:
        batch_op.drop_constraint(op.f("ck_deck_pdf_split_mode"), type_="check")
        batch_op.drop_column("pdf_split_mode")
