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
modular item not worn removed) is a no-op without a flag; a name that is not in
the decklist at all is an error.
"""

from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import FlagLevel
from fab_sideboard_companion.domain.flags import Flag
from fab_sideboard_companion.domain.loadout import validate
from fab_sideboard_companion.engine.actions import NOT_FULLY_APPLIED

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


def _without(keys: tuple[CardKey, ...], key: CardKey) -> tuple[CardKey, ...]:
    rest = list(keys)
    if key in rest:
        rest.remove(key)
    return tuple(rest)


def apply_zone_change(
    config: Configuration, action: ZoneChange, ctx: ActionContext
) -> Configuration:
    """Equip the item in the zone, or empty the zone (``item=None``).

    An item worn elsewhere in the loadout moves. Refused: an item that is not
    in the decklist or has no free copy, a zone-less modular item (use
    ``ModularChange``), an item the zone doesn't take, and a change that
    leaves a worn modular item without a free zone.
    """
    loadout = config.loadout
    key = action.item
    if key is None:
        return config.with_loadout(loadout.with_zone(action.zone, None))
    if loadout.zone(action.zone) == key:
        return config
    rest = replace(
        loadout.with_zone(action.zone, None), modular=_without(loadout.modular, key)
    )
    reason = _unavailable([key], rest, ctx)
    if reason is None:
        card = ctx.cards.get(key)
        if card.equip_zone is None and card.hand_use is None:
            reason = f"{key} is modular equipment: use a modular change"
    if reason is None:
        reason = _invalid(rest.with_zone(action.zone, key), ctx)
    if reason is not None:
        return _refuse(config, ctx, action.kind, reason)
    return config.with_loadout(rest.with_zone(action.zone, key))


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


def apply_modular_change(
    config: Configuration, action: ModularChange, ctx: ActionContext
) -> Configuration:
    """Wear a zone-less modular item in a free zone, or take it out.

    Wearing places the item where ``assign_modular`` puts it; no free zone
    refuses the change. Removing takes out every copy worn.
    """
    loadout = config.loadout
    key = action.item
    pool = ctx.decklist.default_loadout + ctx.decklist.side_equipment
    if pool[key] == 0:
        return _refuse(
            config, ctx, action.kind, f"{key} is not in the decklist's equipment"
        )
    if not action.wear:
        kept = tuple(k for k in loadout.modular if k != key)
        return config.with_loadout(replace(loadout, modular=kept))
    card = ctx.cards.get(key)
    if card.equip_zone is not None or card.hand_use is not None:
        return _refuse(
            config, ctx, action.kind, f"{key} is not zone-less modular equipment"
        )
    if key in loadout.modular:
        return config
    candidate = replace(loadout, modular=(*loadout.modular, key))
    reason = _unavailable([key], loadout, ctx) or _invalid(candidate, ctx)
    if reason is not None:
        return _refuse(config, ctx, action.kind, reason)
    return config.with_loadout(candidate)
