"""The loadout: equipment and weapons in their zones, and slot validation.

Slots (spec "Equipment zones"): one item each in head, chest, arms and legs,
and two hand slots. Hand rules:

* a two-handed (2H) weapon fills both hand slots; one-handed (1H) weapons and
  off-hand items fill one each;
* a quiver (``HandUse.QUIVER``) fills one hand slot, except that one quiver
  may sit beside a 2H bow without needing a slot (the owner's exception to "2H
  fills both hands"); at most one quiver is ever equipped. The Ranger class
  restriction is not checked (decklist legality is Fabrary's job).

Modular zone-less equipment (``equip_zone is None`` and ``hand_use is None``,
e.g. ``Adaptive Plating``) is held apart in ``Loadout.modular`` and takes an
unfilled head/chest/arms/legs slot automatically (``assign_modular``); more
modular items than free zones is an error. Deck equipment (Evo Action/Instant)
and back faces are not loadout items.

``derive_default`` turns the main deck's equipment into the default loadout,
or reports the overflowing slots (``NeedsChoice``) so the user can pick one.
"""

from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import EquipZone, FlagLevel, HandUse
from fab_sideboard_companion.domain.flags import Flag, FlagSet

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card, CardKey

HAND_SLOTS = 2
"""Number of hand slots."""

HANDS_SUBJECT = "hands"
MODULAR_SUBJECT = "modular"

NOT_LOADOUT_ITEM = "loadout.not_loadout_item"
WRONG_ZONE = "loadout.wrong_zone"
ZONE_OVERFULL = "loadout.zone_overfull"
HANDS_OVERFULL = "loadout.hands_overfull"
TOO_MANY_QUIVERS = "loadout.too_many_quivers"
MODULAR_OVERFLOW = "loadout.modular_overflow"


@dataclass(frozen=True, slots=True)
class Loadout:
    """An equipped loadout: zone slots, hand items and modular items.

    ``head``/``chest``/``arms``/``legs`` hold at most one key each (a slot can
    hold a modular item too, if a rule placed it there). ``hands`` holds the
    weapons, off-hand items and quivers in the hand slots (a 2H weapon is listed
    once; it fills both slots). ``modular`` holds zone-less modular equipment
    that ``assign_modular`` places into free zone slots. ``hands`` and
    ``modular`` are sorted on construction, so equality ignores their order.
    A ``Loadout`` can hold an illegal configuration; ``validate`` reports it.
    """

    head: CardKey | None = None
    chest: CardKey | None = None
    arms: CardKey | None = None
    legs: CardKey | None = None
    hands: tuple[CardKey, ...] = field(default=())
    modular: tuple[CardKey, ...] = field(default=())

    def __post_init__(self) -> None:
        """Normalize ``hands`` and ``modular`` to sorted tuples."""
        object.__setattr__(self, "hands", tuple(sorted(self.hands)))
        object.__setattr__(self, "modular", tuple(sorted(self.modular)))

    def zone(self, zone: EquipZone) -> CardKey | None:
        """Return the key in an equipment zone slot (``None`` when empty)."""
        return getattr(self, zone.value)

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


def assign_modular(loadout: Loadout) -> ModularAssignment:
    """Place modular items into free zones, deterministically.

    Items in sorted key order take free zones in zone order (head, chest,
    arms, legs); what does not fit is ``unplaced``.
    """
    free = loadout.free_zones
    placed = tuple(zip(loadout.modular, free, strict=False))
    return ModularAssignment(placed, loadout.modular[len(placed) :])


def _is_loadout_item(card: Card) -> bool:
    return card.counts_toward_decklist and (card.is_equipment or card.is_weapon)


def _is_modular(card: Card) -> bool:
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
        if not _is_loadout_item(card):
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


def _validate_hands(loadout: Loadout, cards: CardDatabase) -> list[Flag]:
    flags: list[Flag] = []
    uses: list[tuple[HandUse, Card]] = []
    for key in loadout.hands:
        card = cards.get(key)
        if not _is_loadout_item(card):
            flags.append(_not_loadout_flag(key, HANDS_SUBJECT))
        elif card.hand_use is None:
            flags.append(_wrong_zone_flag(key, HANDS_SUBJECT, _describe(card)))
        else:
            uses.append((card.hand_use, card))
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
    if _hand_cost(uses) > HAND_SLOTS:
        flags.append(
            Flag.create(
                FlagLevel.ERROR,
                HANDS_OVERFULL,
                "hands hold one two-handed weapon or up to two one-handed or "
                f"off-hand items (a quiver may join a bow): "
                f"{', '.join(map(str, held))}",
                HANDS_SUBJECT,
                condition={"cards": held},
            )
        )
    return flags


def _validate_modular(loadout: Loadout, cards: CardDatabase) -> list[Flag]:
    flags: list[Flag] = []
    for key in loadout.modular:
        card = cards.get(key)
        if not _is_loadout_item(card):
            flags.append(_not_loadout_flag(key, MODULAR_SUBJECT))
        elif not _is_modular(card):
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


def validate(loadout: Loadout, cards: CardDatabase) -> FlagSet:
    """Check the loadout's slots and return error flags (empty when legal).

    Codes: ``loadout.not_loadout_item`` (deck equipment, deck cards, back
    faces, ...), ``loadout.wrong_zone`` (a card in a slot its card data does
    not allow), ``loadout.zone_overfull`` (two items for one zone),
    ``loadout.hands_overfull``, ``loadout.too_many_quivers`` and
    ``loadout.modular_overflow``. Unknown cards raise ``UnknownCardError``.
    Whether the items are in the decklist is not checked here.
    """
    checks: Iterable[list[Flag]] = (
        _validate_zones(loadout, cards),
        _validate_hands(loadout, cards),
        _validate_modular(loadout, cards),
    )
    return FlagSet(flag for group in checks for flag in group)


# --- Default loadout derivation (T13) ---------------------------------------

type LoadoutChoice = Mapping[CardKey, int]
"""A chosen default loadout: the selected main-equipment keys with copy counts.

A multiset of keys is enough: card data puts every key in exactly one place
(its zone, the hands or the modular items), so it is stored as (key, count)
rows like a decklist zone. ``Counter(loadout.items)`` turns a ``Loadout`` into
a choice.
"""


class DefaultLoadoutError(ValueError):
    """Main equipment or a default-loadout choice that cannot be used."""


@dataclass(frozen=True, slots=True)
class LoadoutConflict:
    """One overflowing slot group of the main equipment.

    ``subject`` is a zone name (``"head"``, ...), ``"hands"`` or
    ``"modular"``, like flag subjects. ``candidates`` are the competing keys
    (sorted, with repeats for copies); ``flags`` explain the overflow. For
    ``"modular"`` the candidates are the modular items plus every zoned item,
    since leaving a zone empty also makes room for a modular item.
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
    """

    options: tuple[LoadoutConflict, ...]
    fixed: tuple[CardKey, ...]


@dataclass(frozen=True, slots=True)
class _Placement:
    zones: dict[EquipZone, list[CardKey]]
    hands: list[CardKey]
    modular: list[CardKey]

    def loadout(self) -> Loadout:
        """Build the loadout, keeping the first candidate of each zone."""
        firsts = {zone.value: keys[0] for zone, keys in self.zones.items()}
        return Loadout(**firsts, hands=tuple(self.hands), modular=tuple(self.modular))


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
        if not _is_loadout_item(card):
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


def _conflicts(placement: _Placement, cards: CardDatabase) -> list[LoadoutConflict]:
    conflicts = [
        LoadoutConflict(
            zone.value, tuple(keys), FlagSet([_zone_overfull_flag(zone, keys)])
        )
        for zone in EquipZone
        if len(keys := placement.zones.get(zone, [])) > 1
    ]
    flags = validate(placement.loadout(), cards)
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


def derive_default(
    main_equipment: LoadoutChoice,
    cards: CardDatabase,
    choice: LoadoutChoice | None = None,
) -> Loadout | NeedsChoice:
    """Derive the default loadout from the main deck's equipment and weapons.

    ``main_equipment`` is ``DeckList.default_loadout``. Each key goes where its
    card data says: its zone slot, the hands, or the modular items. Without a
    ``choice``, the result is that ``Loadout`` when it passes ``validate``, or
    ``NeedsChoice`` describing each overflowing slot group. With a ``choice``
    (a sub-multiset of ``main_equipment``), the chosen keys alone form the
    loadout, which must be legal. Raises ``DefaultLoadoutError`` for a choice
    that is not part of the main equipment or does not fit, for counts below 1
    and for keys that are not loadout items; ``UnknownCardError`` for unknown
    cards. The result is deterministic.
    """
    equipment = _counts(main_equipment, "main equipment")
    if choice is None:
        placement = _place(equipment, cards)
        conflicts = _conflicts(placement, cards)
        if not conflicts:
            return placement.loadout()
        contested = {key for conflict in conflicts for key in conflict.candidates}
        fixed = tuple(
            key for key in sorted(equipment.elements()) if key not in contested
        )
        return NeedsChoice(tuple(conflicts), fixed)
    chosen = _counts(choice, "choice")
    if missing := chosen - equipment:
        msg = (
            "the default-loadout choice is not part of the main equipment: "
            f"{', '.join(map(str, sorted(missing.elements())))}"
        )
        raise DefaultLoadoutError(msg)
    placement = _place(chosen, cards)
    if conflicts := _conflicts(placement, cards):
        problems = "; ".join(f.message for c in conflicts for f in c.flags)
        msg = f"the default-loadout choice does not fit the slots: {problems}"
        raise DefaultLoadoutError(msg)
    return placement.loadout()
