"""Matchup validation: resolution step 5's checks on a resolved configuration.

``validate_matchup`` attaches the flags of every check to a configuration; the
helpers are public so each check is testable alone. Flag codes (all under
``matchup.``, conditions hold counts and keys only, never messages):

* ``MATCH_DECK_TOO_SMALL`` (error): fewer cards than the format's minimum.
* ``MATCH_DECK_OVER`` (warning): CC over the minimum (a fat-deck matchup
  acknowledges it at status time; it is always raised here).
* ``MATCH_DECK_NOT_EXACT`` (error): a format with an exact size (SAGE) and any
  other count.
* ``OVER_DECKLIST`` (error): a match-deck card or loadout item with more copies
  than the decklist holds.
* ``PITCH_SHIFT`` (warning): the match deck's count of an enabled color differs
  from the default configuration's by at least that color's threshold
  (``domain.pitch_warning``); one flag for all triggering colors.

The deck-level checks it reuses (``formats.validate``) keep their own codes:
``deck.too_many_copies``, ``deck.too_many_restricted``,
``deck.card_not_legal``, ``deck.card_banned`` and
``deck.cards_unreleased`` (subject ``"match deck"``). Loadout errors and
empty-slot warnings come from ``domain.loadout``.

``hero_legality_flag`` (``MATCHUP_HERO_NOT_LEGAL``, error) checks the opponent
hero, not the configuration: ``engine.matchup.resolve_matchup`` attaches it.
"""

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import FlagLevel, Pitch
from fab_sideboard_companion.domain.flags import Flag, FlagSet
from fab_sideboard_companion.domain.loadout import (
    EMPTY_SLOT,
    SPARE_MODULAR,
    UNUSED_QUIVER,
    empty_slot_flags,
    validate,
)
from fab_sideboard_companion.domain.pitch_warning import DEFAULT_PITCH_WARNING
from fab_sideboard_companion.engine.config import Configuration
from fab_sideboard_companion.formats.rules import rules_for
from fab_sideboard_companion.formats.validate import (
    CARD_BANNED,
    CARD_NOT_LEGAL,
    HERO_BANNED,
    HERO_NOT_LEGAL,
    TOO_MANY_RESTRICTED,
    copy_limit_flag,
    legality_flags,
    restricted_flags,
    unreleased_flag,
)

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Mapping

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card, CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.enums import Format
    from fab_sideboard_companion.domain.pitch_warning import (
        ColorWarning,
        PitchWarningSettings,
    )
    from fab_sideboard_companion.formats.rules import FormatRules

MATCH_DECK_TOO_SMALL = "matchup.match_deck_too_small"
MATCH_DECK_OVER = "matchup.match_deck_over"
MATCH_DECK_NOT_EXACT = "matchup.match_deck_not_exact"
OVER_DECKLIST = "matchup.over_decklist"
PITCH_SHIFT = "matchup.pitch_shift"
MATCHUP_HERO_NOT_LEGAL = "matchup.hero_not_legal"

LEGALITY_CODES = frozenset(
    {
        HERO_NOT_LEGAL,
        HERO_BANNED,
        CARD_NOT_LEGAL,
        CARD_BANNED,
        TOO_MANY_RESTRICTED,
        MATCHUP_HERO_NOT_LEGAL,
    }
)
"""Error codes that depend on the legality lists of the card data.

Bans, restrictions and Living Legend moves change them without any change to a
deck or a plan.
"""

MATCH_DECK_SUBJECT = "match deck"
PITCH_SUBJECT = "pitch curve"

_START_LOADOUT_WARNINGS = frozenset({EMPTY_SLOT, UNUSED_QUIVER, SPARE_MODULAR})
"""Start-configuration warnings computed for the main-equipment pool."""


def _size_flag(
    level: FlagLevel, code: str, count: int, limit: int, message: str
) -> Flag:
    return Flag.create(
        level,
        code,
        message,
        MATCH_DECK_SUBJECT,
        condition={"count": count, "limit": limit},
    )


def match_deck_size_flags(count: int, rules: FormatRules) -> list[Flag]:
    """Check the match-deck size (``count`` cards) against ``rules``.

    Formats with an exact size (SAGE): any other count is a
    ``MATCH_DECK_NOT_EXACT`` error (owner decision). Others (CC):
    under the minimum is a ``MATCH_DECK_TOO_SMALL`` error, over it a
    ``MATCH_DECK_OVER`` warning. The condition is the count and the limit.
    """
    exact = rules.exact_match_deck
    if exact is not None:
        if count == exact:
            return []
        return [
            _size_flag(
                FlagLevel.ERROR,
                MATCH_DECK_NOT_EXACT,
                count,
                exact,
                f"Match deck has {count} cards, exactly {exact} required",
            )
        ]
    minimum = rules.min_match_deck
    if count < minimum:
        return [
            _size_flag(
                FlagLevel.ERROR,
                MATCH_DECK_TOO_SMALL,
                count,
                minimum,
                f"Match deck has {count} cards, at least {minimum} required",
            )
        ]
    if count > minimum:
        return [
            _size_flag(
                FlagLevel.WARNING,
                MATCH_DECK_OVER,
                count,
                minimum,
                f"Match deck has {count} cards, over {minimum} (a fat-deck matchup)",
            )
        ]
    return []


def pitch_curve(match_deck: Mapping[CardKey, int]) -> dict[Pitch, int]:
    """Return the number of match-deck cards per pitch group (white included)."""
    curve: Counter[Pitch] = Counter()
    for key, count in match_deck.items():
        curve[key.pitch] += count
    return dict(curve)


def _triggers(change: int, color: ColorWarning | None) -> bool:
    return color is not None and color.enabled and abs(change) >= color.threshold


def pitch_shift_flag(
    before: Mapping[Pitch, int],
    after: Mapping[Pitch, int],
    settings: PitchWarningSettings,
) -> Flag | None:
    """Return a ``PITCH_SHIFT`` warning if an enabled color's count changed enough.

    A color triggers when its count differs, up or down, by at least its
    threshold; white and purple never do, and with ``settings.enabled`` false
    nothing does. One warning lists every triggering color in pitch order. The
    condition holds only those colors' counts per pitch value, so an
    acknowledgment lasts until a triggering count changes or another color
    starts or stops triggering.
    """
    if not settings.enabled:
        return None
    colors = [
        p
        for p in Pitch
        if _triggers(after.get(p, 0) - before.get(p, 0), settings.for_pitch(p))
    ]
    if not colors:
        return None
    changes = "; ".join(
        f"{p.name.lower()} {before.get(p, 0)} before, {after.get(p, 0)} now"
        for p in colors
    )
    return Flag.create(
        FlagLevel.WARNING,
        PITCH_SHIFT,
        f"Pitch counts changed: {changes}",
        PITCH_SUBJECT,
        condition={
            "before": {int(p): before.get(p, 0) for p in colors},
            "after": {int(p): after.get(p, 0) for p in colors},
        },
    )


def hero_legality_reason(card: Card, fmt: Format) -> str | None:
    """Return why the hero ``card`` can't be played in ``fmt``, or None.

    ``"not legal in CC"`` (with ``" (Living Legend)"`` for a Living Legend) or
    ``"banned in SAGE"``; benched Silver Age heroes count as banned.
    """
    if not card.legality.get(fmt, False):
        why = " (Living Legend)" if card.living_legend else ""
        return f"not legal in {fmt.value}{why}"
    if card.banned.get(fmt, False):
        return f"banned in {fmt.value}"
    return None


def hero_legality_flag(card: Card, fmt: Format) -> Flag | None:
    """Return an error if the opponent hero ``card`` is not legal or is banned.

    The message ends in ``hero_legality_reason``'s text; the subject is the
    card key.
    """
    reason = hero_legality_reason(card, fmt)
    if reason is None:
        return None
    return Flag.create(
        FlagLevel.ERROR,
        MATCHUP_HERO_NOT_LEGAL,
        f"Opponent hero {card.key.name} is {reason}",
        str(card.key),
        condition={
            "hero": card.key,
            "format": fmt,
            "reason": "banned" if card.legality.get(fmt, False) else "not legal",
        },
    )


@dataclass(frozen=True, slots=True)
class ValidationInputs:
    """The read-only inputs of ``validate_matchup``.

    ``today`` is the system date (callers pass it; tests pass a fixed one).
    """

    decklist: DeckList
    cards: CardDatabase
    fmt: Format
    today: dt.date
    pitch_warning: PitchWarningSettings = DEFAULT_PITCH_WARNING


def _over_decklist_flags(
    counts: Mapping[CardKey, int], held: Mapping[CardKey, int]
) -> list[Flag]:
    return [
        Flag.create(
            FlagLevel.ERROR,
            OVER_DECKLIST,
            f"{count} of {key} used, the decklist has {held.get(key, 0)}",
            str(key),
            condition={"card": key, "count": count, "max": held.get(key, 0)},
        )
        for key, count in sorted(counts.items())
        if count > held.get(key, 0)
    ]


def _per_card_flags(
    counts: Mapping[CardKey, int], inputs: ValidationInputs, rules: FormatRules
) -> tuple[dict[CardKey, Card], list[Flag]]:
    cards: dict[CardKey, Card] = {}
    flags: list[Flag] = []
    for key, count in sorted(counts.items()):
        card = inputs.cards.get(key)
        cards[key] = card
        limit_flag = copy_limit_flag(card, count, rules)
        if limit_flag is not None:
            flags.append(limit_flag)
        flags += legality_flags(card, inputs.fmt)
    return cards, flags


def validate_matchup(
    config: Configuration, default: Configuration, inputs: ValidationInputs
) -> Configuration:
    """Return ``config`` with the flags of every matchup check attached.

    ``default`` is the default configuration, the "before" of the pitch curve.
    Checks: match-deck size, copy limits, restricted cards (match deck and
    loadout items counted together), counts above the decklist
    (``OVER_DECKLIST``: deck cards against ``main + side_cards``, loadout items
    against ``default_loadout + side_equipment``), the loadout
    (``loadout.validate`` errors; ``empty_slot_flags`` with the pool of default
    loadout plus ``side_equipment``), legality and bans, unreleased cards
    (subject ``"match deck"``) and the pitch counts
    (``inputs.pitch_warning``). Copy limit, restricted,
    legality and unreleased checks cover the match-deck cards and the loadout items, not the
    hero. The start configuration's empty-slot, unused-quiver and
    spare-modular warnings (main-equipment pool) are replaced, never kept
    beside the new ones; ``loadout.choice_dropped`` and the rest stay.

    Raises:
        UnknownCardError: for a card that is not in ``inputs.cards``.

    """
    decklist = inputs.decklist
    rules = rules_for(inputs.fmt)
    match_deck = config.match_deck
    items = Counter(config.loadout.items)
    pool = decklist.default_loadout + decklist.side_equipment
    flags = match_deck_size_flags(config.match_deck_count, rules)
    flags += _over_decklist_flags(match_deck, decklist.main + decklist.side_cards)
    flags += _over_decklist_flags(items, pool)
    deck_cards, deck_flags = _per_card_flags(match_deck, inputs, rules)
    item_cards, item_flags = _per_card_flags(items, inputs, rules)
    flags += deck_flags + item_flags
    flags += restricted_flags(
        Counter(match_deck) + items, deck_cards | item_cards, inputs.fmt
    )
    flags += validate(config.loadout, inputs.cards, decklist.hero)
    flags += empty_slot_flags(config.loadout, pool, inputs.cards, decklist.hero)
    unreleased = unreleased_flag(
        (deck_cards | item_cards).values(), inputs.today, MATCH_DECK_SUBJECT
    )
    if unreleased is not None:
        flags.append(unreleased)
    shift = pitch_shift_flag(
        pitch_curve(default.match_deck),
        pitch_curve(match_deck),
        inputs.pitch_warning,
    )
    if shift is not None:
        flags.append(shift)
    kept = FlagSet(f for f in config.flags if f.code not in _START_LOADOUT_WARNINGS)
    return Configuration(match_deck, config.loadout, kept | FlagSet(flags))
