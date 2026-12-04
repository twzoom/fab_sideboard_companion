"""Matchup targets: a class, a talent or an opponent tag instead of one hero (#134).

A target takes the place of the opponent hero: its key is a pitchless
``CardKey(target.name)``, so rule scopes, plans and every stored table work for
it as for a hero. The name is ``"@class:wizard"``, ``"@talent:draconic"`` (class
and talent slugs) or ``"@tag:Aggro"`` (the opponent tag as typed); no card name
starts with ``"@"``.

A leaf module: ``domain.cards`` imports it, so it imports nothing of the app.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

_PREFIX = "@"


class TargetKind(StrEnum):
    """What a target names; the value is the marker shown next to its name."""

    CLASS = "class"
    TALENT = "talent"
    TAG = "tag"


@dataclass(frozen=True, slots=True)
class Target:
    """One class, talent or opponent tag.

    ``value`` is the class or talent slug, or the tag as typed.
    """

    kind: TargetKind
    value: str

    def __post_init__(self) -> None:
        """Reject a blank value and outer whitespace."""
        if not self.value or self.value != self.value.strip():
            msg = f"a target needs a value without outer whitespace: {self.value!r}"
            raise ValueError(msg)

    @property
    def name(self) -> str:
        """The name of the target's opponent key."""
        return f"{_PREFIX}{self.kind.value}:{self.value}"

    @property
    def title(self) -> str:
        """The name as shown: "Wizard", "Light", a tag as typed."""
        if self.kind is TargetKind.TAG:
            return self.value
        return " ".join(word.capitalize() for word in self.value.split("-"))

    @property
    def marker(self) -> str:
        """Which kind of target, as shown next to the title."""
        return self.kind.value

    @property
    def label(self) -> str:
        """The title with its marker: "Wizard (class)"."""
        return f"{self.title} ({self.marker})"


def parse_target(name: str) -> Target | None:
    """Return the target an opponent key's name stands for, ``None`` for a hero."""
    if not name.startswith(_PREFIX):
        return None
    kind, found, value = name.removeprefix(_PREFIX).partition(":")
    if not found or kind not in TargetKind or not value or value != value.strip():
        return None
    return Target(TargetKind(kind), value)


def covers(
    target: Target,
    *,
    supertypes: frozenset[str],
    essence: frozenset[str],
    opponent_tags: frozenset[str],
) -> bool:
    """Whether the target covers a hero with these facts.

    A class or talent covers the heroes that have it or its Essence; a tag the
    heroes tagged with it.
    """
    if target.kind is TargetKind.TAG:
        return target.value in opponent_tags
    return target.value in supertypes or target.value in essence


def named_by(
    target: Target,
    *,
    opponent_tags: frozenset[str],
    classes_talents: frozenset[str],
) -> bool:
    """Whether a rule condition with these entries names the target."""
    if target.kind is TargetKind.TAG:
        return target.value in opponent_tags
    return target.value in classes_talents


def opponent_tag_vocabulary(
    hero_tags: Iterable[str],
    matchup_names: Iterable[str],
    condition_tags: Iterable[str],
) -> frozenset[str]:
    """Return every opponent tag a deck knows.

    ``hero_tags`` are the tags on heroes, ``matchup_names`` the opponent names
    of the deck's matchups (tag targets count) and ``condition_tags`` the tags
    general rule conditions list. A tag may have no hero.
    """
    targets = (parse_target(name) for name in matchup_names)
    targeted = {t.value for t in targets if t is not None and t.kind is TargetKind.TAG}
    return frozenset(hero_tags) | targeted | frozenset(condition_tags)
