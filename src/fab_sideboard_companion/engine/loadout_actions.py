"""Loadout actions: ``apply_zone_change``, ``apply_hands_change``, ``apply_modular_change``.

Each action states a result and is checked before it is applied, all or
nothing. An item is available when the decklist's equipment pool
(``default_loadout`` plus ``side_equipment``) holds a copy the rest of the
loadout does not use; the slot being replaced does not count as used. The
candidate loadout is then checked with ``loadout.validate`` (card data and the
hero's slots), so whatever ``validate`` accepts applies and nothing stricter is
checked. A refused action leaves the loadout as it was and adds one
``action.not_fully_applied`` Error flag naming the reason. An action whose
result already holds (an empty zone emptied again, the same hands setup, a
modular item worn at least as often as asked) is a no-op without a flag; a
name that is not in the decklist at all is an error. A zone change is never
refused for a worn modular item: it moves or drops (``MODULAR_DROPPED``).
"""

from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import FlagLevel
from fab_sideboard_companion.domain.flags import Flag
from fab_sideboard_companion.domain.loadout import (
    MODULAR_SUBJECT,
    assign_modular,
    validate,
)
from fab_sideboard_companion.engine.actions import NOT_FULLY_APPLIED

MODULAR_DROPPED = "loadout.modular_dropped"
"""Warning code: a zone change left a worn modular item without a free zone."""

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.loadout import Loadout
    from fab_sideboard_companion.domain.rules import (
        HandsChange,
        ModularChange,
        ZoneChange,
    )
    from fab_sideboard_companion.engine.config import ActionContext, Configuration


def _refuse(
    config: Configuration, ctx: ActionContext, kind: str, reason: str
) -> Configuration:
    flag = Flag.create(
        FlagLevel.ERROR,
        NOT_FULLY_APPLIED,
        f"{ctx.source} could not be applied: {reason}",
        ctx.source,
        condition={"rule": ctx.rule_id, "action": kind, "reason": reason},
    )
    return config.with_flags([flag])


def _unavailable(
    wanted: Iterable[CardKey], rest: Loadout, ctx: ActionContext
) -> str | None:
    """Return why ``wanted`` can't be equipped beside ``rest``, or ``None``."""
    pool = ctx.decklist.default_loadout + ctx.decklist.side_equipment
    used = Counter(rest.items)
    for key, count in sorted(Counter(wanted).items()):
        if pool[key] == 0:
            return f"{key} is not in the decklist's equipment"
        if pool[key] - used[key] < count:
            return f"no free copy of {key}"
    return None


def _invalid(candidate: Loadout, ctx: ActionContext) -> str | None:
    """Return the reasons ``validate`` refuses ``candidate``, or ``None``."""
    flags = validate(candidate, ctx.cards, ctx.decklist.hero)
    return "; ".join(flag.message for flag in flags) if flags else None


def apply_zone_change(
    config: Configuration, action: ZoneChange, ctx: ActionContext
) -> Configuration:
    """Equip the item in the zone, or empty the zone (``item=None``).

    Refused: an item that is not in the decklist or has no free copy, a
    zone-less modular item (use ``ModularChange``), and an item the zone
    doesn't take. A zone change states a result and worn modular items only
    take the zones left (owner decision 2026-11-20): filling a zone a worn
    modular item sits in moves it to another free zone, or, when none is
    free, drops the copies ``assign_modular`` leaves ``unplaced`` (the last
    in sorted key order, so a hero-protected modular item can drop while an
    unprotected one stays) with one ``MODULAR_DROPPED`` Warning flag.
    """
    loadout = config.loadout
    key = action.item
    if key is None:
        return config.with_loadout(loadout.with_zone(action.zone, None))
    if loadout.zone(action.zone) == key:
        return config
    rest = loadout.with_zone(action.zone, None)
    reason = _unavailable([key], rest, ctx)
    if reason is None:
        card = ctx.cards.get(key)
        if card.equip_zone is None and card.hand_use is None:
            reason = f"{key} is modular equipment: use a modular change"
    candidate = rest.with_zone(action.zone, key)
    unplaced = assign_modular(candidate).unplaced
    if assign_modular(loadout).unplaced:
        unplaced = ()  # already overflowing: not this change's doing; validate decides
    if unplaced:
        candidate = replace(
            candidate,
            modular=candidate.modular[: len(candidate.modular) - len(unplaced)],
        )
    if reason is None:
        reason = _invalid(candidate, ctx)
    if reason is not None:
        return _refuse(config, ctx, action.kind, reason)
    result = config.with_loadout(candidate)
    if not unplaced:
        return result
    names = ", ".join(map(str, unplaced))
    flag = Flag.create(
        FlagLevel.WARNING,
        MODULAR_DROPPED,
        f"{ctx.source}: {names} dropped out of the loadout, no free zone "
        f"left after filling {action.zone.value}",
        MODULAR_SUBJECT,
        condition={
            "rule": ctx.rule_id,
            "zone": action.zone.value,
            "dropped": list(unplaced),
        },
    )
    return result.with_flags([flag])


def apply_hands_change(
    config: Configuration, action: HandsChange, ctx: ActionContext
) -> Configuration:
    """Set the full hands setup to the action's items (empty: no hand items).

    Checked with ``loadout.validate`` for the hero's hand slots and card data;
    an item missing from the decklist or without a free copy is refused too.
    """
    loadout = config.loadout
    if action.items == loadout.hands:
        return config
    rest = replace(loadout, hands=())
    candidate = replace(loadout, hands=action.items)
    reason = _unavailable(action.items, rest, ctx) or _invalid(candidate, ctx)
    if reason is not None:
        return _refuse(config, ctx, action.kind, reason)
    return config.with_loadout(candidate)


def _not_modular(key: CardKey, ctx: ActionContext) -> str | None:
    """Return why ``key`` can't be a modular change target, or ``None``."""
    pool = ctx.decklist.default_loadout + ctx.decklist.side_equipment
    if pool[key] == 0:
        return f"{key} is not in the decklist's equipment"
    card = ctx.cards.get(key)
    if card.equip_zone is not None or card.hand_use is not None:
        return f"{key} is not zone-less modular equipment"
    return None


def apply_modular_change(
    config: Configuration, action: ModularChange, ctx: ActionContext
) -> Configuration:
    """Wear ``count`` copies of a zone-less modular item, or take ``count`` out.

    Wear means at least ``count`` copies in ``Loadout.modular``: with that many
    worn it is a no-op, otherwise the missing copies go on where
    ``assign_modular`` puts them, each needing a free copy in the decklist's
    equipment and a free zone, else the whole wear is refused. Remove takes out
    exactly ``count`` worn copies, or is refused when fewer are worn.
    """
    loadout = config.loadout
    key = action.item
    reason = _not_modular(key, ctx)
    if reason is not None:
        return _refuse(config, ctx, action.kind, reason)
    worn = loadout.modular.count(key)
    if not action.wear:
        if worn < action.count:
            reason = f"only {worn} of {key} worn, {action.count} to remove"
            return _refuse(config, ctx, action.kind, reason)
        others = tuple(k for k in loadout.modular if k != key)
        kept = (key,) * (worn - action.count)
        return config.with_loadout(replace(loadout, modular=(*others, *kept)))
    if worn >= action.count:
        return config
    missing = (key,) * (action.count - worn)
    candidate = replace(loadout, modular=(*loadout.modular, *missing))
    reason = _unavailable(missing, loadout, ctx) or _invalid(candidate, ctx)
    if reason is not None:
        return _refuse(config, ctx, action.kind, reason)
    return config.with_loadout(candidate)
