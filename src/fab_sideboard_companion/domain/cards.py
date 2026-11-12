"""Card identity and card model."""

from dataclasses import dataclass
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict

from fab_sideboard_companion.domain.enums import EquipZone, Format, HandUse, Pitch


@dataclass(frozen=True, order=True, slots=True)
class CardKey:
    """Identity of a card: name plus pitch.

    Copy limits, tags, rules and counts all use this key. Pitchless cards use
    ``Pitch.WHITE``, never ``None``. Keys sort by name, then pitch, so the white
    version of a name sorts before its pitched versions.
    """

    name: str
    pitch: Pitch = Pitch.WHITE

    def __post_init__(self) -> None:
        """Reject blank names."""
        if not self.name.strip():
            msg = "CardKey name must not be blank"
            raise ValueError(msg)

    def __str__(self) -> str:
        """Return ``"Name (red)"``, or just ``"Name"`` for white cards."""
        if self.pitch is Pitch.WHITE:
            return self.name
        return f"{self.name} ({self.pitch.name.lower()})"


def to_slug(text: str) -> str:
    """Normalize a type, keyword, class or talent to a lowercase slug.

    ``"Attack Reaction"`` becomes ``"attack-reaction"``; existing hyphens are
    kept (``"Demi-Hero"`` becomes ``"demi-hero"``).
    """
    return "-".join(text.casefold().split())


def _check_slugs(values: frozenset[str]) -> frozenset[str]:
    bad = sorted(value for value in values if not value or to_slug(value) != value)
    if bad:
        msg = f"not a lowercase slug (use to_slug): {bad}"
        raise ValueError(msg)
    return values


type SlugSet = Annotated[frozenset[str], AfterValidator(_check_slugs)]
"""Set of lowercase slugs, e.g. ``{"action", "attack-reaction"}``."""


class Card(BaseModel):
    """One card from the pinned card database (never edited by hand).

    ``types`` holds every word of the type line as a slug: class, talent, card
    type and subtypes alike (``{"mechanologist", "action", "equipment", "evo",
    "head"}``). ``classes`` and ``talents`` repeat the class and talent slugs on
    their own. ``back_face_types`` is the type line of the back face of a
    double-faced card (empty otherwise); it identifies cards that flip into a
    Demi-Hero. Cost, power and defense are ``None`` when the card has none or a
    variable value.

    ``legality`` and ``banned`` are per format; a format missing from a dict
    means not legal / not banned. The model is frozen but not hashable (it holds
    dicts): use ``key`` for identity.
    """

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    key: CardKey
    cost: int | None
    power: int | None
    defense: int | None
    types: SlugSet
    keywords: SlugSet
    classes: SlugSet
    talents: SlugSet
    legendary: bool
    equip_zone: EquipZone | None
    hand_use: HandUse | None
    back_face_types: SlugSet
    legality: dict[Format, bool]
    banned: dict[Format, bool]

    @property
    def is_hero(self) -> bool:
        """A hero card (not a Demi-Hero)."""
        return "hero" in self.types

    @property
    def is_token(self) -> bool:
        """A token; tokens never count and are never sideboarded."""
        return "token" in self.types

    @property
    def is_demi_hero(self) -> bool:
        """A Demi-Hero card: in the decklist, never in the match deck."""
        return "demi-hero" in self.types

    @property
    def _is_action_card(self) -> bool:
        return "action" in self.types

    @property
    def is_equipment(self) -> bool:
        """Equipment equipped into a zone or hand slot (incl. off-hand).

        Action equipment (e.g. Mechanologist Evo cards) is played from the deck,
        so it is a deck card, not equipment.
        """
        return "equipment" in self.types and not self._is_action_card

    @property
    def is_weapon(self) -> bool:
        """A weapon, equipped into one or both hand slots."""
        return "weapon" in self.types

    @property
    def is_mech_action_equipment(self) -> bool:
        """Mechanologist action equipment: a deck card that equips once played."""
        return (
            "mechanologist" in self.classes
            and self._is_action_card
            and "equipment" in self.types
        )

    @property
    def flips_to_demi_hero(self) -> bool:
        """A deck card whose back face is a Demi-Hero."""
        return "demi-hero" in self.back_face_types

    @property
    def counts_toward_decklist(self) -> bool:
        """Deck cards, equipment, weapons and Demi-Heroes; not hero or tokens."""
        return not (self.is_hero or self.is_token)

    @property
    def counts_in_match_deck(self) -> bool:
        """Deck cards only (incl. action equipment and Demi-Hero flip cards)."""
        return self.counts_toward_decklist and not (
            self.is_demi_hero or self.is_equipment or self.is_weapon
        )

    @property
    def sideboardable(self) -> bool:
        """Deck cards, equipment and weapons; not hero, Demi-Heroes or tokens."""
        return self.counts_toward_decklist and not self.is_demi_hero
