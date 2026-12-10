"""The one order equipment and weapons are listed in (the PDF, new screens).

Owner decision: by group (``LoadoutGroup``: weapons first, Modular equipment
last), then by name. Pitch is no tie-breaker (equipment and weapons have none),
so cards with the same name keep the order they are given in: sort input that
is already in card key order to stay deterministic. Deck equipment is a deck
card and is listed with the deck cards, not here.
"""

from enum import IntEnum
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import EquipZone, HandUse

if TYPE_CHECKING:
    from fab_sideboard_companion.domain.cards import Card


class LoadoutGroup(IntEnum):
    """The groups equipment and weapons are listed in, in list order."""

    WEAPON = 0
    OFF_HAND = 1
    """Off-hand equipment, perched companions too."""
    QUIVER = 2
    HEAD = 3
    CHEST = 4
    ARMS = 5
    LEGS = 6
    MODULAR = 7
    """Equipment without a zone or hand slot (zone-less Modular), and the rest."""


_HAND_GROUPS = {
    HandUse.OFF_HAND: LoadoutGroup.OFF_HAND,
    HandUse.QUIVER: LoadoutGroup.QUIVER,
}
_ZONE_GROUPS = {
    EquipZone.HEAD: LoadoutGroup.HEAD,
    EquipZone.CHEST: LoadoutGroup.CHEST,
    EquipZone.ARMS: LoadoutGroup.ARMS,
    EquipZone.LEGS: LoadoutGroup.LEGS,
}


def loadout_group(card: Card) -> LoadoutGroup:
    """Return the group a piece of equipment or a weapon is listed in.

    A weapon is a weapon whatever else it has (also without a hand use); a hand
    slot comes before a zone, as for icons (``domain/icons.py``).
    """
    if card.is_weapon:
        return LoadoutGroup.WEAPON
    if card.hand_use is not None and card.hand_use in _HAND_GROUPS:
        return _HAND_GROUPS[card.hand_use]
    if card.equip_zone is not None:
        return _ZONE_GROUPS[card.equip_zone]
    return LoadoutGroup.MODULAR


def loadout_order(card: Card) -> tuple[LoadoutGroup, str]:
    """Return the sort key of a piece of equipment or a weapon: group, name."""
    return loadout_group(card), card.key.name
