"""Shared test factories."""

from fab_sideboard_companion.domain.cards import Card, CardKey
from fab_sideboard_companion.domain.enums import Format, LegalitySource, Pitch


def make_card(
    name: str = "Test Card", pitch: Pitch = Pitch.RED, /, **overrides: object
) -> Card:
    """Build a Card with neutral defaults; ``overrides`` replace single fields."""
    fields: dict[str, object] = {
        "key": CardKey(name, pitch),
        "cost": None,
        "power": None,
        "defense": None,
        "types": frozenset(),
        "keywords": frozenset(),
        "classes": frozenset(),
        "talents": frozenset(),
        "hybrid_supertypes": (),
        "essence": frozenset(),
        "named_heroes": frozenset(),
        "legendary": False,
        "equip_zone": None,
        "hand_use": None,
        "back_face_types": frozenset(),
        "is_back_face": False,
        "living_legend": False,
        "legality": {Format.CC: True},
        "banned": {},
        "legality_source": LegalitySource.VAULT,
    }
    return Card.model_validate(fields | overrides)
