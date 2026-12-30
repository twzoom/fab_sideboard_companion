"""Card identity and card model."""

import datetime as dt
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from fab_sideboard_companion.domain.enums import EquipZone, Format, HandUse, Pitch
from fab_sideboard_companion.domain.targets import Target, TargetKind, parse_target

if TYPE_CHECKING:
    from collections.abc import Iterable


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
        """Reject blank names and a pitch that is not a ``Pitch``."""
        if not self.name.strip():
            msg = "CardKey name must not be blank"
            raise ValueError(msg)
        if not isinstance(self.pitch, Pitch):
            msg = (
                "CardKey pitch must be a Pitch (use Pitch.WHITE for pitchless "
                f"cards), got {self.pitch!r}"
            )
            raise TypeError(msg)

    def __str__(self) -> str:
        """Return ``"Name (red)"``, or just ``"Name"`` for white cards.

        A matchup target's key reads as its label (``domain.targets``).
        """
        if self.pitch is Pitch.WHITE:
            target = parse_target(self.name)
            return self.name if target is None else target.label
        return f"{self.name} ({self.pitch.name.lower()})"


def type_targets(heroes: Iterable[Card]) -> tuple[Target, ...]:
    """Return the class and talent targets of ``heroes``, by title.

    A hero's Essence counts as its type.
    """
    found: set[str] = set()
    for hero in heroes:
        found |= hero.supertypes | hero.essence
    targets = (
        Target(TargetKind.CLASS if slug in CLASSES else TargetKind.TALENT, slug)
        for slug in found & SUPERTYPES
    )
    return tuple(sorted(targets, key=lambda target: target.title))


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


CLASSES = frozenset(
    {
        "adjudicator",
        "assassin",
        "bard",
        "brute",
        "guardian",
        "illusionist",
        "mechanologist",
        "merchant",
        "necromancer",
        "ninja",
        "pirate",
        "ranger",
        "runeblade",
        "shapeshifter",
        "thief",
        "warrior",
        "wizard",
    }
)
"""Every FaB class, as type slugs (the class words of the card data).

``generic`` is not a class: generic cards have no class. Hero subtypes such as
``pit-fighter`` and ally subtypes such as ``mercenary`` are not classes either.
Extend this list when a card-data update brings a new class.
"""

TALENTS = frozenset(
    {
        "chaos",
        "draconic",
        "earth",
        "elemental",
        "ice",
        "light",
        "lightning",
        "mystic",
        "revered",
        "reviled",
        "royal",
        "shadow",
    }
)
"""Every FaB talent, as type slugs (the talent words of the card data).

Extend this list when a card-data update brings a new talent.
"""

SUPERTYPES = CLASSES | TALENTS
"""Every supertype (CR 2.11.6: a supertype is either a class or a talent)."""


_PLAYABLE_TYPES = frozenset({"action", "instant"})
"""Card types played from the deck; equipment with one of them is a deck card."""

_NON_DECK_TYPES = frozenset({"macro", "placeholder-card", "event"})
"""Types of card data entries that are not playable cards."""

type SlugSet = Annotated[frozenset[str], AfterValidator(_check_slugs)]
"""Set of lowercase slugs, e.g. ``{"action", "attack-reaction"}``."""


class Card(BaseModel):
    """One card from the card database (never edited by hand).

    ``keywords`` holds every keyword term of the card's text, also one it only
    mentions (deckbuilding reads them all). ``unconditional_keywords`` and
    ``conditional_keywords`` say how the card has or gives a keyword (both when
    it does both); ``reference_keywords`` are the ones it only mentions
    (``If it has **stealth**``): no keyword tag. See
    ``cards.keywords.keyword_ways``.

    ``types`` holds every word of the type line as a slug: class, talent, card
    type and subtypes alike (``{"mechanologist", "action", "equipment", "evo",
    "head"}``). ``classes`` and ``talents`` repeat the class and talent slugs on
    their own. ``is_back_face`` marks the back face of a double-faced card
    (e.g. ``Teklovossen, the Mechropotent``): it never counts or is sideboarded
    on its own, but ``is_demi_hero`` still recognizes it. Cost, power and
    defense are ``None`` when the card has none or a variable value.

    ``living_legend`` is True for a hero that is a Living Legend in CC (retired
    from play; its matchups are archived automatically). Only heroes carry it: their
    signature weapons (e.g. ``Nebula Blade``) are just not CC legal. It does
    not change ``legality``, which already excludes Living Legends.

    ``hybrid_supertypes`` holds the two supertype sets of a hybrid card
    (``"Guardian / Warrior"``: ``({"guardian"}, {"warrior"})``) and is empty for
    other cards; ``classes`` and ``talents`` still hold both sides. ``essence``
    is the supertypes a hero's Essence keyword lets its deck include (empty for
    other cards).

    ``named_heroes`` holds the monikers of the heroes the type line names
    (``Sticky Fingers``, ``"Scurv Companion"``: ``{"scurv"}``); like a
    Specialization, only those heroes may have the card (owner decision).

    ``text`` is the card's own text without markup, one line per paragraph
    (``cards.text.plain_text``); empty for a card without text.

    ``tokens_made`` and ``tokens_used`` hold the slugs of the tokens the
    card's text makes and those it otherwise mentions (``cards.tokens``);
    both are empty on token cards (owner decision).

    ``legality`` and ``banned`` are per format; a format missing from a dict
    means not legal / not banned. A banned card keeps ``legality`` True; a card
    that is not legal (e.g. a young hero in CC, a Living Legend) is not also
    marked banned. ``restricted`` marks the cards on a format's restricted list
    (only Living Legend has one); a format missing from it means not
    restricted. All three come from LSS's policy pages (``cards/legality.py``).

    ``release_date`` is the earliest release date of the products the card is
    printed in (pre-release products only when there is nothing else); a card
    is legal before it (owner decision), and deck validation warns
    while it is unreleased (``released_by``). ``None`` means no product of the
    card has a known date: the card counts as unreleased, with the date
    unknown (owner decision).

    The model is frozen but not hashable (it holds dicts): use ``key`` for
    identity.
    """

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    key: CardKey
    cost: int | None
    power: int | None
    defense: int | None
    types: SlugSet
    keywords: SlugSet
    unconditional_keywords: SlugSet = frozenset()
    conditional_keywords: SlugSet = frozenset()
    reference_keywords: SlugSet = frozenset()
    classes: SlugSet
    talents: SlugSet
    hybrid_supertypes: tuple[SlugSet, ...]
    essence: SlugSet
    named_heroes: SlugSet
    text: str = ""
    tokens_made: SlugSet = frozenset()
    tokens_used: SlugSet = frozenset()
    legendary: bool
    equip_zone: EquipZone | None
    hand_use: HandUse | None
    is_back_face: bool
    living_legend: bool
    legality: dict[Format, bool]
    banned: dict[Format, bool]
    restricted: dict[Format, bool] = Field(default_factory=dict)
    release_date: dt.date | None

    @model_validator(mode="after")
    def _check_keyword_ways(self) -> Card:
        """Way sets are subsets of ``keywords``; a reference has no other way."""
        ways = self.unconditional_keywords | self.conditional_keywords
        if not (ways | self.reference_keywords) <= self.keywords:
            msg = f"{self.key}: keyword ways name a keyword it doesn't have"
            raise ValueError(msg)
        if ways & self.reference_keywords:
            msg = f"{self.key}: a reference keyword also has another way"
            raise ValueError(msg)
        return self

    def released_by(self, today: dt.date) -> bool:
        """Whether the card is released on ``today``.

        A card without a known release date (``None``) is not released.
        """
        return self.release_date is not None and self.release_date <= today

    @property
    def supertypes(self) -> frozenset[str]:
        """Classes and talents (CR 2.11.6); empty for generic cards."""
        return self.classes | self.talents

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
    def is_deck_equipment(self) -> bool:
        """Equipment that is also a playable card type (Action or Instant).

        The spec's "Mechanologist action equipment": Evo cards such as
        ``Evo Battery Pack`` (Action) and ``Evo Atom Breaker`` (Instant) are
        played from the deck and equip once played, so they are deck cards that
        count in the match deck, never loadout equipment. ``equip_zone`` still
        names the zone they equip into.
        """
        return "equipment" in self.types and not self.types.isdisjoint(_PLAYABLE_TYPES)

    @property
    def is_perched(self) -> bool:
        """A card with the Perched keyword and a hand use (a perched companion).

        ``Polly Cranka`` and ``Sticky Fingers`` (``Companion - Off-Hand Ally``)
        start the game equipped in an off-hand slot. Owner decision: they are
        loadout equipment (``is_equipment``), not deck cards.
        """
        return "perched" in self.keywords and self.hand_use is not None

    @property
    def is_equipment(self) -> bool:
        """Loadout equipment for a zone or hand slot (incl. off-hand, quiver).

        Includes perched companions (``is_perched``). Deck equipment
        (``is_deck_equipment``), back faces and non-deck entries
        (``is_non_deck``, e.g. ``Placeholder Equipment``) are not loadout
        equipment.
        """
        if self.is_back_face or self.is_non_deck:
            return False
        return self.is_perched or (
            "equipment" in self.types and not self.is_deck_equipment
        )

    @property
    def is_weapon(self) -> bool:
        """A loadout weapon for one or both hand slots.

        Back faces and non-deck entries (``Placeholder Weapon``) are not.
        """
        return "weapon" in self.types and not (self.is_back_face or self.is_non_deck)

    @property
    def is_non_deck(self) -> bool:
        """A card data entry that is not a playable card.

        Macros, events, placeholder cards (``placeholder-card``, which mapping
        gives the vault's ``Placeholder ...`` entries) and entries with an empty
        type line (status markers such as ``Marked``): some are format legal in
        the data, but they are never in a deck, never loadout equipment.
        """
        return not self.types or not self.types.isdisjoint(_NON_DECK_TYPES)

    @property
    def counts_toward_decklist(self) -> bool:
        """Deck cards, equipment, weapons and Demi-Heroes.

        Not the hero, tokens, back faces (a back face comes with its front) or
        non-deck entries (``is_non_deck``).
        """
        return not (
            self.is_hero or self.is_token or self.is_back_face or self.is_non_deck
        )

    @property
    def counts_in_match_deck(self) -> bool:
        """Deck cards only (incl. deck equipment and Demi-Hero flip cards)."""
        return self.counts_toward_decklist and not (
            self.is_demi_hero or self.is_equipment or self.is_weapon
        )

    @property
    def sideboardable(self) -> bool:
        """Deck cards, equipment and weapons.

        Not the hero, Demi-Heroes, tokens or back faces.
        """
        return self.counts_toward_decklist and not self.is_demi_hero
