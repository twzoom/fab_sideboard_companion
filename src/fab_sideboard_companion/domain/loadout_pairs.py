"""Turn the difference of two loadouts into equipment swap lines.

Equipment and weapons enter a rule only as swaps (``domain/rule_pairs.py``), so
a loadout difference is expressible only when every removed item can be paired
with an added one. ``pair_loadouts`` pairs them deterministically and lists
what it can't pair (``unpaired``): filling an empty slot, emptying one, or a
hands setup that changes size. Positions don't count (a modular item moving
between zones is no difference), only which items are worn.

Pairing walks the removed items in key order and gives each the first added
item in key order that can take its place, same kind before modular crossings.
An added item pairs with one removed item only, since a line names one
``replaces``.
"""

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.rule_pairs import ItemKind, can_replace, item_kind
from fab_sideboard_companion.domain.rules import Line, Side

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.loadout import Loadout


@dataclass(frozen=True, slots=True)
class PairedLoadouts:
    """The swap lines of a loadout difference and the items left unpaired."""

    lines: tuple[Line, ...]
    unpaired: tuple[CardKey, ...]


def _candidates(
    removed: CardKey, added: Counter[CardKey], cards: CardDatabase
) -> list[CardKey]:
    """Return the added items that may replace ``removed``, best first."""
    old = cards.get(removed)
    kind = item_kind(old)
    fits = [
        key
        for key in sorted(added)
        if added[key] > 0 and can_replace(cards.get(key), old)
    ]
    return sorted(fits, key=lambda key: item_kind(cards.get(key)) is not kind)


def pair_loadouts(
    before: Loadout, after: Loadout, cards: CardDatabase
) -> PairedLoadouts:
    """Return the swap lines that turn ``before`` into ``after``.

    ``unpaired`` holds every item (removed or added) no pair covers; with any,
    the difference can't be written as a rule.
    """
    removed = Counter(before.items) - Counter(after.items)
    added = Counter(after.items) - Counter(before.items)
    owner: dict[CardKey, CardKey] = {}
    out: Counter[CardKey] = Counter()
    put: Counter[CardKey] = Counter()
    for key in sorted(removed):
        if item_kind(cards.get(key)) is ItemKind.DECK:
            continue
        for other in _candidates(key, added, cards):
            if owner.get(other, key) != key:
                continue
            n = min(removed[key], added[other])
            owner[other] = key
            removed[key] -= n
            added[other] -= n
            out[key] += n
            put[other] += n
            if not removed[key]:
                break
    lines = [Line.card(Side.REMOVE, key, n) for key, n in sorted(out.items())]
    lines += [Line.card(Side.ADD, key, n, owner[key]) for key, n in sorted(put.items())]
    unpaired = tuple(sorted((+removed + added).elements()))
    return PairedLoadouts(tuple(lines), unpaired)
