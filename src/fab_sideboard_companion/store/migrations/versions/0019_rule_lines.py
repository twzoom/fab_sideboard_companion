"""Rules hold lines instead of actions: drop every stored rule.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-09

The rule JSON moves to version 2 (``lines``); owner decision: existing rules
are not converted. The upgrade deletes ``rulerow`` and the rows that name a
rule (``disabledrulerow``, ``pairackrow``, ``pendingfixrow``), explicitly,
because foreign keys are off in a migration and nothing cascades. Stale
``ackfingerprintrow`` rows stay: a fingerprint nothing matches is inert. The
downgrade deletes the same rows, since version 2 rules don't load in old code.
"""

from typing import TYPE_CHECKING

from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _drop_rules() -> None:
    op.execute("DELETE FROM disabledrulerow")
    op.execute("DELETE FROM pairackrow")
    op.execute("DELETE FROM pendingfixrow")
    op.execute("DELETE FROM rulerow")


def upgrade() -> None:
    """Delete every rule and the rows naming one."""
    _drop_rules()


def downgrade() -> None:
    """Delete every rule and the rows naming one (version 2 can't load)."""
    _drop_rules()
