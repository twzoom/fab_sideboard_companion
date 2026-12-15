"""Hero aliases replace hero nicknames.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-14

Renames the ``hero_nicknames`` app setting to ``hero_aliases`` and turns each
nickname into an alias that is selected. No row stays no row (the prefilled
aliases apply). An unreadable value is dropped, as the app read it as the
default. The downgrade writes each selected alias back as a nickname; the other
aliases are lost (a hero has one nickname).
"""

import json
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa
from alembic import op

from fab_sideboard_companion.cards.names import loose_name

MIRROR = "mirror"  # ``domain.hero_names.MIRROR`` as of this revision

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD = "hero_nicknames"
_NEW = "hero_aliases"


def _swap(old: str, new: str, convert: Callable[[Any], Any]) -> None:
    bind = op.get_bind()
    value = bind.execute(
        sa.text("SELECT value FROM appsetting WHERE name = :name"), {"name": old}
    ).scalar()
    if value is None:
        return
    bind.execute(sa.text("DELETE FROM appsetting WHERE name = :name"), {"name": old})
    try:
        converted = convert(json.loads(value))
    except ValueError, KeyError, TypeError, AttributeError:
        return
    bind.execute(
        sa.text("INSERT INTO appsetting (name, value) VALUES (:name, :value)"),
        {"name": new, "value": json.dumps(converted)},
    )


def _to_aliases(stored: dict[str, dict[str, str]]) -> dict[str, dict]:
    """Keep every nickname the alias rules allow, so one bad entry loses only itself.

    "mirror" is built in now, and a nickname loosely equal to an earlier hero's
    would make the whole stored value unreadable.
    """
    kept: dict[str, str] = {}
    taken = {MIRROR}
    for hero, nick in stored["nicknames"].items():
        loose = loose_name(nick)
        if loose in taken:
            continue
        taken.add(loose)
        kept[hero] = nick
    return {"aliases": {hero: [nick] for hero, nick in kept.items()}, "selected": kept}


def _to_nicknames(stored: dict[str, dict]) -> dict[str, dict[str, str]]:
    return {"nicknames": dict(stored["selected"])}


def upgrade() -> None:
    """Upgrade the schema."""
    _swap(_OLD, _NEW, _to_aliases)


def downgrade() -> None:
    """Downgrade the schema."""
    _swap(_NEW, _OLD, _to_nicknames)
