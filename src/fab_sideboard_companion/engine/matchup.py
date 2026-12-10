"""Resolved matchups: resolution steps 1 to 5, acknowledgments and status.

``resolve_matchup`` runs the rules (``engine.resolve``), validates the result
(``engine.validate``) and attaches the stacking warnings (``engine.stacking``).
An opponent hero that is not legal or is banned in the format is an error
(``engine.validate.MATCHUP_HERO_NOT_LEGAL``).
``open_flags`` applies the acknowledgments and ``matchup_status`` turns the
open flags into Ready or Needs attention (Archived comes from
``Matchup.archived``, set in ``engine.deck_resolution``).

Acknowledgments:

* An error is never acknowledged.
* A warning is quiet while its fingerprint is in
  ``Matchup.acknowledged_fingerprints``; it comes back when its condition (and
  so its fingerprint) changes.
* The fat-deck marker (``Matchup.fat_deck``) acknowledges the over-minimum
  warning (``MATCH_DECK_OVER``) only, never a size error.
* A stacking warning is quiet only when its ``RulePair`` is in the deck's pair
  set (``pair_acks``), whatever the matchup; a stacking fingerprint in
  ``acknowledged_fingerprints`` does nothing. Pairs of rules that no longer
  exist are ignored.
* Info flags never block.

A matchup whose own turn order differs from the one its opponent's built-in tag
sets (``DeckTags.turn_order``) gets the WARNING ``matchup.turn_order_mismatch``;
its condition holds both values, so an acknowledgment returns when either
changes. "No preference" never warns.

Each line the Fabrary import had to change (``Matchup.import_warnings``) is a
WARNING ``matchup.import_adjusted`` (subject ``"import"``, condition the
line), acknowledged one by one like any warning.
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import FlagLevel, MatchupStatus, TurnOrder
from fab_sideboard_companion.domain.flags import Flag, FlagSet
from fab_sideboard_companion.domain.pitch_warning import DEFAULT_PITCH_WARNING
from fab_sideboard_companion.domain.targets import parse_target
from fab_sideboard_companion.engine.resolve import resolve_traced
from fab_sideboard_companion.engine.stacking import STACKING, stacking_flags
from fab_sideboard_companion.engine.validate import (
    MATCH_DECK_OVER,
    ValidationInputs,
    hero_legality_flag,
    validate_matchup,
)

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Collection

    from fab_sideboard_companion.domain.enums import Format
    from fab_sideboard_companion.domain.matchup import Matchup
    from fab_sideboard_companion.domain.pitch_warning import PitchWarningSettings
    from fab_sideboard_companion.domain.rules import RulePair
    from fab_sideboard_companion.domain.tags import DeckTags
    from fab_sideboard_companion.engine.config import Configuration
    from fab_sideboard_companion.engine.resolve import AppliedRule, ResolveInputs
    from fab_sideboard_companion.engine.stacking import StackingFlag


IMPORT_ADJUSTED = "matchup.import_adjusted"
IMPORT_SUBJECT = "import"
TURN_ORDER_MISMATCH = "matchup.turn_order_mismatch"
TURN_ORDER_SUBJECT = "turn order"


def import_flags(matchup: Matchup) -> FlagSet:
    """Return one WARNING per line the Fabrary import changed."""
    return FlagSet(
        Flag.create(
            FlagLevel.WARNING,
            IMPORT_ADJUSTED,
            f"Imported from Fabrary with changes: {line}",
            IMPORT_SUBJECT,
            condition={"line": line},
        )
        for line in matchup.import_warnings
    )


def turn_order_flags(matchup: Matchup, tags: DeckTags) -> FlagSet:
    """Return the WARNING for going first or second against the opponent's tag."""
    tagged = tags.turn_order(matchup.hero)
    chosen = matchup.turn_order
    if chosen is None or tagged is None or chosen in (tagged, TurnOrder.NO_PREFERENCE):
        return FlagSet()
    return FlagSet(
        [
            Flag.create(
                FlagLevel.WARNING,
                TURN_ORDER_MISMATCH,
                f"You chose to go {chosen.value}, but {matchup.hero.name} is tagged "
                f'"Go {tagged.value}"',
                TURN_ORDER_SUBJECT,
                condition={"chosen": chosen.value, "tag": tagged.value},
            )
        ]
    )


@dataclass(frozen=True, slots=True)
class ResolvedMatchup:
    """A matchup's final configuration and its stacking warnings.

    ``config.flags`` holds every flag, the stacking ones included;
    ``stacking`` pairs each of those with its ``RulePair``.
    """

    config: Configuration
    stacking: tuple[StackingFlag, ...]
    applied: tuple[AppliedRule, ...] = field(default=(), compare=False)
    """The rules that ran, in order (empty for a hero missing from the card
    data); not part of equality, which is config and stacking."""


def resolve_matchup(
    start: Configuration,
    inputs: ResolveInputs,
    *,
    fmt: Format,
    today: dt.date,
    pitch_warning: PitchWarningSettings = DEFAULT_PITCH_WARNING,
) -> ResolvedMatchup:
    """Resolve, validate and attach the stacking flags (steps 1 to 5).

    ``start`` is the default configuration (also the pitch counts' "before").
    ``today`` is the system date; tests pass a fixed one. ``pitch_warning``
    are the app-wide pitch warning settings.

    Raises:
        UnknownCardError: a card or the opponent hero is not in ``inputs.cards``.

    """
    traced = resolve_traced(start, inputs)
    checks = ValidationInputs(inputs.decklist, inputs.cards, fmt, today, pitch_warning)
    validated = validate_matchup(traced.config, start, checks)
    stacking = stacking_flags(traced.applied)
    config = validated.with_flags(found.flag for found in stacking)
    config = config.with_flags(import_flags(inputs.matchup))
    config = config.with_flags(turn_order_flags(inputs.matchup, inputs.tags))
    hero = inputs.matchup.hero
    if parse_target(hero.name) is None and hero in inputs.cards:
        hero_flag = hero_legality_flag(inputs.cards.get(hero), fmt)
        if hero_flag is not None:
            config = config.with_flags([hero_flag])
    return ResolvedMatchup(config, stacking, traced.applied)


def open_flags(
    resolved: ResolvedMatchup, matchup: Matchup, pair_acks: Collection[RulePair]
) -> tuple[Flag, ...]:
    """Return the flags that block Ready after the acknowledgments.

    Errors, then warnings that are not acknowledged (by fingerprint; by pair for
    stacking; by ``fat_deck`` for the over-minimum warning). Stacking flags are
    read only from ``resolved.stacking``; the stacking flags in ``config.flags``
    are ignored here.
    """
    others = FlagSet(f for f in resolved.config.flags if f.code != STACKING)
    acked = set(matchup.acknowledged_fingerprints)
    if matchup.fat_deck:
        acked.update(f.fingerprint for f in others if f.code == MATCH_DECK_OVER)
    acknowledged_pairs = frozenset(pair_acks)
    stacking = tuple(
        found.flag
        for found in resolved.stacking
        if found.pair not in acknowledged_pairs
    )
    return others.blocking(acked) + stacking


def matchup_status(
    resolved: ResolvedMatchup, matchup: Matchup, pair_acks: Collection[RulePair]
) -> MatchupStatus:
    """Return Ready if no flag is open; the note never matters."""
    if open_flags(resolved, matchup, pair_acks):
        return MatchupStatus.NEEDS_ATTENTION
    return MatchupStatus.READY
