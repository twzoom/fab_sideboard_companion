"""Matchup targets: a class, a talent, an opponent tag or a name instead of one hero.

A target takes the place of the opponent hero: its key is a pitchless
``CardKey(target.name)``, so rule scopes, plans and every stored table work for
it as for a hero. The name is ``"@class:wizard"``, ``"@talent:draconic"`` (class
and talent slugs), ``"@tag:Aggro"`` (the opponent tag as typed) or
``"@name:Fatigue: slow"`` (a Fabrary matchup name no hero was picked for yet,
stripped, colons and all); no card name starts with ``"@"``.

A name target stands for no hero: it covers nobody and no general rule names
it (owner decision), so its matchup holds only its own rules.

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
    NAME = "name"
    """A matchup without a hero yet, under its Fabrary name."""


@dataclass(frozen=True, slots=True)
class Target:
    """One class, talent, opponent tag or matchup name.

    ``value`` is the class or talent slug, or the tag or name as typed.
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
        """The name as shown: "Wizard", "Light", a tag or name as typed."""
        if self.kind in {TargetKind.TAG, TargetKind.NAME}:
            return self.value
        return " ".join(word.capitalize() for word in self.value.split("-"))

    @property
    def marker(self) -> str:
        """Which kind of target, as shown next to the title ("" for a name)."""
        return "" if self.kind is TargetKind.NAME else self.kind.value

    @property
    def label(self) -> str:
        """The title with its marker: "Wizard (class)"; a name alone."""
        return f"{self.title} ({self.marker})" if self.marker else self.title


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
    heroes tagged with it; a name nobody.
    """
    if target.kind is TargetKind.NAME:
        return False
    if target.kind is TargetKind.TAG:
        return target.value in opponent_tags
    return target.value in supertypes or target.value in essence


def named_by(
    target: Target,
    *,
    opponent_tags: frozenset[str],
    classes_talents: frozenset[str],
) -> bool:
    """Whether a rule condition with these entries names the target.

    Never a name target, even one spelled like a class (owner decision: no
    general rule applies to a matchup without a hero).
    """
    if target.kind is TargetKind.NAME:
        return False
    if target.kind is TargetKind.TAG:
        return target.value in opponent_tags
    return target.value in classes_talents


def targeted_tags(matchup_names: Iterable[str]) -> frozenset[str]:
    """Return the opponent tags the deck's matchups target.

    ``matchup_names`` are the opponent names of the matchups. A targeted tag may
    have no hero; with the tags on heroes it makes up the deck's opponent tags.
    """
    targets = (parse_target(name) for name in matchup_names)
    return frozenset(
        t.value for t in targets if t is not None and t.kind is TargetKind.TAG
    )


UNNAMED = "Unnamed matchup"
"""The name target of a Fabrary matchup with a blank name."""


def name_target(fabrary_name: str) -> Target:
    """Return the name target of a Fabrary matchup name (stripped; blank: ``UNNAMED``)."""
    return Target(TargetKind.NAME, fabrary_name.strip() or UNNAMED)
