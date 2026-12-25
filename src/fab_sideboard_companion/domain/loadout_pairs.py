"""Turn the difference of two loadouts into equipment swap lines.

Equipment and weapons enter a rule only as swaps (``domain/rule_pairs.py``), so
a loadout difference is expressible only when every removed item can be paired
with an added one. ``pair_loadouts`` pairs them deterministically and lists
what it can't pair (``unpaired``): filling an empty slot, emptying one, or a
hands setup that changes size. Positions don't count (a modular item moving
between zones is no difference), only which items are worn.

Pairing runs in three passes: items of the same fixed kind (a zone piece, a
hand item, a weapon), then a modular item with a zone piece, then modular items
with each other. What only one kind of item can replace is so never left over
because a modular item took its partner. Each pass walks the removed items in
key order and gives each an added item with as many copies, else the first in
key order. An added item pairs with one removed item only, since a
line names one ``replaces``.
"""

from collections import Counter
from dataclasses import dataclass
from itertools import product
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


_PASSES = (0, 1, 2)
"""How many modular items a pair of the pass has: fixed kinds first."""


def _candidates(
    removed: tuple[CardKey, int],
    added: Counter[CardKey],
    cards: CardDatabase,
    modular: int,
) -> list[CardKey]:
    """Return the added items that may replace ``removed`` in a pass, best first.

    ``removed`` is the item and its copies, ``modular`` the number of modular
    items a pair of the pass has.
    """
    item, copies = removed
    old = cards.get(item)
    fits = [
        key
        for key in sorted(added)
        if added[key] > 0
        and can_replace(cards.get(key), old)
        and [item_kind(cards.get(key)), item_kind(old)].count(ItemKind.MODULAR)
        == modular
    ]
    return sorted(fits, key=lambda key: added[key] != copies)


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
    for modular, key in product(_PASSES, sorted(removed)):
        for other in _candidates((key, removed[key]), added, cards, modular):
            if not removed[key]:
                break
            if owner.get(other, key) != key:
                continue
            n = min(removed[key], added[other])
            owner[other] = key
            removed[key] -= n
            added[other] -= n
            out[key] += n
            put[other] += n
    lines = [Line.card(Side.REMOVE, key, n) for key, n in sorted(out.items())]
    lines += [Line.card(Side.ADD, key, n, owner[key]) for key, n in sorted(put.items())]
    unpaired = tuple(sorted((+removed + added).elements()))
    return PairedLoadouts(tuple(lines), unpaired)
