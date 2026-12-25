"""Decklist diff between two versions of a deck.

``diff(old, new)`` compares two ``DeckList``s key by key (``CardKey``: name plus
pitch, so the white and red versions of a name are separate cards). The result
is plain, immutable data that a sync review can show. Both lists must have the
same hero (a deck's hero never changes):

* ``DecklistDiff.changes``: one ``CardChange`` per key whose count changed in
  any zone, sorted by name, then pitch. Each holds a ``ZoneCount`` (before and
  after) for every zone the key is in, in either version, in ``DeckZone``
  order. That is the whole record; everything else is derived from it.

Derived per key (``CardChange``):

* **added**: absent from ``old`` (every zone) and present in ``new``.
* **cut**: present in ``old`` and absent from ``new``.
* **count changed**: present in both with a different total.
* **moves**: copies moved within a zone pair, ``main`` <-> ``side_cards`` (deck
  cards) and ``default_loadout`` <-> ``side_equipment`` (equipment and
  weapons). From A to B, ``min(decrease in A, increase in B)`` copies moved.
  ``demi_heroes`` has no partner.
* **residual**: the per-zone changes the moves do not explain. A count change
  shows there which zone gained or lost copies, and a key that changed zones
  outside a pair (e.g. ``main`` to ``default_loadout`` after a card-data
  reclassification) shows its zones' counts there: that is not a move.

So 3 main -> 1 main + 1 side is a move of 1 (main to side) plus a count change
3 -> 2 (residual: -1 in main), and 2 main -> 2 main + 1 side is only a count
change 2 -> 3 (residual: +1 in side). Added and cut keys never move.

The diff needs no card data, so this module imports nothing from ``store``.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.decklist import DeckZone

if TYPE_CHECKING:
    from collections import Counter

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.decklist import DeckList

ZONE_PAIRS: tuple[tuple[DeckZone, DeckZone], ...] = (
    (DeckZone.MAIN, DeckZone.SIDE_CARDS),
    (DeckZone.DEFAULT_LOADOUT, DeckZone.SIDE_EQUIPMENT),
)
"""Zones between which copies can move (main deck zone, sideboard zone)."""

ZONE_LABELS: dict[DeckZone, str] = {
    DeckZone.MAIN: "main",
    DeckZone.DEFAULT_LOADOUT: "main-deck equipment",
    DeckZone.SIDE_CARDS: "sideboard",
    DeckZone.SIDE_EQUIPMENT: "sideboard equipment",
    DeckZone.DEMI_HEROES: "Demi-Heroes",
}
"""How ``human_summary`` names each zone.

``default_loadout`` holds Fabrary's main-deck equipment (spares included), not
the derived default loadout (``derive_default``), hence its label.
"""


@dataclass(frozen=True, slots=True)
class ZoneCount:
    """Copies of one key in one zone, before and after (either may be 0)."""

    zone: DeckZone
    before: int
    after: int

    @property
    def delta(self) -> int:
        """Return ``after - before``."""
        return self.after - self.before


@dataclass(frozen=True, slots=True)
class Move:
    """``count`` copies of ``key`` moved from ``source`` to ``target``."""

    key: CardKey
    source: DeckZone
    target: DeckZone
    count: int


@dataclass(frozen=True, slots=True)
class CardChange:
    """How one key's copies changed (see the module docstring).

    ``zones`` holds every zone the key is in, in either version (unchanged
    zones too, so the totals add up), in ``DeckZone`` order.
    """

    key: CardKey
    zones: tuple[ZoneCount, ...]

    @property
    def before(self) -> int:
        """Return the copies in the old decklist (all zones)."""
        return sum(count.before for count in self.zones)

    @property
    def after(self) -> int:
        """Return the copies in the new decklist (all zones)."""
        return sum(count.after for count in self.zones)

    @property
    def is_added(self) -> bool:
        """Return whether the key is new to the decklist."""
        return self.before == 0

    @property
    def is_cut(self) -> bool:
        """Return whether the key left the decklist."""
        return self.after == 0

    @property
    def is_count_changed(self) -> bool:
        """Return whether the key is in both decklists with another total."""
        return self.before > 0 and self.after > 0 and self.before != self.after

    def _delta(self, zone: DeckZone) -> int:
        return sum(count.delta for count in self.zones if count.zone == zone)

    @property
    def moves(self) -> tuple[Move, ...]:
        """Return the copies moved within each zone pair (``ZONE_PAIRS`` order)."""
        moves: list[Move] = []
        for first, second in ZONE_PAIRS:
            first_delta, second_delta = self._delta(first), self._delta(second)
            if first_delta < 0 < second_delta:
                count = min(-first_delta, second_delta)
                moves.append(Move(self.key, first, second, count))
            elif second_delta < 0 < first_delta:
                count = min(-second_delta, first_delta)
                moves.append(Move(self.key, second, first, count))
        return tuple(moves)

    @property
    def residual(self) -> tuple[tuple[DeckZone, int], ...]:
        """Return ``(zone, delta)`` per zone for the changes moves don't explain.

        Nonzero deltas only, in ``DeckZone`` order; they add up to
        ``after - before``.
        """
        deltas = {count.zone: count.delta for count in self.zones}
        for move in self.moves:
            deltas[move.source] += move.count
            deltas[move.target] -= move.count
        return tuple((zone, delta) for zone, delta in deltas.items() if delta)


@dataclass(frozen=True, slots=True)
class DecklistDiff:
    """The differences between two decklists (see the module docstring).

    ``diff`` sorts ``changes`` by key (name, then pitch), each key once.
    """

    changes: tuple[CardChange, ...] = ()

    @property
    def is_empty(self) -> bool:
        """Return whether nothing changed (every zone the same)."""
        return not self.changes

    @property
    def added(self) -> tuple[CardChange, ...]:
        """Return the keys new to the decklist."""
        return tuple(change for change in self.changes if change.is_added)

    @property
    def cut(self) -> tuple[CardChange, ...]:
        """Return the keys that left the decklist."""
        return tuple(change for change in self.changes if change.is_cut)

    @property
    def count_changed(self) -> tuple[CardChange, ...]:
        """Return the keys in both decklists whose total changed."""
        return tuple(change for change in self.changes if change.is_count_changed)

    @property
    def moves(self) -> tuple[Move, ...]:
        """Return every move, by key, then ``ZONE_PAIRS`` order."""
        return tuple(move for change in self.changes for move in change.moves)

    def human_summary(self) -> tuple[str, ...]:
        """Return one plain-English line per change; ``()`` when empty.

        Groups, in order: added, cut, moved, count changes; keys sorted by name,
        then pitch. Zones are named by ``ZONE_LABELS``. Examples::

            Copper Cog (blue): added, 2 copies in main
            Singularity (red): cut, 3 copies: 2 from main, 1 from sideboard
            Ball Lightning (red): 1 copy moved from main to sideboard
            Ball Lightning (red): 2 copies, was 3; -1 in main
        """
        lines: list[str] = []
        lines.extend(
            f"{change.key}: added, {_spread(change, 'in')}" for change in self.added
        )
        lines.extend(
            f"{change.key}: cut, {_spread(change, 'from')}" for change in self.cut
        )
        lines.extend(
            f"{move.key}: {_copies(move.count)} moved from "
            f"{ZONE_LABELS[move.source]} to {ZONE_LABELS[move.target]}"
            for move in self.moves
        )
        lines.extend(
            f"{change.key}: {_copies(change.after)}, was {change.before}; "
            f"{_residual(change)}"
            for change in self.count_changed
        )
        return tuple(lines)


def _copies(count: int) -> str:
    return f"{count} copy" if count == 1 else f"{count} copies"


def _spread(change: CardChange, preposition: str) -> str:
    """Return ``"2 copies in main"`` or ``"3 copies: 2 in main, 1 in sideboard"``.

    Uses the new counts for an added key and the old ones for a cut key.
    """
    counts = [
        (count.zone, count.after if change.is_added else count.before)
        for count in change.zones
    ]
    total = sum(n for _, n in counts)
    if len(counts) == 1:
        return f"{_copies(total)} {preposition} {ZONE_LABELS[counts[0][0]]}"
    parts = ", ".join(f"{n} {preposition} {ZONE_LABELS[zone]}" for zone, n in counts)
    return f"{_copies(total)}: {parts}"


def _residual(change: CardChange) -> str:
    return ", ".join(
        f"{delta:+d} in {ZONE_LABELS[zone]}" for zone, delta in change.residual
    )


def _zones(deck: DeckList) -> dict[DeckZone, Counter[CardKey]]:
    return {
        DeckZone.MAIN: deck.main,
        DeckZone.DEFAULT_LOADOUT: deck.default_loadout,
        DeckZone.SIDE_CARDS: deck.side_cards,
        DeckZone.SIDE_EQUIPMENT: deck.side_equipment,
        DeckZone.DEMI_HEROES: deck.demi_heroes,
    }


def diff(old: DeckList, new: DeckList) -> DecklistDiff:
    """Return what changed from ``old`` to ``new`` (deterministic).

    Card data is not needed: both decklists were classified when built. A key
    is compared across all five zones; see the module docstring for how the
    changes are read.

    Raises:
        ValueError: the decklists have different heroes.

    """
    if old.hero != new.hero:
        msg = f"Can't compare decklists of different heroes: {old.hero}, {new.hero}"
        raise ValueError(msg)
    before, after = _zones(old), _zones(new)
    keys = sorted(
        {key for zones in (before, after) for c in zones.values() for key in c}
    )
    changes: list[CardChange] = []
    for key in keys:
        counts = tuple(
            ZoneCount(zone, before[zone][key], after[zone][key])
            for zone in DeckZone
            if before[zone][key] or after[zone][key]
        )
        if any(count.delta for count in counts):
            changes.append(CardChange(key, counts))
    return DecklistDiff(changes=tuple(changes))
