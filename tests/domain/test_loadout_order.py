"""Tests for the listing order of equipment and weapons (``domain/loadout_order.py``)."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import EquipZone, HandUse, Pitch
from fab_sideboard_companion.domain.loadout_order import (
    LoadoutGroup,
    loadout_group,
    loadout_order,
)
from tests.factories import make_card

if TYPE_CHECKING:
    from fab_sideboard_companion.domain.cards import Card


def gear(name: str, *types: str, **overrides: object) -> Card:
    return make_card(name, Pitch.WHITE, types=frozenset(types), **overrides)


def weapon(name: str, *types: str, hand_use: HandUse | None = None) -> Card:
    return gear(name, "weapon", *types, hand_use=hand_use)


def zoned(name: str, zone: EquipZone, *types: str) -> Card:
    return gear(name, "equipment", zone.value, *types, equip_zone=zone)


def held(name: str, use: HandUse, *types: str, **overrides: object) -> Card:
    return gear(name, *types, hand_use=use, **overrides)


def test_groups_in_list_order() -> None:
    cards = [
        gear("A Modular", "equipment", "modular"),
        zoned("B Legs", EquipZone.LEGS),
        zoned("C Arms", EquipZone.ARMS),
        zoned("D Chest", EquipZone.CHEST),
        zoned("E Head", EquipZone.HEAD),
        held("F Quiver", HandUse.QUIVER, "equipment", "quiver"),
        held("G Shield", HandUse.OFF_HAND, "equipment", "off-hand"),
        weapon("Z Sword", "sword", "1h", hand_use=HandUse.ONE_HANDED),
    ]
    found = [card.key.name for card in sorted(cards, key=loadout_order)]
    assert found == [
        "Z Sword",
        "G Shield",
        "F Quiver",
        "E Head",
        "D Chest",
        "C Arms",
        "B Legs",
        "A Modular",
    ]


def test_by_name_within_a_group() -> None:
    cards = [
        weapon("Sword", "sword", "1h", hand_use=HandUse.ONE_HANDED),
        weapon("Axe", "axe", "2h", hand_use=HandUse.TWO_HANDED),
        weapon("Bow", "bow", "2h", hand_use=HandUse.TWO_HANDED),
    ]
    found = [card.key.name for card in sorted(cards, key=loadout_order)]
    assert found == ["Axe", "Bow", "Sword"]


def test_weapon_without_hand_use_is_a_weapon() -> None:
    assert loadout_group(weapon("Odd Weapon", "sword")) is LoadoutGroup.WEAPON


def test_weapon_with_several_subtypes_is_a_weapon() -> None:
    card = weapon("Axe Hammer", "axe", "hammer", "off-hand", hand_use=HandUse.OFF_HAND)
    assert loadout_group(card) is LoadoutGroup.WEAPON


def test_perched_companion_is_off_hand() -> None:
    card = held(
        "Companion",
        HandUse.OFF_HAND,
        "companion",
        "off-hand",
        "ally",
        keywords=frozenset({"perched"}),
    )
    assert card.is_perched
    assert loadout_group(card) is LoadoutGroup.OFF_HAND


def test_hand_slot_before_zone() -> None:
    card = held(
        "Both",
        HandUse.QUIVER,
        "equipment",
        "quiver",
        "head",
        equip_zone=EquipZone.HEAD,
    )
    assert loadout_group(card) is LoadoutGroup.QUIVER


def test_zone_with_other_subtypes() -> None:
    card = zoned("Evo Helm", EquipZone.HEAD, "evo", "mechanologist")
    assert loadout_group(card) is LoadoutGroup.HEAD


def test_pitch_is_no_tie_breaker() -> None:
    blue = make_card("Same", Pitch.BLUE, types=frozenset({"equipment"}))
    red = make_card("Same", Pitch.RED, types=frozenset({"equipment"}))
    assert loadout_order(blue) == loadout_order(red)
    assert sorted([blue, red], key=loadout_order) == [blue, red]
