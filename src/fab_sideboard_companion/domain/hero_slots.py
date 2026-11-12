"""Hero text that changes the loadout slots (weapon zones, equipping weapons).

The hand slots of ``Loadout`` are the hero's weapon zones (CR: a weapon zone
holds a weapon or off-hand equipment; a two-handed weapon needs two). Most heroes
have two. A few heroes' functional text changes that; ``HERO_SLOT_EXCEPTIONS``
lists them explicitly, keyed by the exact hero name, together with the phrase
of the card text each exception is based on (the slow test
``tests/domain/test_hero_slots.py`` checks the phrase against the pinned
``card.json``, so a card-data update that rewords a hero fails loudly).

Only effects that clearly change the *starting* loadout are applied:

* Kayo (all four versions): one weapon zone, so no two-handed weapon and at most
  one one-handed or off-hand item.
* Bolfar, Bear Hands: can't equip weapons (off-hand equipment and quivers are
  equipment, not weapons, and stay allowed).

Hero text that equips or swaps equipment during the game (Taylor, Frankie,
Cindra, Enigma, ...) does not change the default loadout and is not modelled.
"""

from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fab_sideboard_companion.domain.cards import Card

HAND_SLOTS = 2
"""Number of hand slots (weapon zones) of a hero without an exception."""


@dataclass(frozen=True, slots=True)
class SlotRules:
    """The loadout slots a hero has.

    ``weapon_zones`` is the number of hand slots; ``weapons_allowed`` is False
    when the hero can't equip weapons at all. ``phrase`` is the hero text the
    rules come from (empty for the default rules); messages quote it.
    """

    weapon_zones: int = HAND_SLOTS
    weapons_allowed: bool = True
    phrase: str = ""


DEFAULT_SLOT_RULES = SlotRules()
"""Two hand slots, weapons allowed."""

_ONE_WEAPON_ZONE = "You have 1 weapon zone."
_STARTS_WITH_ONE_WEAPON_ZONE = "You start the game with 1 weapon zone."
_CANT_EQUIP_WEAPONS = "You can't equip weapons."

HERO_SLOT_EXCEPTIONS: Mapping[str, SlotRules] = MappingProxyType(
    {
        "Kayo": SlotRules(weapon_zones=1, phrase=_ONE_WEAPON_ZONE),
        "Kayo, Armed and Dangerous": SlotRules(weapon_zones=1, phrase=_ONE_WEAPON_ZONE),
        "Kayo, Strong-arm": SlotRules(
            weapon_zones=1, phrase=_STARTS_WITH_ONE_WEAPON_ZONE
        ),
        "Kayo, Underhanded Cheat": SlotRules(
            weapon_zones=1, phrase=_STARTS_WITH_ONE_WEAPON_ZONE
        ),
        "Bolfar, Bear Hands": SlotRules(
            weapons_allowed=False, phrase=_CANT_EQUIP_WEAPONS
        ),
    }
)
"""Heroes whose text changes their slots, by exact hero name (card.json v8.2.0)."""


def slot_rules(hero: Card) -> SlotRules:
    """Return the slot rules of ``hero`` (``DEFAULT_SLOT_RULES`` for most).

    Raises:
        ValueError: if ``hero`` is not a hero card.

    """
    if not hero.is_hero:
        msg = f"{hero.key} is not a hero"
        raise ValueError(msg)
    return HERO_SLOT_EXCEPTIONS.get(hero.key.name, DEFAULT_SLOT_RULES)
