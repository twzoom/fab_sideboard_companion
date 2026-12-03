"""Several plans per hero: the matchup variant columns.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-03

Adds ``kind`` (VARCHAR with a named CHECK) and ``variant_name`` to
``matchuprow``, ``pendingchoicerow`` and ``newcarddismissalrow`` and puts both
into their unique keys. Existing rows are plain matchups (server defaults that a
second recreate drops: the model's defaults are Python-side). Child rows of
``matchuprow`` stay: foreign keys are off during migrations. The downgrade
refuses while a variant exists: dropping the columns would merge plans.
"""

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_KINDS = ("plain", "first", "second", "custom")

# table, unique constraint before and after: (name, columns)
_TABLES = (
    (
        "matchuprow",
        ("uq_matchuprow_hero", ["deck_id", "hero_name"]),
        ("uq_matchuprow_plan", ["deck_id", "hero_name", "kind", "variant_name"]),
    ),
    (
        "pendingchoicerow",
        ("uq_pendingchoicerow_key", ["deck_id", "hero_name", "cause_ref"]),
        (
            "uq_pendingchoicerow_key",
            ["deck_id", "hero_name", "kind", "variant_name", "cause_ref"],
        ),
    ),
    (
        "newcarddismissalrow",
        ("uq_newcarddismissalrow_key", ["new_card_id", "hero_name"]),
        (
            "uq_newcarddismissalrow_key",
            ["new_card_id", "hero_name", "kind", "variant_name"],
        ),
    ),
)

_VARIANTS = {
    "matchuprow": sa.text("SELECT 1 FROM matchuprow WHERE kind != 'plain'"),
    "pendingchoicerow": sa.text("SELECT 1 FROM pendingchoicerow WHERE kind != 'plain'"),
    "newcarddismissalrow": sa.text(
        "SELECT 1 FROM newcarddismissalrow WHERE kind != 'plain'"
    ),
}


def _kind(table: str) -> sa.Enum:
    return sa.Enum(
        *_KINDS,
        name=op.f(f"ck_{table}_kind"),
        native_enum=False,
        create_constraint=True,
        length=16,
    )


def upgrade() -> None:
    """Upgrade the schema."""
    for table, (old, _), (new, columns) in _TABLES:
        with op.batch_alter_table(table, recreate="always") as batch_op:
            batch_op.add_column(
                sa.Column("kind", _kind(table), nullable=False, server_default="plain")
            )
            batch_op.add_column(
                sa.Column(
                    "variant_name", sa.String(), nullable=False, server_default=""
                )
            )
            batch_op.drop_constraint(op.f(old), type_="unique")
            batch_op.create_unique_constraint(op.f(new), columns)
        with op.batch_alter_table(table, recreate="always") as batch_op:
            batch_op.alter_column("kind", server_default=None)
            batch_op.alter_column("variant_name", server_default=None)


def downgrade() -> None:
    """Downgrade the schema; refuse while a variant exists.

    Raises:
        RuntimeError: a matchup, choice or dismissal belongs to a variant.

    """
    bind = op.get_bind()
    for table, query in _VARIANTS.items():
        if bind.execute(query).first() is not None:
            msg = f"Can't downgrade: {table} holds matchup variants; delete them first"
            raise RuntimeError(msg)
    for table, (old, columns), (new, _) in _TABLES:
        with op.batch_alter_table(table, recreate="always") as batch_op:
            batch_op.drop_constraint(op.f(new), type_="unique")
            batch_op.drop_constraint(op.f(f"ck_{table}_kind"), type_="check")
            batch_op.drop_column("variant_name")
            batch_op.drop_column("kind")
            batch_op.create_unique_constraint(op.f(old), columns)
