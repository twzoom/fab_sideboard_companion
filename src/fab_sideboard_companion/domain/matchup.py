"""A matchup: one opponent hero for one deck, with its own settings.

A ``Matchup`` holds stored intent only (spec "Core concepts & data model",
"Matchup lifecycle"); the resolved configuration is computed, and so is the
status (``engine.matchup.matchup_status``: Ready / Needs attention; Archived,
the hero not legal in the deck's format, comes with M5; until then that hero is
an error flag). The deck is not a field: the store links a
matchup to its deck (#17). It is a frozen, strict pydantic model like ``Rule``:
every invalid value raises ``pydantic.ValidationError``; change one with
``replace``, never ``model_copy(update=...)``. There is no JSON form (#17
stores tables).

Notes are kept exactly as typed (owner decision 2026-11-17): no trimming, no
length limit, line breaks kept. Only an empty short note counts as missing
(``has_short_note``); a whitespace-only one is present. Control characters
are not refused (also "as typed").

Notes for later tasks: the model does not check that ``disabled_rule_ids``
name existing rules; #17 must drop a deleted rule from every matchup's set.
``fat_deck`` has no effect in SAGE (no fat-deck path; the model does not know
the format; ``engine.matchup``). Stacking acknowledgments are NOT here: they are
per deck (``rules.RulePair``).
"""

from typing import TYPE_CHECKING, Annotated, Self

from pydantic import (
    BaseModel,
    PlainValidator,
)

from fab_sideboard_companion.domain.enums import TurnOrder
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


class Matchup(BaseModel):
    """One opponent hero for one deck.

    ``hero`` is pitchless (``Pitch.WHITE``). ``disabled_rule_ids`` switch off
    any rule (general or hero-specific) in this matchup. ``turn_order`` is
    ``None`` while unset (the deck default applies). ``acknowledged_fingerprints``
    are the fingerprints of warnings acknowledged in this matchup
    (``flags.fingerprint_of``: 64 lowercase hex characters).
    ``fabrary_name`` is the Fabrary matchup name it was imported from (``None``
    for a matchup made by hand); a re-run of the import skips that name.
    ``import_warnings`` are the lines the import had to change (each becomes
    a WARNING flag, ``engine.matchup``); never cleared automatically.
    """

    model_config = MODEL_CONFIG

    hero: HeroKey
    disabled_rule_ids: RuleIdSet = frozenset()
    turn_order: TurnOrder | None = None
    short_note: str = ""
    full_note: str = ""
    fat_deck: bool = False
    acknowledged_fingerprints: Annotated[
        frozenset[str], PlainValidator(_fingerprints)
    ] = frozenset()
    fabrary_name: str | None = None
    import_warnings: tuple[str, ...] = ()

    @property
    def has_short_note(self) -> bool:
        """Whether the short note is present: anything but ``""``."""
        return self.short_note != ""

    def effective_turn_order(self, deck_default: TurnOrder) -> TurnOrder:
        """Return the matchup's own turn order if set, else ``deck_default``."""
        return self.turn_order if self.turn_order is not None else deck_default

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
