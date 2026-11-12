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
unfilled head/chest/arms/legs slot automatically (``assign_modular``); more
modular items than free zones is an error. Deck equipment (Evo Action/Instant)
and back faces are not loadout items.

``empty_slot_flags`` warns when a slot is left empty although an available
card could legally fill it. ``derive_default`` turns the main deck's equipment
into the default loadout (``DerivedLoadout``), or reports the overflowing slots
(``NeedsChoice``) so the user can pick one.
"""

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
CHOICE_DROPPED = "loadout.choice_dropped"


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

    def with_zone(self, zone: EquipZone, key: CardKey | None) -> Loadout:
        """Return a copy with ``key`` in the ``zone`` slot (``None`` empties it)."""
        slots = {z: self.zone(z) for z in EquipZone} | {zone: key}
        return Loadout(
            slots[EquipZone.HEAD],
            slots[EquipZone.CHEST],
            slots[EquipZone.ARMS],
            slots[EquipZone.LEGS],
            self.hands,
            self.modular,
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
        if not _is_loadout_item(card):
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


def _empty_slot_flag(slot: str, candidates: set[CardKey]) -> Flag:
    cards = sorted(candidates)
    return Flag.create(
        FlagLevel.WARNING,
        EMPTY_SLOT,
        f"{slot} slot is left empty, but {', '.join(map(str, cards))} could fill it",
        slot,
        condition={"slot": slot, "candidates": cards},
    )


def _is_legal(loadout: Loadout, cards: CardDatabase, hero: CardKey) -> bool:
    return not validate(loadout, cards, hero)


def empty_slot_flags(
    loadout: Loadout,
    pool: Mapping[CardKey, int],
    cards: CardDatabase,
    hero: CardKey,
) -> FlagSet:
    """Warn about slots left empty that an available card could legally fill.

    ``pool`` is the equipment available to the loadout with copy counts (the
    main equipment for the default loadout; decklist plus sideboard equipment
    for a matchup, T42). A copy is available when the pool holds more copies
    than the loadout uses; pool keys that are not loadout items, and counts
    below 1, are ignored, so a whole sideboard can be passed. A candidate fills
    a slot only if the loadout stays legal (``validate``) with it added, so
    hand rules and hero exceptions apply: a 2H weapon never fills the free hand
    beside an off-hand item.

    Slots: a hand slot is empty when the hands use fewer slots than the hero
    has (a quiver missing beside a bow is not an empty slot). Modular items take free zones first (``assign_modular``); when a zone
    is still unfilled afterwards, each zone without an explicit item gets the
    available equipment for that zone, and each zone left over after the
    modular assignment gets the available modular items too.

    Returns one WARNING ``loadout.empty_slot`` per slot (subject = zone name or
    ``"hands"``; condition = slot plus sorted distinct candidates, so an
    acknowledgment holds until the candidates change). An illegal loadout gets
    no warnings (its errors come first).
    """
    if not _is_legal(loadout, cards, hero):
        return FlagSet()
    spare = Counter(pool) - Counter(loadout.items)
    candidates: dict[str, set[CardKey]] = {}
    open_zones = loadout.free_zones[len(loadout.modular) :]
    held = [cards.get(key) for key in loadout.hands]
    uses = [(card.hand_use, card) for card in held if card.hand_use is not None]
    hands_open = _hand_cost(uses) < slot_rules(cards.get(hero)).weapon_zones
    for key in sorted(spare):
        card = cards.get(key)
        if not _is_loadout_item(card):
            continue
        if card.hand_use is not None:
            added = replace(loadout, hands=(*loadout.hands, key))
            slots = [HANDS_SUBJECT] if hands_open else []
        elif card.equip_zone is not None:
            if not open_zones or loadout.zone(card.equip_zone) is not None:
                continue
            added = loadout.with_zone(card.equip_zone, key)
            slots = [card.equip_zone.value]
        else:
            added = replace(loadout, modular=(*loadout.modular, key))
            slots = [zone.value for zone in open_zones]
        if slots and _is_legal(added, cards, hero):
            for slot in slots:
                candidates.setdefault(slot, set()).add(key)
    return FlagSet(_empty_slot_flag(slot, keys) for slot, keys in candidates.items())


# --- Default loadout derivation (T13) ---------------------------------------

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
    ``dropped`` and ``flags`` are as in ``DerivedLoadout``: a saved choice
    that no longer fits (stale or illegal) also ends here.
    """

    options: tuple[LoadoutConflict, ...]
    fixed: tuple[CardKey, ...]
    dropped: tuple[CardKey, ...] = ()
    flags: FlagSet = field(default_factory=FlagSet)


@dataclass(frozen=True, slots=True)
class DerivedLoadout:
    """A derived default loadout with its flags.

    ``flags`` holds ``loadout.empty_slot`` warnings (see ``empty_slot_flags``,
    pool = the main equipment) and, when a saved choice named cards no longer
    in the main equipment, one ``loadout.choice_dropped`` info flag.
    ``dropped`` lists those dropped choice keys (sorted, with repeats for
    excess copies) so the caller can update or forget the stored choice.
    """

    loadout: Loadout
    flags: FlagSet = field(default_factory=FlagSet)
    dropped: tuple[CardKey, ...] = ()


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


def derive_default(
    main_equipment: LoadoutChoice,
    cards: CardDatabase,
    hero: CardKey,
    choice: LoadoutChoice | None = None,
) -> DerivedLoadout | NeedsChoice:
    """Derive ``hero``'s default loadout from the main deck's equipment.

    ``main_equipment`` is ``DeckList.default_loadout`` and ``hero`` is
    ``DeckList.hero`` (its slot exceptions apply). Each key goes where its card
    data says: its zone slot, the hands, or the modular items.

    Without a ``choice``: a ``DerivedLoadout`` of all the main equipment when
    it passes ``validate``, else ``NeedsChoice`` describing each overflowing
    slot group.

    With a ``choice`` (the saved selection, normally a sub-multiset of
    ``main_equipment``): keys and excess copies no longer in the main equipment
    (a stale choice after a sync) are dropped and reported (``dropped`` plus a
    ``loadout.choice_dropped`` info flag). If the rest is legal, it alone forms
    the loadout, even when the main equipment would fit without a choice (the
    user may leave an item out on purpose; ``loadout.empty_slot`` warnings
    point that out). Otherwise the result is ``NeedsChoice`` for the full main
    equipment, carrying the dropped keys and flag.

    Raises ``DefaultLoadoutError`` for counts below 1 and for main-equipment
    keys that are not loadout items (dropped choice keys are not looked up);
    ``UnknownCardError`` for unknown cards; ``ValueError`` when ``hero`` is not
    a hero. The result is deterministic.
    """
    equipment = _counts(main_equipment, "main equipment")
    full = _place(equipment, cards)
    dropped: tuple[CardKey, ...] = ()
    if choice is not None:
        chosen = _counts(choice, "choice")
        dropped = tuple(sorted((chosen - equipment).elements()))
        placement = _place(chosen & equipment, cards)
        if not _conflicts(placement, cards, hero):
            loadout = placement.loadout()
            flags = empty_slot_flags(loadout, equipment, cards, hero)
            return DerivedLoadout(loadout, flags | _dropped_flags(dropped), dropped)
    conflicts = _conflicts(full, cards, hero)
    if not conflicts:
        loadout = full.loadout()
        flags = empty_slot_flags(loadout, equipment, cards, hero)
        return DerivedLoadout(loadout, flags | _dropped_flags(dropped), dropped)
    contested = {key for conflict in conflicts for key in conflict.candidates}
    fixed = tuple(key for key in sorted(equipment.elements()) if key not in contested)
    return NeedsChoice(tuple(conflicts), fixed, dropped, _dropped_flags(dropped))
