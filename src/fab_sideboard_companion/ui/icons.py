"""The app's name for the equipment and weapon icons (``domain/icons.py``).

The icons live in the domain so the PDF can use them without importing ``ui``;
the screens and views import them from here.
"""

from fab_sideboard_companion.domain.icons import (
    CREDIT,
    EQUIPMENT_ICONS,
    HANDS,
    ICONS,
    NOT_SUBTYPES,
    UNKNOWN,
    WEAPON_ICONS,
    icon_for,
    svg,
    weapon_subtypes,
)

__all__ = [
    "CREDIT",
    "EQUIPMENT_ICONS",
    "HANDS",
    "ICONS",
    "NOT_SUBTYPES",
    "UNKNOWN",
    "WEAPON_ICONS",
    "icon_for",
    "svg",
    "weapon_subtypes",
]
