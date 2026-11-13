"""Decklist diff between two versions of a deck (interim sync review, M1-M4).

``diff(old, new)`` compares two ``DeckList``s key by key (``CardKey``: name plus
pitch, so the white and red versions of a name are separate cards). The result
is plain, immutable data that a sync review can show and M5's change log can
record:

* ``DecklistDiff.hero_changed``: ``(old hero, new hero)``, or ``None``.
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

The dataclasses are frozen without ``slots`` (see ``DeckList``'s docstring).
"""

from dataclasses import dataclass
from itertools import pairwise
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

_ZONE_ORDER: dict[DeckZone, int] = {zone: index for index, zone in enumerate(DeckZone)}


@dataclass(frozen=True)
class ZoneCount:
    """Copies of one key in one zone, before and after (either may be 0)."""

    zone: DeckZone
    before: int
    after: int

    def __post_init__(self) -> None:
        """Reject a zone that is not a ``DeckZone`` and negative counts."""
        if not isinstance(self.zone, DeckZone):
            msg = f"ZoneCount zone must be a DeckZone, got {self.zone!r}"
            raise TypeError(msg)
        if self.before < 0 or self.after < 0:
            msg = f"ZoneCount counts must not be negative, got {self!r}"
            raise ValueError(msg)

    @property
    def delta(self) -> int:
        """Return ``after - before``."""
        return self.after - self.before


@dataclass(frozen=True)
class Move:
    """``count`` copies of ``key`` moved from ``source`` to ``target``."""

    key: CardKey
    source: DeckZone
    target: DeckZone
    count: int

    def __post_init__(self) -> None:
        """Reject a count below 1 and zones that are not a ``ZONE_PAIRS`` pair."""
        if self.count < 1:
            msg = f"Move count must be at least 1, got {self.count}"
            raise ValueError(msg)
        pair = (self.source, self.target)
        if pair not in ZONE_PAIRS and pair[::-1] not in ZONE_PAIRS:
            msg = f"Move needs a zone pair from ZONE_PAIRS, got {pair}"
            raise ValueError(msg)


@dataclass(frozen=True)
class CardChange:
    """How one key's copies changed (see the module docstring).

    ``zones`` holds every zone the key is in, in either version (unchanged
    zones too, so the totals add up), in ``DeckZone`` order. Construction
    checks this shape, so a change rebuilt from stored rows fails loudly.
    """

    key: CardKey
    zones: tuple[ZoneCount, ...]

    def __post_init__(self) -> None:
        """Reject zones that are empty, unordered, repeated, zero or unchanged.

        Raises:
            TypeError: ``zones`` is not a tuple.
            ValueError: no zones; zones not strictly in ``DeckZone`` order; a
                zone with 0 copies before and after; no zone changed.

        """
        if not isinstance(self.zones, tuple):
            msg = f"CardChange zones must be a tuple, got {type(self.zones).__name__}"
            raise TypeError(msg)
        if not self.zones:
            msg = f"CardChange for {self.key} needs at least one zone"
            raise ValueError(msg)
        order = [_ZONE_ORDER[count.zone] for count in self.zones]
        if any(a >= b for a, b in pairwise(order)):
            msg = (
                f"CardChange zones for {self.key} must be in DeckZone order, once each"
            )
            raise ValueError(msg)
        if any(not count.before and not count.after for count in self.zones):
            msg = f"CardChange for {self.key} lists a zone with no copies"
            raise ValueError(msg)
        if not any(count.delta for count in self.zones):
            msg = f"CardChange for {self.key} has no zone that changed"
            raise ValueError(msg)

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

    @property
    def changed_zones(self) -> tuple[ZoneCount, ...]:
        """Return the zones whose count changed."""
        return tuple(count for count in self.zones if count.delta)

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

    @property
    def is_rezoned(self) -> bool:
        """Return whether the total is unchanged but moves don't explain it all.

        A key that changed zones outside a pair (e.g. ``main`` to
        ``default_loadout``) with the same total.
        """
        return self.before > 0 and self.before == self.after and bool(self.residual)


@dataclass(frozen=True)
class DecklistDiff:
    """The differences between two decklists (see the module docstring).

    ``changes`` must be sorted by key (name, then pitch) with each key once;
    ``diff`` builds it that way.
    """

    hero_changed: tuple[CardKey, CardKey] | None = None
    changes: tuple[CardChange, ...] = ()

    def __post_init__(self) -> None:
        """Reject unsorted or repeated keys and a hero "change" to itself."""
        if not isinstance(self.changes, tuple):
            name = type(self.changes).__name__
            msg = f"DecklistDiff changes must be a tuple, got {name}"
            raise TypeError(msg)
        keys = [change.key for change in self.changes]
        if any(a >= b for a, b in pairwise(keys)):
            msg = "DecklistDiff changes must be sorted by key, each key once"
            raise ValueError(msg)
        if self.hero_changed is not None and len(set(self.hero_changed)) == 1:
            msg = "DecklistDiff hero_changed needs two different heroes"
            raise ValueError(msg)

    @property
    def is_empty(self) -> bool:
        """Return whether nothing changed (hero and every zone the same)."""
        return self.hero_changed is None and not self.changes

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

    @property
    def rezoned(self) -> tuple[CardChange, ...]:
        """Return keys with the same total that changed zones outside a pair."""
        return tuple(change for change in self.changes if change.is_rezoned)

    def human_summary(self) -> tuple[str, ...]:
        """Return one plain-English line per change; ``()`` when empty.

        Groups, in order: hero, added, cut, moved, count changes, other zone
        changes (``rezoned``); keys sorted by name, then pitch. Zones are named
        by ``ZONE_LABELS``. Other zone changes read ``K: 2 copies, zones
        changed: -2 in main, +2 in main-deck equipment``. Examples::

            Hero changed from Dash, Inventor Extraordinaire to Puffin
            Copper Cog (blue): added, 2 copies in main
            Singularity (red): cut, 3 copies: 2 from main, 1 from sideboard
            Ball Lightning (red): 1 copy moved from main to sideboard
            Ball Lightning (red): 2 copies, was 3; -1 in main
        """
        lines: list[str] = []
        if self.hero_changed is not None:
            old, new = self.hero_changed
            lines.append(f"Hero changed from {old} to {new}")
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
        lines.extend(
            f"{change.key}: {_copies(change.after)}, zones changed: {_residual(change)}"
            for change in self.rezoned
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
    """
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
    hero = (old.hero, new.hero) if old.hero != new.hero else None
    return DecklistDiff(hero_changed=hero, changes=tuple(changes))
