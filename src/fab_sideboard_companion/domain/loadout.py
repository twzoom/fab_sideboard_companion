"""The loadout: equipment and weapons in their zones, and slot validation.

Slots (spec "Equipment zones"): one item each in head, chest, arms and legs,
and the hero's hand slots (weapon zones; two unless the hero's text says
otherwise, see ``domain.hero_slots``). Hand rules:

* a two-handed (2H) weapon fills two hand slots; one-handed (1H) weapons and
  off-hand items fill one each;
* a quiver (``HandUse.QUIVER``) fills one hand slot, except that one quiver
  may sit beside a 2H bow without needing a slot (the owner's exception to "2H
  fills both hands"); at most one quiver is ever equipped. The Ranger class
  restriction is not checked (decklist legality is Fabrary's job);
* hero exceptions: Kayo has one weapon zone (so no 2H weapon), Bolfar can't
  equip weapons.

Modular zone-less equipment (``equip_zone is None`` and ``hand_use is None``,
e.g. ``Adaptive Plating``) is held apart in ``Loadout.modular`` and takes an
unfilled head/chest/arms/legs slot (``assign_modular``): the one the user
prefers (``Loadout.preferred``) while it is free, else the next free one; more
modular items than free zones is an error. Deck equipment (Evo Action/Instant)
and back faces are not loadout items.

``empty_slot_flags`` warns when a slot is left empty although an available
card could legally fill it, when a quiver is left unused beside a bow, and
when a spare modular item could fill open zones. ``derive_default`` turns the
main deck's equipment into the default loadout (``DerivedLoadout``), or reports
the overflowing slots (``NeedsChoice``) so the user can pick one.
"""

import itertools
from collections import Counter
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import EquipZone, FlagLevel, HandUse
from fab_sideboard_companion.domain.flags import Flag, FlagSet
from fab_sideboard_companion.domain.hero_slots import HAND_SLOTS, slot_rules

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card, CardKey
    from fab_sideboard_companion.domain.hero_slots import SlotRules

HANDS_SUBJECT = "hands"
MODULAR_SUBJECT = "modular"
LOADOUT_SUBJECT = "loadout"

NOT_LOADOUT_ITEM = "loadout.not_loadout_item"
WRONG_ZONE = "loadout.wrong_zone"
ZONE_OVERFULL = "loadout.zone_overfull"
HANDS_OVERFULL = "loadout.hands_overfull"
TOO_MANY_QUIVERS = "loadout.too_many_quivers"
MODULAR_OVERFLOW = "loadout.modular_overflow"
WEAPON_NOT_ALLOWED = "loadout.weapon_not_allowed"
EMPTY_SLOT = "loadout.empty_slot"
UNUSED_QUIVER = "loadout.unused_quiver"
SPARE_MODULAR = "loadout.spare_modular"
QUIVER_SUBJECT = "quiver"
CHOICE_DROPPED = "loadout.choice_dropped"


type ModularZones = tuple[tuple[EquipZone, CardKey], ...]
"""The zone the user chose for modular copies: at most one entry per zone."""


@dataclass(frozen=True, slots=True)
class Loadout:
    """An equipped loadout: zone slots, hand items and modular items.

    ``head``/``chest``/``arms``/``legs`` hold at most one key each (a slot can
    hold a modular item too, if a rule placed it there). ``hands`` holds the
    weapons, off-hand items and quivers in the hand slots (a 2H weapon is listed
    once; it fills both slots). ``modular`` holds zone-less modular equipment
    that ``assign_modular`` places into free zone slots. ``hands`` and
    ``modular`` are sorted on construction, so equality ignores their order.
    ``preferred`` only steers which zone each placed modular item takes
    (``assign_modular``); it is no part of equality, so moving a modular item
    is not a loadout change.
    A ``Loadout`` can hold an illegal configuration; ``validate`` reports it.
    """

    head: CardKey | None = None
    chest: CardKey | None = None
    arms: CardKey | None = None
    legs: CardKey | None = None
    hands: tuple[CardKey, ...] = field(default=())
    modular: tuple[CardKey, ...] = field(default=())
    preferred: ModularZones = field(default=(), compare=False)

    def __post_init__(self) -> None:
        """Normalize ``hands``, ``modular`` and ``preferred``."""
        object.__setattr__(self, "hands", tuple(sorted(self.hands)))
        object.__setattr__(self, "modular", tuple(sorted(self.modular)))
        object.__setattr__(self, "preferred", sorted_zones(self.preferred))

    def zone(self, zone: EquipZone) -> CardKey | None:
        """Return the key in an equipment zone slot (``None`` when empty)."""
        return getattr(self, zone.value)

    def with_zone(self, zone: EquipZone, key: CardKey | None) -> Loadout:
        """Return a copy with ``key`` in the ``zone`` slot (``None`` empties it)."""
        slots = {z: self.zone(z) for z in EquipZone} | {zone: key}
        return replace(
            self,
            head=slots[EquipZone.HEAD],
            chest=slots[EquipZone.CHEST],
            arms=slots[EquipZone.ARMS],
            legs=slots[EquipZone.LEGS],
        )

    @property
    def zones(self) -> dict[EquipZone, CardKey]:
        """Filled zone slots, in zone order (head, chest, arms, legs)."""
        return {z: key for z in EquipZone if (key := self.zone(z)) is not None}

    @property
    def free_zones(self) -> tuple[EquipZone, ...]:
        """Empty zone slots, in zone order."""
        return tuple(z for z in EquipZone if self.zone(z) is None)

    @property
    def items(self) -> tuple[CardKey, ...]:
        """Every equipped key (zones, then hands, then modular), with repeats."""
        return (*self.zones.values(), *self.hands, *self.modular)


@dataclass(frozen=True, slots=True)
class ModularAssignment:
    """Where modular items go: ``placed`` (key, zone) pairs, then leftovers."""

    placed: tuple[tuple[CardKey, EquipZone], ...]
    unplaced: tuple[CardKey, ...]


def sorted_zones(chosen: Iterable[tuple[EquipZone, CardKey]]) -> ModularZones:
    """Return ``chosen`` in zone order, the last entry of a repeated zone winning."""
    found = dict(chosen)
    return tuple((zone, found[zone]) for zone in EquipZone if zone in found)


def assign_modular(loadout: Loadout) -> ModularAssignment:
    """Place modular items into free zones, deterministically.

    With more items than free zones the first in sorted key order are placed
    and the rest are ``unplaced``, whatever is preferred. A placed item takes a
    free zone it is preferred in; the others take the remaining free zones in
    zone order (head, chest, arms, legs) in sorted key order. ``placed`` is in
    zone order.
    """
    free = loadout.free_zones
    fitting = loadout.modular[: len(free)]
    left = Counter(fitting)
    chosen: dict[EquipZone, CardKey] = {}
    for zone, key in loadout.preferred:
        if zone in free and left[key] > 0:
            chosen[zone] = key
            left[key] -= 1
    rest = iter(sorted(left.elements()))
    placed: list[tuple[CardKey, EquipZone]] = []
    for zone in free:
        key = chosen[zone] if zone in chosen else next(rest, None)
        if key is not None:
            placed.append((key, zone))
    return ModularAssignment(tuple(placed), loadout.modular[len(fitting) :])


def is_loadout_item(card: Card) -> bool:
    """Whether ``card`` is loadout equipment or a weapon that counts in the decklist."""
    return card.counts_toward_decklist and (card.is_equipment or card.is_weapon)


def is_zoneless_modular(card: Card) -> bool:
    """Whether ``card`` is zone-less modular equipment (no zone, no hand use)."""
    return card.equip_zone is None and card.hand_use is None


def _not_loadout_flag(key: CardKey, subject: str) -> Flag:
    return Flag.create(
        FlagLevel.ERROR,
        NOT_LOADOUT_ITEM,
        f"{key} is not loadout equipment or a weapon",
        subject,
        condition={"card": key, "slot": subject},
    )


def _wrong_zone_flag(key: CardKey, subject: str, where: str) -> Flag:
    return Flag.create(
        FlagLevel.ERROR,
        WRONG_ZONE,
        f"{key} cannot go in {subject} (it is {where})",
        subject,
        condition={"card": key, "slot": subject},
    )


def _describe(card: Card) -> str:
    if card.hand_use is not None:
        return f"a {card.hand_use.value.replace('_', '-')} item"
    if card.equip_zone is not None:
        return f"{card.equip_zone.value} equipment"
    return "modular equipment"


def _zone_overfull_flag(zone: EquipZone, keys: Iterable[CardKey]) -> Flag:
    cards = sorted(keys)
    return Flag.create(
        FlagLevel.ERROR,
        ZONE_OVERFULL,
        f"{len(cards)} {zone.value} items: {', '.join(map(str, cards))}",
        zone.value,
        condition={"zone": zone, "cards": cards},
    )


def _validate_zones(loadout: Loadout, cards: CardDatabase) -> list[Flag]:
    flags: list[Flag] = []
    claims: dict[EquipZone, list[tuple[EquipZone, CardKey]]] = {}
    for slot, key in loadout.zones.items():
        card = cards.get(key)
        if not is_loadout_item(card):
            flags.append(_not_loadout_flag(key, slot.value))
        elif card.hand_use is not None:
            flags.append(_wrong_zone_flag(key, slot.value, _describe(card)))
        elif card.equip_zone is not None:
            claims.setdefault(card.equip_zone, []).append((slot, key))
    for zone, claimed in claims.items():
        if len(claimed) > 1:
            flags.append(_zone_overfull_flag(zone, [key for _, key in claimed]))
        elif claimed[0][0] is not zone:
            slot, key = claimed[0]
            flags.append(_wrong_zone_flag(key, slot.value, f"{zone.value} equipment"))
    return flags


def _hand_cost(uses: list[tuple[HandUse, Card]]) -> int:
    has_bow = any(
        use is HandUse.TWO_HANDED and "bow" in card.types for use, card in uses
    )
    quivers = sum(1 for use, _ in uses if use is HandUse.QUIVER)
    cost = sum(2 if use is HandUse.TWO_HANDED else 1 for use, _ in uses)
    if has_bow and quivers:
        cost -= 1  # one quiver rides beside the bow
    return cost


def _hands_overfull_flag(held: list[CardKey], hero: CardKey, rules: SlotRules) -> Flag:
    items = ", ".join(map(str, held))
    if rules.weapon_zones == HAND_SLOTS:
        message = (
            "hands hold one two-handed weapon or up to two one-handed or "
            f"off-hand items (a quiver may join a bow): {items}"
        )
    else:
        message = (
            f'{hero} has {rules.weapon_zones} hand slot(s) ("{rules.phrase}"): {items}'
        )
    return Flag.create(
        FlagLevel.ERROR,
        HANDS_OVERFULL,
        message,
        HANDS_SUBJECT,
        condition={"cards": held, "slots": rules.weapon_zones},
    )


def _validate_hands(
    loadout: Loadout, cards: CardDatabase, hero: CardKey, rules: SlotRules
) -> list[Flag]:
    flags: list[Flag] = []
    uses: list[tuple[HandUse, Card]] = []
    for key in loadout.hands:
        card = cards.get(key)
        if not is_loadout_item(card):
            flags.append(_not_loadout_flag(key, HANDS_SUBJECT))
        elif card.hand_use is None:
            flags.append(_wrong_zone_flag(key, HANDS_SUBJECT, _describe(card)))
        else:
            uses.append((card.hand_use, card))
    weapons = sorted({card.key for _, card in uses if card.is_weapon})
    if weapons and not rules.weapons_allowed:
        flags.extend(
            Flag.create(
                FlagLevel.ERROR,
                WEAPON_NOT_ALLOWED,
                f'{hero} can\'t equip weapons ("{rules.phrase}"): {key}',
                HANDS_SUBJECT,
                condition={"card": key, "hero": hero},
            )
            for key in weapons
        )
    held = sorted(card.key for _, card in uses)
    quivers = sorted(card.key for use, card in uses if use is HandUse.QUIVER)
    if len(quivers) > 1:
        flags.append(
            Flag.create(
                FlagLevel.ERROR,
                TOO_MANY_QUIVERS,
                f"only one quiver can be equipped: {', '.join(map(str, quivers))}",
                HANDS_SUBJECT,
                condition={"cards": quivers},
            )
        )
    if _hand_cost(uses) > rules.weapon_zones:
        flags.append(_hands_overfull_flag(held, hero, rules))
    return flags


def _validate_modular(loadout: Loadout, cards: CardDatabase) -> list[Flag]:
    flags: list[Flag] = []
    for key in loadout.modular:
        card = cards.get(key)
        if not is_loadout_item(card):
            flags.append(_not_loadout_flag(key, MODULAR_SUBJECT))
        elif not is_zoneless_modular(card):
            flags.append(_wrong_zone_flag(key, MODULAR_SUBJECT, _describe(card)))
    assignment = assign_modular(loadout)
    if assignment.unplaced:
        free = len(loadout.free_zones)
        flags.append(
            Flag.create(
                FlagLevel.ERROR,
                MODULAR_OVERFLOW,
                f"{len(loadout.modular)} modular items but {free} free "
                f"equipment zones; no room for "
                f"{', '.join(map(str, assignment.unplaced))}",
                MODULAR_SUBJECT,
                condition={"cards": list(loadout.modular), "free_zones": free},
            )
        )
    return flags


def validate(loadout: Loadout, cards: CardDatabase, hero: CardKey) -> FlagSet:
    """Check the loadout's slots for ``hero`` and return error flags.

    The result is empty when the loadout is legal. Codes:
    ``loadout.not_loadout_item`` (deck equipment, deck cards, back faces, ...),
    ``loadout.wrong_zone`` (a card in a slot its card data does not allow),
    ``loadout.zone_overfull`` (two items for one zone),
    ``loadout.hands_overfull`` (more than the hero's hand slots; condition
    holds the cards and the slot count), ``loadout.too_many_quivers``,
    ``loadout.weapon_not_allowed`` (a weapon for a hero that can't equip
    weapons; one flag per weapon key) and ``loadout.modular_overflow``.
    Hero exceptions come from ``hero_slots.slot_rules``. Unknown cards raise
    ``UnknownCardError``; a ``hero`` that is not a hero raises ``ValueError``.
    Whether the items are in the decklist is not checked here.
    """
    rules = slot_rules(cards.get(hero))
    checks: Iterable[list[Flag]] = (
        _validate_zones(loadout, cards),
        _validate_hands(loadout, cards, hero, rules),
        _validate_modular(loadout, cards),
    )
    return FlagSet(flag for group in checks for flag in group)


# --- Empty-slot warning ------------------------------------------------------


@dataclass(frozen=True, slots=True, order=True)
class _Displacing:
    """A zoned spare whose zone holds a modular item that would move.

    ``modular`` is the item ``assign_modular`` would then place in the open
    zone; ``chain`` is set when that is not the item displaced from ``zone``
    (with two or more different modular items they shift along the zones).
    """

    key: CardKey
    zone: EquipZone
    modular: CardKey
    chain: bool


def or_list(items: Iterable[object]) -> str:
    """Join items as "A", "A or B" or "A, B or C" (no Oxford comma)."""
    *init, last = [str(item) for item in items] or [""]
    return f"{', '.join(init)} or {last}" if init else last


def _move_text(move: _Displacing, slot: str) -> str:
    how = "shifting modular items so " if move.chain else "moving "
    verb = " moves" if move.chain else ""
    return (
        f"{move.key} could fill {move.zone.value}, {how}{move.modular}{verb} to {slot}"
    )


def _empty_slot_flag(
    slot: str, candidates: set[CardKey], displacing: set[_Displacing]
) -> Flag:
    cards = sorted(candidates)
    moves = sorted(displacing)
    parts: list[str] = []
    if cards:
        parts.append(f"{or_list(cards)} could fill it")
    parts.extend(_move_text(move, slot) for move in moves)
    condition: dict[str, object] = {"slot": slot, "candidates": cards}
    if moves:
        condition["displacing"] = [move.key for move in moves]
    return Flag.create(
        FlagLevel.WARNING,
        EMPTY_SLOT,
        f"{slot} slot is left empty, but {'; '.join(parts)}",
        slot,
        condition=condition,
    )


def _unused_quiver_flag(bow: CardKey, candidates: set[CardKey]) -> Flag:
    cards = sorted(candidates)
    return Flag.create(
        FlagLevel.WARNING,
        UNUSED_QUIVER,
        f"{bow} is equipped without a quiver, but {or_list(cards)} could sit beside it",
        QUIVER_SUBJECT,
        condition={"bow": bow, "candidates": cards},
    )


def _spare_modular_flag(key: CardKey, zones: list[EquipZone]) -> Flag:
    names = [zone.value for zone in zones]
    return Flag.create(
        FlagLevel.WARNING,
        SPARE_MODULAR,
        f"{key} is not equipped, but could fill the open {', '.join(names)} slot(s)",
        str(key),
        condition={"card": key, "zones": names},
    )


def _is_legal(loadout: Loadout, cards: CardDatabase, hero: CardKey) -> bool:
    return not validate(loadout, cards, hero)


def _equipped_bow(loadout: Loadout, cards: CardDatabase) -> CardKey | None:
    for key in loadout.hands:
        card = cards.get(key)
        if card.hand_use is HandUse.TWO_HANDED and "bow" in card.types:
            return key
    return None


@dataclass(slots=True)
class _SpareScan:
    """Collects what the spare (available, unequipped) pool cards could fill."""

    loadout: Loadout
    cards: CardDatabase
    hero: CardKey
    slots: dict[str, set[CardKey]] = field(default_factory=dict)
    displacing: dict[str, set[_Displacing]] = field(default_factory=dict)
    quivers: set[CardKey] = field(default_factory=set)
    modular: dict[CardKey, list[EquipZone]] = field(default_factory=dict)
    open_zones: tuple[EquipZone, ...] = field(init=False)
    reserved: dict[EquipZone, CardKey] = field(init=False)
    hands_open: bool = field(init=False)
    bow: CardKey | None = field(init=False)

    def __post_init__(self) -> None:
        loadout = self.loadout
        placed = assign_modular(loadout).placed
        self.reserved = {zone: key for key, zone in placed}
        self.open_zones = tuple(z for z in loadout.free_zones if z not in self.reserved)
        held = [self.cards.get(key) for key in loadout.hands]
        uses = [(card.hand_use, card) for card in held if card.hand_use is not None]
        weapon_zones = slot_rules(self.cards.get(self.hero)).weapon_zones
        self.hands_open = _hand_cost(uses) < weapon_zones
        self.bow = _equipped_bow(loadout, self.cards)

    def _fits(self, loadout: Loadout) -> bool:
        return _is_legal(loadout, self.cards, self.hero)

    def consider(self, key: CardKey) -> None:
        card = self.cards.get(key)
        if not is_loadout_item(card):
            return
        if card.hand_use is not None:
            self._hand(key, card.hand_use)
        elif card.equip_zone is not None:
            self._zoned(key, card.equip_zone)
        else:
            added = replace(self.loadout, modular=(*self.loadout.modular, key))
            if self.open_zones and self._fits(added):
                self.modular[key] = list(self.open_zones)

    def _hand(self, key: CardKey, use: HandUse) -> None:
        added = replace(self.loadout, hands=(*self.loadout.hands, key))
        if use is HandUse.QUIVER and self.bow is not None:
            if self._fits(added):
                self.quivers.add(key)
        elif self.hands_open and self._fits(added):
            self.slots.setdefault(HANDS_SUBJECT, set()).add(key)

    def _zoned(self, key: CardKey, zone: EquipZone) -> None:
        if not self.open_zones or self.loadout.zone(zone) is not None:
            return
        added = self.loadout.with_zone(zone, key)
        if not self._fits(added):
            return
        if zone in self.open_zones:
            self.slots.setdefault(zone.value, set()).add(key)
        else:
            # A modular item then takes one of the open zones too
            # (``assign_modular``); name that zone and the item that lands there.
            after = {z: k for k, z in assign_modular(added).placed}
            target = next(z for z in self.open_zones if z in after)
            landed = after[target]
            chain = landed != self.reserved[zone]
            move = _Displacing(key, zone, landed, chain)
            self.displacing.setdefault(target.value, set()).add(move)

    def flags(self) -> FlagSet:
        found = [
            _empty_slot_flag(
                slot, self.slots.get(slot, set()), self.displacing.get(slot, set())
            )
            for slot in self.slots.keys() | self.displacing.keys()
        ]
        if self.bow is not None and self.quivers:
            found.append(_unused_quiver_flag(self.bow, self.quivers))
        found.extend(_spare_modular_flag(k, zones) for k, zones in self.modular.items())
        return FlagSet(found)


def empty_slot_flags(
    loadout: Loadout,
    pool: Mapping[CardKey, int],
    cards: CardDatabase,
    hero: CardKey,
) -> FlagSet:
    """Warn about slots left empty that an available card could legally fill.

    ``pool`` is the equipment available to the loadout with copy counts (the
    main equipment for the default loadout; decklist plus sideboard equipment
    for a matchup, #16). A copy is available when the pool holds more copies
    than the loadout uses; pool keys that are not loadout items, and counts
    below 1, are ignored, so a whole sideboard can be passed. A candidate fills
    a slot only if the loadout stays legal (``validate``) with it added, so
    hand rules and hero exceptions apply: a 2H weapon never fills the free hand
    beside an off-hand item.

    Three kinds of WARNING (an illegal loadout gets none; its errors come
    first). Conditions hold sorted data, so an acknowledgment holds until that
    changes:

    * ``loadout.empty_slot``: a zone or the hands are left empty. Subject is
      the zone name or ``"hands"``; condition is the slot plus its sorted
      distinct candidates. A hand slot is empty when the hands use fewer
      slots than the hero has. Only zones still open after the modular
      assignment (``assign_modular``, what the UI and PDF show) count as
      empty; each gets the available zoned equipment for it. A zoned spare
      whose own zone holds a modular item is listed on the first open zone's
      warning instead (the zone that modular item would move to), under the
      condition key ``displacing`` (sorted keys; only present when
      non-empty), and the message says which modular item would move.
    * ``loadout.unused_quiver``: a bow is equipped, no quiver is, and an
      available quiver could legally sit beside it (it takes no slot).
      Subject ``"quiver"``; condition is the bow plus sorted candidate quivers.
    * ``loadout.spare_modular``: an available modular item (zone-less
      equipment) could fill the open zones. One flag per modular key, not per
      zone; subject is the card key; condition is the key plus the sorted open
      zone names.
    """
    if not _is_legal(loadout, cards, hero):
        return FlagSet()
    scan = _SpareScan(loadout, cards, hero)
    for key in sorted(Counter(pool) - Counter(loadout.items)):
        scan.consider(key)
    return scan.flags()


# --- Default loadout derivation ----------------------------------------------

type LoadoutChoice = Mapping[CardKey, int]
"""A chosen default loadout: the selected main-equipment keys with copy counts.

A multiset of keys is enough: card data puts every key in exactly one place
(its zone, the hands or the modular items), so it is stored as (key, count)
rows like a decklist zone. ``Counter(loadout.items)`` turns a ``Loadout`` into
a choice.
"""


class DefaultLoadoutError(ValueError):
    """Main equipment or a default-loadout choice that cannot be used at all."""


@dataclass(frozen=True, slots=True)
class LoadoutConflict:
    """One overflowing slot group of the main equipment.

    ``subject`` is a zone name (``"head"``, ...), ``"hands"`` or
    ``"modular"``, like flag subjects. ``candidates`` are the competing keys
    (sorted, with repeats for copies); ``flags`` explain the overflow. For
    ``"modular"`` the candidates are the modular items plus every zoned item,
    since leaving a zone empty also makes room for a modular item. Copies that
    no choice could keep (see ``NeedsChoice.spares``) are not listed.
    """

    subject: str
    candidates: tuple[CardKey, ...]
    flags: FlagSet


@dataclass(frozen=True, slots=True)
class NeedsChoice:
    """The main equipment overflows the slots; the user must pick a default.

    ``options`` lists the conflicts in slot order (head, chest, arms, legs,
    hands, modular); ``fixed`` holds the main-equipment keys that are in no
    conflict (sorted, with repeats). A key can be a candidate in two
    conflicts (a zoned item in its zone and under ``"modular"``).
    Main equipment that is certainly left out whatever the user picks (spare
    copies of one key, a bow's second quiver, ...) is in ``spares``, so
    ``fixed`` plus the candidates equals the main equipment minus ``spares``.
    ``dropped`` and ``flags`` are as in ``DerivedLoadout``: a saved choice
    that no longer fits (stale or illegal) also ends here.
    """

    options: tuple[LoadoutConflict, ...]
    fixed: tuple[CardKey, ...]
    dropped: tuple[CardKey, ...] = ()
    flags: FlagSet = field(default_factory=FlagSet)
    spares: tuple[CardKey, ...] = ()


@dataclass(frozen=True, slots=True)
class DerivedLoadout:
    """A derived default loadout with its flags.

    ``flags`` holds the ``empty_slot_flags`` warnings (empty slot, unused quiver,
    spare modular; see there;
    pool = the main equipment) and, when a saved choice named cards no longer
    in the main equipment, one ``loadout.choice_dropped`` info flag.
    ``dropped`` lists those dropped choice keys (sorted, with repeats for
    excess copies) so the caller can update or forget the stored choice.
    ``spares`` is the main equipment minus the equipped items (sorted, with
    repeats): spare copies and anything a choice left out. They count as
    sideboard equipment, so the sideboard equipment pool is
    ``DeckList.side_equipment`` plus ``spares`` (owner decision 2026-11-12).
    """

    loadout: Loadout
    flags: FlagSet = field(default_factory=FlagSet)
    dropped: tuple[CardKey, ...] = ()
    spares: tuple[CardKey, ...] = ()


@dataclass(frozen=True, slots=True)
class _Placement:
    zones: dict[EquipZone, list[CardKey]]
    hands: list[CardKey]
    modular: list[CardKey]

    def loadout(self) -> Loadout:
        """Build the loadout, keeping the first candidate of each zone."""
        built = Loadout(hands=tuple(self.hands), modular=tuple(self.modular))
        for zone, keys in self.zones.items():
            built = built.with_zone(zone, keys[0])
        return built


def _counts(equipment: LoadoutChoice, what: str) -> Counter[CardKey]:
    bad = sorted(key for key, count in equipment.items() if count < 1)
    if bad:
        msg = f"{what} counts must be at least 1: {', '.join(map(str, bad))}"
        raise DefaultLoadoutError(msg)
    return Counter(equipment)


def _place(equipment: Counter[CardKey], cards: CardDatabase) -> _Placement:
    placement = _Placement({}, [], [])
    for key in sorted(equipment):
        card = cards.get(key)
        if not is_loadout_item(card):
            msg = f"{key} is not loadout equipment or a weapon"
            raise DefaultLoadoutError(msg)
        copies = [key] * equipment[key]
        if card.hand_use is not None:
            placement.hands.extend(copies)
        elif card.equip_zone is not None:
            placement.zones.setdefault(card.equip_zone, []).extend(copies)
        else:
            placement.modular.extend(copies)
    return placement


def _conflicts(
    placement: _Placement, cards: CardDatabase, hero: CardKey
) -> list[LoadoutConflict]:
    conflicts = [
        LoadoutConflict(
            zone.value, tuple(keys), FlagSet([_zone_overfull_flag(zone, keys)])
        )
        for zone in EquipZone
        if len(keys := placement.zones.get(zone, [])) > 1
    ]
    flags = validate(placement.loadout(), cards, hero)
    hand_flags = FlagSet(f for f in flags if f.subject == HANDS_SUBJECT)
    if hand_flags:
        conflicts.append(
            LoadoutConflict(HANDS_SUBJECT, tuple(placement.hands), hand_flags)
        )
    modular_flags = FlagSet(f for f in flags if f.subject == MODULAR_SUBJECT)
    if modular_flags:
        zoned = [key for keys in placement.zones.values() for key in keys]
        candidates = tuple(sorted([*placement.modular, *zoned]))
        conflicts.append(LoadoutConflict(MODULAR_SUBJECT, candidates, modular_flags))
    return conflicts


def _forced_hands(
    hands: list[CardKey], cards: CardDatabase, hero: CardKey
) -> Counter[CardKey] | None:
    """Return the one largest legal hands selection, or ``None`` if unforced.

    Forced means exactly one inclusion-maximal legal sub-multiset exists and it
    is not empty (a hero that can equip none of the cards still gets asked).
    A legal selection never holds more items than the hero has hand slots (a
    bow and its quiver are two items in two slots), so only selections up to
    that size plus one, as a safety margin, are tried.
    """
    if not validate(Loadout(hands=tuple(hands)), cards, hero):
        return None
    counts = Counter(hands)
    cap = slot_rules(cards.get(hero)).weapon_zones + 1
    legal: list[Counter[CardKey]] = []
    for size in range(cap + 1):
        for combo in itertools.combinations_with_replacement(sorted(counts), size):
            pick = Counter(combo)
            if pick <= counts and not validate(Loadout(hands=combo), cards, hero):
                legal.append(pick)
    maximal = [s for s in legal if not any(s != t and s <= t for t in legal)]
    if len(maximal) != 1 or not maximal[0]:
        return None
    return maximal[0]


def _trim_copies(
    equipment: Counter[CardKey], cards: CardDatabase, hero: CardKey
) -> Counter[CardKey]:
    """Drop main equipment that no choice could keep anyway.

    When the largest legal selection of an overflowing zone or the hands is
    the same whatever the user picks (copies of one key, or a bow with two
    copies of a quiver), no choice is needed: equip it and leave the rest
    unequipped (spares). Modular items are left alone.
    """
    placement = _place(equipment, cards)
    trimmed = Counter(equipment)
    for keys in placement.zones.values():
        if len(keys) > 1 and len(set(keys)) == 1:
            trimmed[keys[0]] = 1
    forced = _forced_hands(placement.hands, cards, hero)
    if forced is not None:
        for key in set(placement.hands):
            trimmed[key] = forced[key]
    return +trimmed


def _dropped_flags(dropped: tuple[CardKey, ...]) -> FlagSet:
    if not dropped:
        return FlagSet()
    return FlagSet(
        [
            Flag.create(
                FlagLevel.INFO,
                CHOICE_DROPPED,
                "the saved default-loadout choice named cards no longer in the "
                f"main equipment; dropped: {', '.join(map(str, dropped))}",
                LOADOUT_SUBJECT,
                condition={"cards": list(dropped)},
            )
        ]
    )


def _derived(
    loadout: Loadout,
    equipment: Counter[CardKey],
    cards: CardDatabase,
    hero: CardKey,
    dropped: tuple[CardKey, ...],
) -> DerivedLoadout:
    flags = empty_slot_flags(loadout, equipment, cards, hero)
    spares = tuple(sorted((equipment - Counter(loadout.items)).elements()))
    return DerivedLoadout(loadout, flags | _dropped_flags(dropped), dropped, spares)


def derive_default(
    main_equipment: LoadoutChoice,
    cards: CardDatabase,
    hero: CardKey,
    choice: LoadoutChoice | None = None,
    modular_zones: ModularZones = (),
) -> DerivedLoadout | NeedsChoice:
    """Derive ``hero``'s default loadout from the main deck's equipment.

    ``main_equipment`` is ``DeckList.default_loadout`` and ``hero`` is
    ``DeckList.hero`` (its slot exceptions apply). Each key goes where its card
    data says: its zone slot, the hands, or the modular items.

    Without a ``choice``: a ``DerivedLoadout`` of all the main equipment when
    it passes ``validate``, else ``NeedsChoice`` describing each overflowing
    slot group. When the largest legal selection of a slot group is the same
    whatever the user picks, it is no choice: it is equipped and the rest
    stays unequipped (``spares``), without a flag (owner statement
    2026-11-12). This covers copies of one key (three one-handed weapons for
    two hands, two head pieces) and a bow with two copies of one quiver. A
    hero who can equip none of the cards (Bolfar with only weapons) is still
    asked.

    With a ``choice`` (the saved selection, normally a sub-multiset of
    ``main_equipment``): keys and excess copies no longer in the main equipment
    (a stale choice after a sync) are dropped and reported (``dropped`` plus a
    ``loadout.choice_dropped`` info flag, whatever the result). A stale choice
    is ignored, as if there were none, when nothing of it is left or when the
    main equipment, after trimming spare copies, no longer overflows. Otherwise, if the rest is legal, it
    alone forms the loadout; a non-stale choice does so even when the main
    equipment would fit without one (the user may leave an item out on
    purpose; ``loadout.empty_slot`` warnings point that out). If the rest does
    not fit, it is ignored too: the result is the no-choice result (the
    trimmed loadout when the main equipment fits after trimming, e.g. main
    {Ball Breaker: 3} with choice {Ball Breaker: 3}, else ``NeedsChoice``),
    carrying the dropped keys and flag. No flag reports an ignored illegal
    choice.

    ``modular_zones`` is the saved zone choice of modular items
    (``Loadout.preferred``); entries that match no worn modular copy are
    ignored.

    Raises ``DefaultLoadoutError`` for counts below 1 and for main-equipment
    keys that are not loadout items (dropped choice keys are not looked up);
    ``UnknownCardError`` for unknown cards; ``ValueError`` when ``hero`` is not
    a hero. The result is deterministic.
    """
    equipment = _counts(main_equipment, "main equipment")
    trimmed = _trim_copies(equipment, cards, hero)
    full = _place(trimmed, cards)
    conflicts = _conflicts(full, cards, hero)
    dropped: tuple[CardKey, ...] = ()
    if choice is not None:
        chosen = _counts(choice, "choice")
        dropped = tuple(sorted((chosen - equipment).elements()))
        rest = chosen & equipment
        if not (dropped and (not rest or not conflicts)):
            placement = _place(rest, cards)
            if not _conflicts(placement, cards, hero):
                worn = replace(placement.loadout(), preferred=modular_zones)
                return _derived(worn, equipment, cards, hero, dropped)
    if not conflicts:
        worn = replace(full.loadout(), preferred=modular_zones)
        return _derived(worn, equipment, cards, hero, dropped)
    contested = {key for conflict in conflicts for key in conflict.candidates}
    kept = [*full.hands, *full.modular]
    kept += [key for keys in full.zones.values() for key in keys]
    fixed = tuple(key for key in sorted(kept) if key not in contested)
    spares = tuple(sorted((equipment - trimmed).elements()))
    flags = _dropped_flags(dropped)
    return NeedsChoice(tuple(conflicts), fixed, dropped, flags, spares)


def choice_conflicts(
    choice: LoadoutChoice, cards: CardDatabase, hero: CardKey
) -> tuple[LoadoutConflict, ...]:
    """Return why a default-loadout ``choice`` does not fit ``hero``'s slots.

    Empty when every chosen item fits at once. Otherwise one
    ``LoadoutConflict`` per overflowing slot group, as in ``NeedsChoice``
    (subject ``"head"`` ... ``"legs"``, ``"hands"`` or ``"modular"``, with the
    flags saying why), so a picker can show the problem next to the slot
    group the user picked for. Spare copies are not trimmed: a choice names
    exactly what is equipped. Whether the items are in the main equipment is
    not checked (``derive_default`` with the choice does that).

    Raises:
        DefaultLoadoutError: counts below 1 or keys that are not loadout items.
        UnknownCardError: unknown cards.
        ValueError: ``hero`` is not a hero.

    """
    placement = _place(_counts(choice, "choice"), cards)
    return tuple(_conflicts(placement, cards, hero))


def maximal_selections(
    items: LoadoutChoice, cards: CardDatabase, hero: CardKey
) -> tuple[Counter[CardKey], ...]:
    """Return every inclusion-maximal selection of ``items`` that fits ``hero``.

    A selection is a sub-multiset of ``items`` whose items fit the slots all
    at once (``choice_conflicts`` is empty); it is maximal when no other such
    selection holds it plus more. Several maximal selections mean a real
    choice (two head pieces, a 2H weapon or two 1H ones); one means the items
    settle themselves, as in ``derive_default``. The empty selection is
    returned only when nothing fits at all. Sorted by their sorted keys.
    A legal loadout holds at most one item per zone plus the hand items, so
    only selections up to that size are tried.

    Raises:
        DefaultLoadoutError: counts below 1 or keys that are not loadout items.
        UnknownCardError: unknown cards.
        ValueError: ``hero`` is not a hero.

    """
    counts = _counts(items, "items")
    _place(counts, cards)  # rejects keys that are not loadout items
    cap = len(EquipZone) + slot_rules(cards.get(hero)).weapon_zones + 1
    legal: list[Counter[CardKey]] = []
    for size in range(min(cap, counts.total()) + 1):
        for combo in itertools.combinations_with_replacement(sorted(counts), size):
            pick = Counter(combo)
            if pick <= counts and not _conflicts(_place(pick, cards), cards, hero):
                legal.append(pick)
    maximal = [s for s in legal if not any(s != t and s <= t for t in legal)]
    return tuple(sorted(maximal, key=lambda s: sorted(s.elements())))


def place(loadout: Loadout, key: CardKey, cards: CardDatabase) -> Loadout:
    """Return ``loadout`` with ``key`` added where its card data puts it.

    A weapon, off-hand item or quiver goes into the hands, zone-less modular
    equipment into the modular items, other equipment into its zone slot.
    The result may be illegal (``validate`` says); only a zone slot that is
    already filled cannot take another item.

    Raises:
        DefaultLoadoutError: ``key`` is not loadout equipment or a weapon, or
            its zone slot is already filled.
        UnknownCardError: unknown card.

    """
    card = cards.get(key)
    if not is_loadout_item(card):
        msg = f"{key} is not loadout equipment or a weapon"
        raise DefaultLoadoutError(msg)
    if card.hand_use is not None:
        return replace(loadout, hands=(*loadout.hands, key))
    if card.equip_zone is None:
        return replace(loadout, modular=(*loadout.modular, key))
    if loadout.zone(card.equip_zone) is not None:
        msg = f"the {card.equip_zone.value} slot already holds an item"
        raise DefaultLoadoutError(msg)
    return loadout.with_zone(card.equip_zone, key)


def hands_after_adding(
    held: Iterable[CardKey], key: CardKey, cards: CardDatabase, hero: CardKey
) -> tuple[CardKey, ...]:
    """Return the hand items after equipping ``key`` on top of ``held``.

    As few held items as possible give way; among equally small sets the
    rightmost (last in sorted key order, the order the app lists them) go.

    Raises:
        ValueError: ``key`` can't be in the hands of ``hero`` even alone.

    """
    if validate(Loadout(hands=(key,)), cards, hero):
        msg = f"{key} can't be equipped by {hero}"
        raise ValueError(msg)
    ordered = sorted(held)
    positions = range(len(ordered) - 1, -1, -1)
    for size in range(len(ordered) + 1):
        for gone in itertools.combinations(positions, size):
            kept = [k for index, k in enumerate(ordered) if index not in gone]
            hands = Loadout(hands=(*kept, key))
            if not validate(hands, cards, hero):
                return hands.hands
    msg = "dropping every held item always leaves a legal hand"
    raise AssertionError(msg)
