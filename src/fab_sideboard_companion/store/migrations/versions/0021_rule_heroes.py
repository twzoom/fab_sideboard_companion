"""A general rule's condition can list heroes: rule JSON version 3.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-10

The upgrade rewrites every ``rulerow.rule_json`` from version 2 to 3: the
version, and ``"heroes": []`` after ``classes_talents`` in a condition. It
writes the stable form ``Rule.to_json`` gives (compact, keys in field order,
non-ASCII as is) without importing app code. The downgrade deletes every rule
that lists a hero, and the rows naming one (as ``0019``: foreign keys are off
in a migration, so nothing cascades), then writes the rest back as version 2.
"""

import json
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD = 2
_NEW = 3


def _dump(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def _rewrite(change: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
    connection = op.get_bind()
    rows = connection.execute(sa.text("SELECT id, rule_json FROM rulerow")).all()
    for rule_id, text in rows:
        data = change(json.loads(text))
        connection.execute(
            sa.text("UPDATE rulerow SET rule_json = :json WHERE id = :id"),
            {"json": _dump(data), "id": rule_id},
        )


def _to_v3(data: dict[str, Any]) -> dict[str, Any]:
    if data.get("version") != _OLD:
        version = data.get("version")
        msg = f"rule {data.get('id')!r} has version {version!r}, not {_OLD}"
        raise ValueError(msg)
    data["version"] = _NEW
    condition = data.get("condition")
    if isinstance(condition, dict):
        condition["heroes"] = []
    return data


def _to_v2(data: dict[str, Any]) -> dict[str, Any]:
    data["version"] = _OLD
    condition = data.get("condition")
    if isinstance(condition, dict):
        condition.pop("heroes", None)
    return data


def upgrade() -> None:
    """Write every rule as version 3, listing no hero."""
    _rewrite(_to_v3)


def downgrade() -> None:
    """Delete the rules that list a hero; write the rest as version 2."""
    connection = op.get_bind()
    rows = connection.execute(sa.text("SELECT id, rule_json FROM rulerow")).all()
    doomed = [
        rule_id
        for rule_id, text in rows
        if (json.loads(text).get("condition") or {}).get("heroes")
    ]
    for rule_id in doomed:
        for sql in (
            "DELETE FROM disabledrulerow WHERE rule_id = :id",
            "DELETE FROM pairackrow WHERE first_rule_id = :id OR second_rule_id = :id",
            "DELETE FROM pendingfixrow WHERE rule_id = :id",
            "DELETE FROM rulerow WHERE id = :id",
        ):
            connection.execute(sa.text(sql), {"id": rule_id})
    _rewrite(_to_v2)
