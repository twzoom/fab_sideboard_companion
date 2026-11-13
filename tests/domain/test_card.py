"""Tests for the Card model and its classification properties."""

from dataclasses import dataclass

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from fab_sideboard_companion.domain.cards import Card, CardKey, to_slug
from fab_sideboard_companion.domain.enums import (
    EquipZone,
    Format,
    HandUse,
    LegalitySource,
    Pitch,
)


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


# --- one representative card per row of spec.md "What counts toward a decklist" ---

HERO = make_card(
    "Dash I/O",
    Pitch.WHITE,
    types=frozenset({"mechanologist", "hero"}),
    classes=frozenset({"mechanologist"}),
)
DECK_CARD = make_card(
    "Snatch",
    Pitch.RED,
    cost=0,
    power=4,
    defense=2,
    types=frozenset({"generic", "action", "attack"}),
)
PITCHLESS_DECK_CARD = make_card(
    "Pitchless Instant",
    Pitch.WHITE,
    cost=0,
    types=frozenset({"generic", "instant"}),
)
MECH_ACTION_EQUIPMENT = make_card(
    "Evo Data Visor",
    Pitch.BLUE,
    cost=3,
    defense=1,
    types=frozenset({"mechanologist", "action", "equipment", "evo", "head"}),
    classes=frozenset({"mechanologist"}),
    equip_zone=EquipZone.HEAD,
)
INSTANT_EQUIPMENT = make_card(
    "Evo Atom Breaker",
    Pitch.RED,
    cost=0,
    defense=0,
    types=frozenset({"mechanologist", "instant", "equipment", "evo", "chest"}),
    classes=frozenset({"mechanologist"}),
    equip_zone=EquipZone.CHEST,
)
FLIP_CARD = make_card(
    "Flip Front",
    Pitch.RED,
    cost=1,
    types=frozenset({"generic", "action"}),
    back_face_types=frozenset({"generic", "demi-hero"}),
)
DEMI_HERO = make_card(
    "Some Demi-Hero",
    Pitch.WHITE,
    types=frozenset({"generic", "demi-hero"}),
)
EQUIPMENT = make_card(
    "Fyendal's Spring Tunic",
    Pitch.WHITE,
    defense=1,
    types=frozenset({"generic", "equipment", "chest"}),
    legendary=True,
    equip_zone=EquipZone.CHEST,
)
OFF_HAND = make_card(
    "Some Off-Hand",
    Pitch.WHITE,
    defense=1,
    types=frozenset({"generic", "equipment", "off-hand"}),
    hand_use=HandUse.OFF_HAND,
)
TWO_HANDED_WEAPON = make_card(
    "Anothos",
    Pitch.WHITE,
    cost=2,
    power=4,
    types=frozenset({"guardian", "weapon", "hammer", "two-handed"}),
    classes=frozenset({"guardian"}),
    hand_use=HandUse.TWO_HANDED,
)
ONE_HANDED_WEAPON = make_card(
    "Dawnblade",
    Pitch.WHITE,
    cost=1,
    power=3,
    types=frozenset({"warrior", "weapon", "sword"}),
    classes=frozenset({"warrior"}),
    hand_use=HandUse.ONE_HANDED,
)
QUIVER = make_card(
    "Driftwood Quiver",
    Pitch.WHITE,
    types=frozenset({"ranger", "equipment", "quiver"}),
    classes=frozenset({"ranger"}),
    hand_use=HandUse.QUIVER,
)
BACK_FACE_DEMI_HERO = make_card(
    "Teklovossen, the Mechropotent",
    Pitch.WHITE,
    types=frozenset({"shadow", "mechanologist", "demi-hero", "equipment", "evo"}),
    classes=frozenset({"mechanologist"}),
    talents=frozenset({"shadow"}),
    is_back_face=True,
)
BACK_FACE_WEAPON = make_card(
    "Nitro Mechanoid",
    Pitch.WHITE,
    types=frozenset({"mechanologist", "weapon", "equipment", "item"}),
    classes=frozenset({"mechanologist"}),
    is_back_face=True,
)
TOKEN = make_card(
    "Quicken",
    Pitch.WHITE,
    types=frozenset({"generic", "token", "aura"}),
)
MARKED = make_card("Marked", Pitch.WHITE)  # empty type line: a status marker
MACRO = make_card(
    "Treasure Island",
    Pitch.WHITE,
    types=frozenset({"high-seas", "macro", "landmark"}),
)
EVENT = make_card("Air of a Comeback", Pitch.WHITE, types=frozenset({"event"}))
PLACEHOLDER = make_card(
    "Dragons of Legend",
    Pitch.WHITE,
    types=frozenset({"invocation", "placeholder-card"}),
)


@dataclass(frozen=True)
class CountingRow:
    """Expected values for one row of the spec's counting table."""

    part: str
    card: Card
    counts_toward_decklist: bool
    sideboardable: bool
    counts_in_match_deck: bool


COUNTING_TABLE = [
    CountingRow("hero", HERO, counts_toward_decklist=False, sideboardable=False, counts_in_match_deck=False),
    CountingRow("deck card", DECK_CARD, counts_toward_decklist=True, sideboardable=True, counts_in_match_deck=True),
    CountingRow("pitchless deck card", PITCHLESS_DECK_CARD, counts_toward_decklist=True, sideboardable=True, counts_in_match_deck=True),
    CountingRow("mechanologist action equipment", MECH_ACTION_EQUIPMENT, counts_toward_decklist=True, sideboardable=True, counts_in_match_deck=True),
    CountingRow("instant equipment", INSTANT_EQUIPMENT, counts_toward_decklist=True, sideboardable=True, counts_in_match_deck=True),
    CountingRow("card that flips into a demi-hero", FLIP_CARD, counts_toward_decklist=True, sideboardable=True, counts_in_match_deck=True),
    CountingRow("demi-hero", DEMI_HERO, counts_toward_decklist=True, sideboardable=False, counts_in_match_deck=False),
    CountingRow("equipment", EQUIPMENT, counts_toward_decklist=True, sideboardable=True, counts_in_match_deck=False),
    CountingRow("off-hand equipment", OFF_HAND, counts_toward_decklist=True, sideboardable=True, counts_in_match_deck=False),
    CountingRow("two-handed weapon", TWO_HANDED_WEAPON, counts_toward_decklist=True, sideboardable=True, counts_in_match_deck=False),
    CountingRow("one-handed weapon", ONE_HANDED_WEAPON, counts_toward_decklist=True, sideboardable=True, counts_in_match_deck=False),
    CountingRow("quiver", QUIVER, counts_toward_decklist=True, sideboardable=True, counts_in_match_deck=False),
    CountingRow("back face demi-hero", BACK_FACE_DEMI_HERO, counts_toward_decklist=False, sideboardable=False, counts_in_match_deck=False),
    CountingRow("back face weapon", BACK_FACE_WEAPON, counts_toward_decklist=False, sideboardable=False, counts_in_match_deck=False),
    CountingRow("token", TOKEN, counts_toward_decklist=False, sideboardable=False, counts_in_match_deck=False),
    CountingRow("status marker (empty type line)", MARKED, counts_toward_decklist=False, sideboardable=False, counts_in_match_deck=False),
    CountingRow("macro", MACRO, counts_toward_decklist=False, sideboardable=False, counts_in_match_deck=False),
    CountingRow("event", EVENT, counts_toward_decklist=False, sideboardable=False, counts_in_match_deck=False),
    CountingRow("placeholder card", PLACEHOLDER, counts_toward_decklist=False, sideboardable=False, counts_in_match_deck=False),
]  # fmt: skip


@pytest.mark.parametrize("row", COUNTING_TABLE, ids=lambda row: row.part)
def test_counting_table(row: CountingRow) -> None:
    card = row.card
    assert card.counts_toward_decklist is row.counts_toward_decklist
    assert card.sideboardable is row.sideboardable
    assert card.counts_in_match_deck is row.counts_in_match_deck


CLASSIFICATIONS = [
    "is_hero",
    "is_token",
    "is_demi_hero",
    "is_equipment",
    "is_weapon",
    "is_deck_equipment",
    "flips_to_demi_hero",
]

EXPECTED_CLASSIFICATIONS: dict[str, set[str]] = {
    "hero": {"is_hero"},
    "deck card": set(),
    "pitchless deck card": set(),
    "mechanologist action equipment": {"is_deck_equipment"},
    "instant equipment": {"is_deck_equipment"},
    "card that flips into a demi-hero": {"flips_to_demi_hero"},
    "demi-hero": {"is_demi_hero"},
    "equipment": {"is_equipment"},
    "off-hand equipment": {"is_equipment"},
    "two-handed weapon": {"is_weapon"},
    "one-handed weapon": {"is_weapon"},
    "quiver": {"is_equipment"},
    "back face demi-hero": {"is_demi_hero"},
    "back face weapon": set(),
    "token": {"is_token"},
    "status marker (empty type line)": set(),
    "macro": set(),
    "event": set(),
    "placeholder card": set(),
}


@pytest.mark.parametrize("row", COUNTING_TABLE, ids=lambda row: row.part)
def test_classification_properties(row: CountingRow) -> None:
    true_properties = {name for name in CLASSIFICATIONS if getattr(row.card, name)}
    assert true_properties == EXPECTED_CLASSIFICATIONS[row.part]


def test_demi_hero_is_not_a_hero() -> None:
    assert not DEMI_HERO.is_hero
    assert not HERO.is_demi_hero


@pytest.mark.parametrize(
    "card", [MECH_ACTION_EQUIPMENT, INSTANT_EQUIPMENT], ids=lambda c: c.key.name
)
def test_deck_equipment_is_not_loadout_equipment(card: Card) -> None:
    # It goes in the match deck, so loadout code must never see it as equipment,
    # even though it names a zone it equips into once played.
    assert card.is_deck_equipment
    assert not card.is_equipment
    assert card.equip_zone is not None


def test_non_mechanologist_action_equipment_is_still_a_deck_card() -> None:
    card = make_card(types=frozenset({"generic", "action", "equipment", "evo"}))
    assert card.is_deck_equipment
    assert not card.is_equipment
    assert card.counts_in_match_deck


def test_demi_hero_with_demi_hero_back_is_not_a_flip_card() -> None:
    card = make_card(
        "Levia, Redeemed",
        Pitch.WHITE,
        types=frozenset({"shadow", "demi-hero"}),
        back_face_types=frozenset({"shadow", "demi-hero", "demon"}),
    )
    assert not card.flips_to_demi_hero
    assert card.is_demi_hero
    assert not card.counts_in_match_deck


def test_back_face_demi_hero_is_still_a_demi_hero() -> None:
    assert BACK_FACE_DEMI_HERO.is_demi_hero
    assert not BACK_FACE_DEMI_HERO.is_equipment
    assert not BACK_FACE_WEAPON.is_weapon
    assert not BACK_FACE_WEAPON.is_equipment


def test_pitchless_deck_card_key_is_white() -> None:
    assert PITCHLESS_DECK_CARD.key == CardKey("Pitchless Instant")
    assert PITCHLESS_DECK_CARD.counts_in_match_deck


def test_card_is_frozen() -> None:
    field = "legendary"
    with pytest.raises(ValidationError, match="frozen"):
        setattr(DECK_CARD, field, True)


def test_unknown_field_rejected() -> None:
    with pytest.raises(ValidationError, match="extra"):
        make_card(rarity="majestic")


def test_missing_field_rejected() -> None:
    fields = DECK_CARD.model_dump()
    del fields["types"]
    with pytest.raises(ValidationError, match="types"):
        Card.model_validate(fields)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("key", ("Snatch", 1)),
        ("types", ["action"]),
        ("cost", "1"),
        ("equip_zone", "head"),
        ("legality", {"CC": True}),
    ],
    ids=str,
)
def test_strict_types(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        make_card(**{field: value})


@pytest.mark.parametrize("bad", ["Action", "attack reaction", "", " go"])
def test_non_slug_rejected(bad: str) -> None:
    with pytest.raises(ValidationError, match="slug"):
        make_card(keywords=frozenset({"go-again", bad}))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Action", "action"),
        ("Attack Reaction", "attack-reaction"),
        ("Demi-Hero", "demi-hero"),
        ("  Go   again ", "go-again"),
        ("Off-Hand", "off-hand"),
        ("2H", "2h"),
    ],
)
def test_to_slug(text: str, expected: str) -> None:
    assert to_slug(text) == expected


@given(st.text())
def test_to_slug_is_idempotent(text: str) -> None:
    slug = to_slug(text)
    assert to_slug(slug) == slug
