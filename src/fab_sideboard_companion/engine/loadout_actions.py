"""Equipment swaps: ``apply_swaps`` puts added items where removed ones sit.

A swap is one removed equipment or weapon line and the lines that replace it
(``domain/rule_pairs.py``). It is checked before it is applied, all or nothing.
The removed copies must be worn (a zone slot, the hands or the modular
items). Each added item is available when the decklist's equipment pool
(``default_loadout`` plus ``side_equipment``) holds a copy the rest of the
loadout does not use; the removed copies do not count as used. The candidate
loadout is then checked with ``loadout.validate`` (card data and the hero's
slots), so whatever ``validate`` accepts applies and nothing stricter is
checked. A refused swap leaves the loadout as it was and adds one
``action.not_fully_applied`` Error flag naming the reason.

The swaps of one rule apply one after the other. When one is refused, they are
tried all at once: a swap may only fit together with a later one (a two-handed
weapon and the off-hand it pushes out). If that end state is refused too, the
swaps that fit on their own stay applied and the others are flagged.

An added item goes where its kind goes: a zone item into its zone, a hand item
or weapon into the hands, a modular item into the modular items, with the
zone of the removed piece preferred. A zone item filling a zone a worn modular
item sits in moves that item to another free zone, or, when none is free,
drops the copies ``assign_modular`` leaves ``unplaced`` (the last in sorted
key order) with one ``MODULAR_DROPPED`` Warning flag.
"""

from collections import Counter
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import EquipZone, FlagLevel
from fab_sideboard_companion.domain.flags import Flag
from fab_sideboard_companion.domain.loadout import (
    MODULAR_SUBJECT,
    Loadout,
    assign_modular,
    sorted_zones,
    validate,
)
from fab_sideboard_companion.domain.rule_pairs import ItemKind, item_kind
from fab_sideboard_companion.engine.actions import NOT_FULLY_APPLIED

MODULAR_DROPPED = "loadout.modular_dropped"
"""Warning code: a swap left a worn modular item without a free zone."""

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.rule_pairs import Swap
    from fab_sideboard_companion.engine.config import ActionContext, Configuration


def refuse(
    config: Configuration, ctx: ActionContext, key: CardKey, reason: str
) -> Configuration:
    """Return ``config`` with one Error flag: the swap of ``key`` was refused."""
    flag = Flag.create(
        FlagLevel.ERROR,
        NOT_FULLY_APPLIED,
        f"{ctx.source} could not be applied: {reason}",
        ctx.source,
        condition={"rule": ctx.rule_id, "swap": key, "reason": reason},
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


def _take_out(loadout: Loadout, key: CardKey, count: int) -> Loadout | None:
    """Return ``loadout`` without ``count`` worn copies of ``key``, if that many."""
    worn = Counter(loadout.items)[key]
    if worn < count:
        return None
    left = count
    for zone, held in loadout.zones.items():
        if held == key and left:
            loadout = loadout.with_zone(zone, None)
            left -= 1
    hands = list(loadout.hands)
    modular = list(loadout.modular)
    for pool in (hands, modular):
        while left and key in pool:
            pool.remove(key)
            left -= 1
    return replace(loadout, hands=tuple(hands), modular=tuple(modular))


def _put_in(
    loadout: Loadout, adds: list[CardKey], zone: EquipZone | None, ctx: ActionContext
) -> Loadout | str:
    """Return ``loadout`` with ``adds`` placed by kind, or the reason it can't be."""
    hands = list(loadout.hands)
    modular = list(loadout.modular)
    preferred = dict(loadout.preferred)
    for key in adds:
        card = ctx.cards.get(key)
        kind = item_kind(card)
        if kind is ItemKind.ZONE and card.equip_zone is not None:
            if loadout.zone(card.equip_zone) is not None:
                return f"{card.equip_zone.value} already holds an item"
            loadout = loadout.with_zone(card.equip_zone, key)
        elif kind is ItemKind.MODULAR:
            modular.append(key)
            if zone is not None and zone not in loadout.zones:
                preferred[zone] = key
        else:
            hands.append(key)
    return replace(
        loadout,
        hands=tuple(hands),
        modular=tuple(modular),
        preferred=sorted_zones(preferred.items()),
    )


def _removed_zone(loadout: Loadout, key: CardKey) -> EquipZone | None:
    return next((zone for zone, held in loadout.zones.items() if held == key), None)


def _dropped_flag(
    ctx: ActionContext, unplaced: tuple[CardKey, ...], zone: EquipZone | None
) -> Flag:
    names = ", ".join(map(str, unplaced))
    return Flag.create(
        FlagLevel.WARNING,
        MODULAR_DROPPED,
        f"{ctx.source}: {names} dropped out of the loadout, no free zone left",
        MODULAR_SUBJECT,
        condition={
            "rule": ctx.rule_id,
            "zone": None if zone is None else zone.value,
            "dropped": list(unplaced),
        },
    )


@dataclass(frozen=True, slots=True)
class _Refused:
    """Why swaps don't apply: the removed item of the one at fault and the reason."""

    key: CardKey
    reason: str


def _swapped(
    loadout: Loadout, swaps: Sequence[Swap], ctx: ActionContext
) -> tuple[Loadout, tuple[Flag, ...]] | _Refused:
    """Return ``loadout`` after all of ``swaps`` at once, with its flags.

    Every removed item goes out before the first added one goes in.
    """
    rest = loadout
    for swap in swaps:
        taken = _take_out(rest, swap.key, swap.removed.count)
        if taken is None:
            worn = Counter(loadout.items)[swap.key]
            reason = f"only {worn} of {swap.key} worn, {swap.removed.count} to replace"
            return _Refused(swap.key, reason)
        rest = taken
    adds = {
        swap.key: [k for a in swap.added if (k := a.key) for _ in range(a.count)]
        for swap in swaps
    }
    first = swaps[0].key
    reason = _unavailable((k for keys in adds.values() for k in keys), rest, ctx)
    if reason is not None:
        return _Refused(first, reason)
    placed = rest
    for key, keys in adds.items():
        put = _put_in(placed, keys, _removed_zone(loadout, key), ctx)
        if isinstance(put, str):
            return _Refused(key, put)
        placed = put
    unplaced = assign_modular(placed).unplaced
    if assign_modular(loadout).unplaced:
        unplaced = ()  # already overflowing: not this swap's doing
    if unplaced:
        kept = len(placed.modular) - len(unplaced)
        placed = replace(placed, modular=placed.modular[:kept])
    invalid = _invalid(placed, ctx)
    if invalid is not None:
        return _Refused(first, invalid)
    zone = _removed_zone(loadout, first)
    return placed, (_dropped_flag(ctx, unplaced, zone),) if unplaced else ()


def apply_swap(config: Configuration, swap: Swap, ctx: ActionContext) -> Configuration:
    """Apply one swap (``apply_swaps``)."""
    return apply_swaps(config, [swap], ctx)


def apply_swaps(
    config: Configuration, swaps: Sequence[Swap], ctx: ActionContext
) -> Configuration:
    """Take each swap's removed item out and put its added items in its place.

    A swap is refused (one Error flag, loadout unchanged): too few copies worn,
    an added item that is not in the decklist's equipment or has no free copy,
    an occupied zone, or a candidate loadout ``validate`` refuses. With a
    refused one, all swaps are tried at once first (see the module docstring).
    """
    result = config
    refused = False
    for swap in swaps:
        found = _swapped(result.loadout, [swap], ctx)
        if isinstance(found, _Refused):
            refused = True
            result = refuse(result, ctx, found.key, found.reason)
        else:
            result = result.with_loadout(found[0]).with_flags(found[1])
    if refused and len(swaps) > 1:
        together = _swapped(config.loadout, swaps, ctx)
        if not isinstance(together, _Refused):
            return config.with_loadout(together[0]).with_flags(together[1])
    return result
