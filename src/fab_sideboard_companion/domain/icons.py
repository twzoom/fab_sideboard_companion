"""Icons for equipment and weapons, picked from card data.

One icon per equipment zone (head, chest, arms, legs), per hand item that is
not a weapon (off-hand, quiver, perched companion), for zone-less Modular
equipment, per weapon subtype in the card data (25 subtypes), an
empty-hands icon and a fallback. The art is from game-icons.net (CC BY 3.0),
one unchanged SVG file each in ``icon_art/`` beside its ``ATTRIBUTION.md`` and
``LICENSE.txt``; only the path data is read, and the app and the PDF fill it
with ``currentColor``, so it follows Streamlit's light and dark text color.
``CREDIT`` is the attribution the app shows. Nothing is fetched at runtime and
no game art is used.

``icon_for(card)`` derives the icon from the real ``Card`` (weapon subtype,
``is_perched``, ``hand_use``, ``equip_zone``, Modular); ``slot_label(card)``
names where the card goes, for the split editor's Slot column. The app
imports these names through ``ui/icons.py``; the PDF imports them from here.
"""

import re
from pathlib import Path
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import HandUse

if TYPE_CHECKING:
    from fab_sideboard_companion.domain.cards import Card

ART_DIR = Path(__file__).with_name("icon_art")
"""One ``<name>.svg`` per icon: one filled path on a 512x512 canvas."""

VIEW_BOX = "0 0 512 512"

CREDIT = (
    "Icons by Lorc, Delapouite, Sbed, Zajkonur, Skoll and John Colburn from "
    "[game-icons.net](https://game-icons.net), "
    "[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/), recolored."
)
"""The icons' attribution as Markdown (their license asks for it)."""

_PATH_DATA = re.compile(r' d="([^"]+)"')


def _load(*names: str) -> dict[str, str]:
    """Read each icon's file and join its paths into one path."""
    found = {}
    for name in names:
        text = (ART_DIR / f"{name}.svg").read_text(encoding="utf-8")
        found[name] = " ".join(_PATH_DATA.findall(text))
    return found


EQUIPMENT_ICONS: dict[str, str] = _load(
    "head",
    "chest",
    "arms",
    "legs",
    "off-hand",
    "quiver",
    "companion",
    "modular",
    "hands",
    "unknown",
)
"""Equipment card types (and the empty-hands and fallback icons)."""

WEAPON_ICONS: dict[str, str] = _load(
    "axe",
    "book",
    "bow",
    "brush",
    "cannon",
    "claw",
    "club",
    "dagger",
    "fiddle",
    "flail",
    "gun",
    "hammer",
    "log",
    "lute",
    "orb",
    "pistol",
    "polearm",
    "rock",
    "scepter",
    "scroll",
    "scythe",
    "shears",
    "staff",
    "sword",
    "wrench",
)
"""Every weapon subtype in the card data (a slow test checks it)."""

ICONS = EQUIPMENT_ICONS | WEAPON_ICONS


def svg(name: str, *, size: int = 24) -> str:
    """Return the icon as an inline SVG (the fallback for an unknown name)."""
    path = ICONS.get(name, ICONS[UNKNOWN])
    return (
        f'<svg width="{size}" height="{size}" viewBox="{VIEW_BOX}" '
        'fill="currentColor" style="vertical-align:-6px;margin-right:6px" '
        f'role="img" aria-label="{name}"><title>{name}</title>'
        f'<path d="{path}"/></svg>'
    )


UNKNOWN = "unknown"
HANDS = "hands"

NOT_SUBTYPES = frozenset({"weapon", "1h", "2h", "equipment", "generic", "token"})
"""Type-line words of a weapon that are not its subtype (besides class/talent)."""

_HAND_ICONS = {HandUse.OFF_HAND: "off-hand", HandUse.QUIVER: "quiver"}


def weapon_subtypes(card: Card) -> frozenset[str]:
    """Return a weapon's subtypes ("sword", "bow", ...); empty for other cards."""
    if not card.is_weapon:
        return frozenset()
    return card.types - card.classes - card.talents - NOT_SUBTYPES


def icon_for(card: Card) -> str:
    """Return the icon name of a piece of equipment or a weapon.

    A weapon gets its subtype's icon (the first in name order with one, e.g.
    "axe" for an axe/hammer); a perched companion "companion"; a quiver or an
    off-hand item theirs; zoned equipment its zone; zone-less Modular
    equipment "modular"; anything else ``UNKNOWN``.
    """
    if card.is_weapon:
        found = sorted(weapon_subtypes(card) & WEAPON_ICONS.keys())
        return found[0] if found else UNKNOWN
    if card.is_perched:
        return "companion"
    if card.hand_use is not None:
        return _HAND_ICONS.get(card.hand_use, UNKNOWN)
    if card.equip_zone is not None:
        return card.equip_zone.value
    if card.is_equipment:
        return "modular"
    return UNKNOWN


def slot_label(card: Card) -> str:
    """Return where a loadout card goes: "head", "2H weapon", "off-hand", ...

    "" for a card that is not loadout equipment or a weapon.
    """
    if card.is_weapon:
        return "2H weapon" if card.hand_use is HandUse.TWO_HANDED else "1H weapon"
    if not card.is_equipment:
        return ""
    if card.is_perched:
        return "off-hand (companion)"
    if card.hand_use is not None:
        return _HAND_ICONS.get(card.hand_use, card.hand_use.value)
    if card.equip_zone is not None:
        return card.equip_zone.value
    return "modular"
