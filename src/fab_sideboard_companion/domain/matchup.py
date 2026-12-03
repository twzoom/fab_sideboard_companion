"""A matchup: one plan against one opponent hero for one deck.

A hero can have several plans (#41): the plain matchup, the built-in "Going
first" and "Going second" variants and custom variants with a typed name.
``PlanKey`` (hero, kind, name) identifies one; anything about the opponent
(rule scope, tags, legality) goes by the hero alone.

A ``Matchup`` holds stored intent only (spec "Core concepts & data model",
"Matchup lifecycle"); the resolved configuration is computed, and so is the
status (``engine.matchup.matchup_status``: Ready / Needs attention; Archived,
the hero not legal in the deck's format, is set from ``archived``). The deck is
not a field: the store links a matchup to its deck (#17). It is a frozen, strict pydantic model like ``Rule``:
every invalid value raises ``pydantic.ValidationError``; change one with
``replace``, never ``model_copy(update=...)``. There is no JSON form (#17
stores tables).

The one note is optional and kept exactly as typed (owner decision
2026-11-17): no trimming, no length limit, line breaks kept. Control
characters are not refused (also "as typed").

Notes for later tasks: the model does not check that ``disabled_rule_ids``
name existing rules; #17 must drop a deleted rule from every matchup's set.
``fat_deck`` has no effect in SAGE (no fat-deck path; the model does not know
the format; ``engine.matchup``). Stacking acknowledgments are NOT here: they are
per deck (``rules.RulePair``).
"""

from dataclasses import dataclass
from functools import total_ordering
from typing import TYPE_CHECKING, Annotated, Self

from pydantic import (
    BaseModel,
    PlainValidator,
    model_validator,
)

from fab_sideboard_companion.domain.enums import PlanKind, TurnOrder
from fab_sideboard_companion.domain.rules import (
    MODEL_CONFIG,
    HeroKey,
    HeroScope,
    Rule,
    RuleIdSet,
    rule_order,
    string_set,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from pydantic import ValidationInfo

    from fab_sideboard_companion.domain.cards import CardKey


_HEX_DIGITS = frozenset("0123456789abcdef")
FINGERPRINT_LENGTH = 64
"""A flag fingerprint is a sha256 hex digest (``flags.fingerprint_of``)."""


def _check_fingerprint(value: str) -> str:
    if len(value) != FINGERPRINT_LENGTH or not _HEX_DIGITS.issuperset(value):
        msg = f"a fingerprint is 64 lowercase hex characters, got {value!r}"
        raise ValueError(msg)
    return value


def _fingerprints(value: object, info: ValidationInfo) -> frozenset[str]:
    prints = string_set(value, info)
    for fingerprint in sorted(prints):
        _check_fingerprint(fingerprint)
    return prints


MAX_VARIANT_NAME_LENGTH = 40

_BUILT_IN_SUFFIXES = {PlanKind.FIRST: "Going first", PlanKind.SECOND: "Going second"}
_RESERVED_NAMES = frozenset(
    name.casefold() for name in ("Matchup", *_BUILT_IN_SUFFIXES.values())
)
_KIND_ORDER = {kind: position for position, kind in enumerate(PlanKind)}


def variant_name_problem(name: str) -> str | None:
    """Return why ``name`` can't name a custom variant, ``None`` when it can."""
    if not name or name != name.strip():
        return "A variant needs a name without leading or trailing spaces"
    if len(name) > MAX_VARIANT_NAME_LENGTH:
        return f"A variant name has at most {MAX_VARIANT_NAME_LENGTH} characters"
    if name.casefold() in _RESERVED_NAMES:
        return f"A custom variant can't be named {name!r}"
    return None


@total_ordering
@dataclass(frozen=True)
class PlanKey:
    """Which plan of a deck: the opponent hero, the kind and a custom name.

    Ordered by hero, then plain, going first, going second and the custom
    variants by name (ignoring case).

    Raises:
        ValueError: a custom plan without a valid name, or a name on another
            kind.

    """

    hero: CardKey
    kind: PlanKind = PlanKind.PLAIN
    name: str = ""

    def __post_init__(self) -> None:
        """Check that only a custom plan is named, and validly."""
        if self.kind is PlanKind.CUSTOM:
            problem = variant_name_problem(self.name)
        elif self.name:
            problem = f"Only a custom variant has a name, got {self.name!r}"
        else:
            problem = None
        if problem is not None:
            raise ValueError(problem)

    def __lt__(self, other: object) -> bool:
        """Order by hero, kind and name."""
        if not isinstance(other, PlanKey):
            return NotImplemented
        return self._order() < other._order()

    def _order(self) -> tuple[CardKey, int, str, str]:
        return self.hero, _KIND_ORDER[self.kind], self.name.casefold(), self.name

    @property
    def slot(self) -> tuple[CardKey, PlanKind, str]:
        """What a deck holds once: custom names are compared ignoring case."""
        return self.hero, self.kind, self.name.casefold()

    @property
    def built_in(self) -> bool:
        """Whether this is the going-first or going-second variant."""
        return self.kind in _BUILT_IN_SUFFIXES

    @property
    def suffix(self) -> str:
        """The variant's name as shown, "" for the plain matchup."""
        return _BUILT_IN_SUFFIXES.get(self.kind, self.name)

    def display(self, hero_label: str) -> str:
        """Return ``hero_label``, followed by the variant's name for a variant."""
        suffix = self.suffix
        return f"{hero_label} — {suffix}" if suffix else hero_label

    def __str__(self) -> str:
        """Name the plan by the hero's full name."""
        return self.display(str(self.hero))


class Matchup(BaseModel):
    """One plan against one opponent hero for one deck.

    ``kind`` and ``variant_name`` (custom only) tell the hero's plans apart
    (``key``). A built-in variant has no turn order of its own.

    ``hero`` is pitchless (``Pitch.WHITE``). ``disabled_rule_ids`` switch off
    any rule (general or hero-specific) in this matchup. ``turn_order`` is
    ``None`` while unset (the opponent tag, else the deck default, applies). ``acknowledged_fingerprints``
    are the fingerprints of warnings acknowledged in this matchup
    (``flags.fingerprint_of``: 64 lowercase hex characters).
    ``fabrary_name`` is the Fabrary matchup name it was imported from (``None``
    for a matchup made by hand); a re-run of the import skips that name.
    ``import_warnings`` are the lines the import had to change (each becomes
    a WARNING flag, ``engine.matchup``); never cleared automatically.
    ``archived`` is set and cleared by the card data update
    (``changes.matchup_lifecycle``); an archived matchup is never printed.
    """

    model_config = MODEL_CONFIG

    hero: HeroKey
    kind: PlanKind = PlanKind.PLAIN
    variant_name: str = ""
    disabled_rule_ids: RuleIdSet = frozenset()
    turn_order: TurnOrder | None = None
    note: str = ""
    fat_deck: bool = False
    acknowledged_fingerprints: Annotated[
        frozenset[str], PlainValidator(_fingerprints)
    ] = frozenset()
    fabrary_name: str | None = None
    import_warnings: tuple[str, ...] = ()
    archived: bool = False

    @model_validator(mode="after")
    def _check_plan(self) -> Self:
        if self.key.built_in and self.turn_order is not None:
            msg = f"The {self.key.suffix!r} variant has no turn order of its own"
            raise ValueError(msg)
        return self

    @property
    def key(self) -> PlanKey:
        """Which plan this is."""
        return PlanKey(self.hero, self.kind, self.variant_name)

    def effective_turn_order(
        self,
        deck_default: TurnOrder,
        tag_order: TurnOrder | None = None,
        plain_order: TurnOrder | None = None,
    ) -> TurnOrder:
        """Return the turn order to prefer in this matchup.

        The own choice, else for a built-in variant the plain matchup's choice
        (``plain_order``), else the opponent tag's, else the deck default.
        """
        inherited = plain_order if self.key.built_in else None
        return self.turn_order or inherited or tag_order or deck_default

    def is_enabled(self, rule: Rule) -> bool:
        """Whether ``rule`` is not switched off in this matchup."""
        return rule.id not in self.disabled_rule_ids

    def hero_rules(self, rules: Iterable[Rule]) -> list[Rule]:
        """Return the rules scoped to this hero (priority, then id).

        Includes disabled ones; check ``is_enabled``.
        """
        mine = HeroScope(hero=self.hero)
        return sorted((r for r in rules if r.scope == mine), key=rule_order)

    def replace(self, **changes: object) -> Self:
        """Return a copy with ``changes`` applied, validated like a new matchup.

        Raises:
            pydantic.ValidationError: an unknown field or an invalid result.

        """
        fields = {name: getattr(self, name) for name in type(self).model_fields}
        return type(self).model_validate(fields | changes)
