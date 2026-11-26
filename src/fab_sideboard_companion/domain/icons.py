"""Placeholder line-art icons for equipment and weapons, picked from card data.

One icon per equipment zone (head, chest, arms, legs), per hand item that is
not a weapon (off-hand, quiver, perched companion), for zone-less Modular
equipment, per weapon subtype in the card data (25 subtypes), an
empty-hands icon and a fallback. Each is a 16x16 inline SVG drawn with
``currentColor``, so it follows Streamlit's light and dark text color; nothing
is fetched at runtime and no game art is used. The art is a placeholder (owner:
final art is a later task).

``icon_for(card)`` derives the icon from the real ``Card`` (weapon subtype,
``is_perched``, ``hand_use``, ``equip_zone``, Modular); ``slot_label(card)``
names where the card goes, for the split editor's Slot column. The app
imports these names through ``ui/icons.py``; the PDF imports them from here.
"""

from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import HandUse

if TYPE_CHECKING:
    from fab_sideboard_companion.domain.cards import Card

EQUIPMENT_ICONS: dict[str, str] = {
    "head": "M3 12V9a5 5 0 0 1 10 0v3z M3 9.5h10 M6.5 12v2 M9.5 12v2",
    "chest": ("M5 2 2 4v4l2 1v5h8V9l2-1V4l-3-2c0 1.5-1 2.5-3 2.5S5 3.5 5 2z M8 4.5V14"),
    "arms": "M4 14V7h8v7z M5 7V3 M7 7V2 M9 7V2 M11 7V3.5 M4 10h8",
    "legs": "M5 2h4v8l4 2v2H5z M5 6h4",
    "off-hand": "M8 1.5l5.5 2v4c0 3.5-2.5 6-5.5 7-3-1-5.5-3.5-5.5-7v-4z",
    "quiver": "M5 6h6l-1 8H6z M6 6 4.5 2 M8 6V1.5 M10 6l1.5-4",
    "companion": (
        "M3 9c2-4 7-5 10-3l-2 1 1 3c-3 1-6 1-9-1z M10.5 6.5h.01 M6 12l-1 2.5 M9 12v2.5"
    ),
    "modular": "M2.5 2.5h11v11h-11z M8 5v6 M5 8h6",
    "hands": "M5 14V8L3.5 5.5 5 5l1.5 2V2.5h1.5V7V2h1.5v5V3h1.5v6l-1 5z",
    "unknown": (
        "M8 1.5a6.5 6.5 0 1 0 .01 0z M6.3 6a1.8 1.8 0 1 1 2.4 1.7c-.5.2-.7.6-.7 "
        "1.1v.7 M8 11v.5"
    ),
}
"""Equipment card types (and the empty-hands and fallback icons)."""

WEAPON_ICONS: dict[str, str] = {
    "axe": "M4 14 11 3 M9.5 2c3 0 5 2 4.5 5.5L10.2 5.5z",
    "book": "M2 3h5c1 0 1 1 1 1v10s0-1-1-1H2z M14 3H9c-1 0-1 1-1 1v10s0-1 1-1h5z",
    "bow": "M4 1.5c7 2 7 11 0 13 M4 1.5v13 M4 8h9 M11 6l2 2-2 2",
    "brush": (
        "M12 1.5l2.5 2.5-6 6-2.5-2.5z M6 7.5c-2 0-3 1.5-3 3s-1 2.5-1 2.5c3 0 5-1 5-3"
    ),
    "cannon": "M2 9l10-4.5 1.5 3.2L3.5 12z M5.5 11.5a2 2 0 1 0 .01 0z",
    "claw": "M3.5 14c0-5 2-8 5-11 M6.5 14.5c0-5 2-8 5-11 M9.5 14.5c0-4 1.5-6.5 4-8.5",
    "club": "M3 14l5-6 M8 8c-1.5-3 .5-6.5 3.5-6s2.5 4 0 6.5z",
    "dagger": "M12.5 3.5 7 9 M5.5 7.5l3 3 M7 9l-3 3 M12.5 3.5l-.5 2",
    "fiddle": (
        "M8 1v4.5 M6 5.5h4l-1 2 2 1v3.5c0 1.5-1 2.5-3 2.5s-3-1-3-2.5V8.5l2-1z"
        " M2 13 13 3"
    ),
    "flail": "M2.5 14 6 10.5 M6 10.5l1.5-2 1-1 M11.5 3a2.5 2.5 0 1 0 .01 0z",
    "gun": "M1.5 5.5h13v3h-7l-1 5H3.5l1-5h-3z M8 8.5v2",
    "hammer": "M4 14l6-8.5 M7.5 2.5 14 6l-1.5 2.5L6 5z",
    "log": "M2.5 5.5h9.5a2.5 2.5 0 0 1 0 5H2.5 M2.5 5.5a2.5 2.5 0 0 0 0 5 M5 8h4",
    "lute": "M10 2l4 4 M11.5 4.5 7 9 M7 9a3.5 3.5 0 1 1-4.9 4.9A3.5 3.5 0 0 1 7 9z",
    "orb": "M8 2.5a5.5 5.5 0 1 0 .01 0z M5 8a3 3 0 0 1 3-3",
    "pistol": "M2 4.5h10v3H8l-1.5 6H4l1-6H2z M12 5h2",
    "polearm": "M2.5 13.5 12 4 M12 4l2-2.5L13.5 6 10 4.5z M9 3.5l3.5 3.5",
    "rock": "M2.5 11 4 6l4-3 4.5 2 1 5-3 3h-5z",
    "scepter": "M4 14l6.5-8 M10.5 6 9.5 3l3-1.5 1 3z",
    "scroll": (
        "M4 3h8v10H4z M4 3a1.5 1.5 0 0 0 0 3 M12 13a1.5 1.5 0 0 0 0-3 M6 6h4 M6 8.5h4"
    ),
    "shears": "M4.5 11a2 2 0 1 0 .01 0z M11.5 11a2 2 0 1 0 .01 0z M5.8 9.5 12 2 M10.2 9.5 4 2",
    "scythe": "M4 14 9.5 2.5 M9.5 2.5c3 0 5 2.5 4.5 5.5-1.2-2-3-3-5.5-3",
    "staff": "M3.5 14 11 4.5 M12.5 1.5a1.8 1.8 0 1 0 .01 0z",
    "sword": "M13.5 2.5 6 10 M13.5 2.5h-2.5 M13.5 2.5V5 M4.5 8.5l3 3 M6 10l-3.5 3.5",
    "wrench": "M10 2a3.5 3.5 0 0 0-3 5l-5 5 2 2 5-5a3.5 3.5 0 0 0 5-3l-2 1-2-2 1-2z",
}
"""Every weapon subtype in the card data (a slow test checks it)."""

ICONS = EQUIPMENT_ICONS | WEAPON_ICONS


def svg(name: str, *, size: int = 18) -> str:
    """Return the icon as an inline SVG (the fallback for an unknown name)."""
    path = ICONS.get(name, ICONS[UNKNOWN])
    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 16 16" fill="none" '
        'stroke="currentColor" stroke-width="1.3" stroke-linecap="round" '
        'stroke-linejoin="round" style="vertical-align:-3px;margin-right:6px" '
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
