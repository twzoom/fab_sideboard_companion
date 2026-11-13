"""Tests for mapping raw card data to domain cards."""

import json
from pathlib import Path
from typing import Any

import pytest

from fab_sideboard_companion.cards.legality import (
    LegalityIndex,
    VaultCard,
    load_pinned_snapshot,
    load_snapshot,
    vault_key,
)
from fab_sideboard_companion.cards.mapping import (
    CLASSES,
    MUTUAL_FRONT_BACKS,
    TALENTS,
    hero_monikers,
    map_card,
    map_cards,
    map_named_heroes,
    map_pitch,
    map_stat,
)
from fab_sideboard_companion.cards.schema import (
    RawCard,
    load_raw_cards,
    parse_raw_cards,
)
from fab_sideboard_companion.domain.cards import Card, CardKey
from fab_sideboard_companion.domain.enums import (
    EquipZone,
    Format,
    HandUse,
    LegalitySource,
    Pitch,
)

SAMPLE = Path(__file__).parent.parent / "fixtures" / "cards_sample.json"
SAMPLE_LEGALITY = Path(__file__).parent.parent / "fixtures" / "legality_sample.json"
PINNED_DIR = Path(__file__).parents[2] / "data" / "cards"


@pytest.fixture(scope="module")
def cards() -> dict[CardKey, Card]:
    return map_cards(load_raw_cards(SAMPLE), _sample_index())


def _sample_index() -> LegalityIndex:
    return LegalityIndex(load_snapshot(SAMPLE_LEGALITY).cards)


def _raw(name: str, pitch: str = "") -> dict[str, Any]:
    data: list[dict[str, Any]] = json.loads(SAMPLE.read_text(encoding="utf-8"))
    return next(c for c in data if c["name"] == name and c["pitch"] == pitch)


BOTH = {Format.CC: True, Format.SAGE: True}
NEITHER = {Format.CC: False, Format.SAGE: False}
CC_ONLY = {Format.CC: True, Format.SAGE: False}

# Expected field and property values per fixture card ("field by field").
EXPECTED: dict[CardKey, dict[str, object]] = {
    CardKey("Goldfin Harpoon"): {  # pitchless deck card
        "cost": 0, "power": 2, "defense": None,
        "types": {"pirate", "ranger", "action", "arrow", "attack"},
        "keywords": set(),
        "classes": {"pirate", "ranger"}, "talents": set(), "legendary": False,
        "legality": BOTH, "banned": NEITHER,
        "counts_toward_decklist": True, "counts_in_match_deck": True,
        "sideboardable": True,
    },
    CardKey("Crouching Tiger"): {  # Ephemeral
        "cost": 0, "power": 0, "defense": None,
        "types": {"ninja", "action", "attack"},
        "keywords": {"ephemeral", "go-again"},
        "classes": {"ninja"}, "talents": set(), "legendary": False,
        "legality": BOTH, "banned": NEITHER,
        "counts_toward_decklist": True, "counts_in_match_deck": True,
        "sideboardable": True,
    },
    CardKey("Evo Atom Breaker", Pitch.RED): {  # Instant + Equipment
        "equip_zone": EquipZone.CHEST, "is_deck_equipment": True,
        "is_equipment": False, "counts_in_match_deck": True,
    },
    CardKey("Evo Recall", Pitch.BLUE): {
        "equip_zone": EquipZone.HEAD, "counts_in_match_deck": True,
    },
    CardKey("Evo Battery Pack", Pitch.YELLOW): {  # Action + Equipment
        "is_deck_equipment": True, "counts_in_match_deck": True,
    },
    CardKey("Singularity", Pitch.RED): {
        "legendary": True, "is_back_face": False, "flips_to_demi_hero": True,
        "back_face_types": {"shadow", "mechanologist", "demi-hero", "equipment", "evo"},
        "counts_in_match_deck": True, "sideboardable": True,
    },
    CardKey("Teklovossen, the Mechropotent"): {  # back face: not in the vault
        "legality_source": LegalitySource.COMMUNITY,
        "is_back_face": True, "is_demi_hero": True, "back_face_types": set(),
        "classes": {"mechanologist"}, "talents": {"shadow"}, "equip_zone": None,
        "is_equipment": False, "counts_toward_decklist": False,
        "counts_in_match_deck": False, "sideboardable": False,
    },
    CardKey("Construct Nitro Mechanoid", Pitch.YELLOW): {
        "back_face_types": {"mechanologist", "weapon", "equipment", "item"},
        "flips_to_demi_hero": False, "counts_in_match_deck": True,
    },
    CardKey("Nitro Mechanoid"): {
        "is_back_face": True, "is_weapon": False, "hand_use": None,
        "counts_toward_decklist": False, "sideboardable": False,
    },
    CardKey("Driftwood Quiver"): {
        "hand_use": HandUse.QUIVER, "equip_zone": None, "is_equipment": True,
        "keywords": {"riptide-specialization"}, "classes": {"ranger"},
        "counts_in_match_deck": False, "sideboardable": True,
    },
    CardKey("Parry Blade"): {
        "cost": None, "power": 2, "defense": 0,
        "is_weapon": True, "is_equipment": True, "hand_use": HandUse.ONE_HANDED,
        "classes": {"warrior"},
    },
    CardKey("Teklo Blaster"): {"hand_use": HandUse.TWO_HANDED, "is_weapon": True},
    CardKey("Arcane Lantern"): {"hand_use": HandUse.OFF_HAND, "classes": set()},
    CardKey("Teklo Base Head"): {"equip_zone": EquipZone.HEAD, "hand_use": None},
    CardKey("Adaptive Plating"): {
        "equip_zone": None, "hand_use": None, "is_equipment": True,
    },
    CardKey("Aurora, Shooting Star"): {  # Living Legend hero
        "essence": {"lightning"}, "is_hero": True, "legality": NEITHER, "banned": NEITHER,
        "classes": {"runeblade"}, "talents": {"elemental"}, "living_legend": True,
        "counts_toward_decklist": False,
    },
    CardKey("Dash, Inventor Extraordinaire"): {"is_hero": True, "living_legend": True},
    CardKey("Dorinthea Ironsong"): {
        "is_hero": True, "living_legend": False, "legality": CC_ONLY,
    },
    CardKey("Levia, Redeemed"): {  # front face of a mutual-front pair
        "is_back_face": False, "is_demi_hero": True, "living_legend": False,
        "back_face_types": {"shadow", "demi-hero", "demon"},
        "flips_to_demi_hero": False, "counts_toward_decklist": True,
        "counts_in_match_deck": False, "sideboardable": False,
    },
    CardKey("Blasmophet, Levia Consumed"): {  # back face by override
        "is_back_face": True, "is_demi_hero": True, "back_face_types": set(),
        "counts_toward_decklist": False, "sideboardable": False,
    },
    CardKey("Kano"): {  # young hero; SAGE-banned in community v8.2.0, legal now
        "legality": {Format.CC: False, Format.SAGE: True},
        "banned": NEITHER, "legality_source": LegalitySource.VAULT,
    },
    CardKey("Chane"): {  # benched in SAGE (vault "banned")
        "legality": {Format.CC: False, Format.SAGE: True},
        "banned": {Format.CC: False, Format.SAGE: True}, "living_legend": False,
    },
    CardKey("Kayo, Armed and Dangerous"): {  # Living Legend per the vault only
        "legality": NEITHER, "banned": NEITHER, "living_legend": True,
    },
    CardKey("Dash, Inventor Extraordinaire"): {  # vault: CC "banned"
        "legality": NEITHER, "banned": NEITHER,
    },
    CardKey("Nebula Blade"): {  # non-hero Living Legend
        "legality": {Format.CC: False, Format.SAGE: True}, "banned": NEITHER,
        "living_legend": False,
    },
    CardKey("Brand with Cinderclaw", Pitch.RED): {  # unbanned in CC since v8.2.0
        "legality": BOTH, "banned": NEITHER,
    },

    CardKey("Ball Lightning", Pitch.YELLOW): {  # banned in both formats
        "legality": BOTH, "banned": BOTH,
        "talents": {"lightning"}, "classes": set(),
    },
    CardKey("Hyper Scrapper", Pitch.BLUE): {"cost": None, "power": 2},
    CardKey("Cosmic Awakening", Pitch.BLUE): {"cost": 9, "power": None},
    CardKey("Hyper Driver"): {"is_token": True, "counts_toward_decklist": False},
    CardKey("A Drop in the Ocean", Pitch.BLUE): {
        "legendary": True, "talents": {"mystic"}, "classes": set(),
    },
    CardKey("A Bit off the Side", Pitch.RED): {  # hybrid "Guardian / Warrior"
        "classes": {"guardian", "warrior"},
        "hybrid_supertypes": (frozenset({"guardian"}), frozenset({"warrior"})),
        "supertypes": {"guardian", "warrior"}, "essence": set(),
    },
    CardKey("Comet Storm // Shock", Pitch.RED): {  # split card: not hybrid
        "supertypes": {"wizard", "lightning"}, "hybrid_supertypes": (),
    },
    CardKey("Sink Below", Pitch.RED): {"supertypes": set()},  # generic
    CardKey("Glistening Steelblade", Pitch.YELLOW): {
        "keywords": {"dorinthea-specialization", "go-again"},
    },
    CardKey("Copper Cog", Pitch.BLUE): {"keywords": {"unlimited", "crank"}},
    CardKey("Polly Cranka"): {  # Perched companion ally: loadout equipment
        "types": {"puffin", "companion", "off-hand", "ally"},
        "keywords": {"crank", "perched"}, "supertypes": set(),
        "hand_use": HandUse.OFF_HAND, "equip_zone": None,
        "is_perched": True, "is_equipment": True, "is_weapon": False,
        "is_deck_equipment": False, "legality": CC_ONLY, "banned": NEITHER,
        "counts_toward_decklist": True, "counts_in_match_deck": False,
        "sideboardable": True,
    },
}  # fmt: skip


def test_sample_maps_one_card_per_entry(cards: dict[CardKey, Card]) -> None:
    assert len(cards) == len(load_raw_cards(SAMPLE))


@pytest.mark.parametrize("key", EXPECTED, ids=str)
def test_mapping_sample(cards: dict[CardKey, Card], key: CardKey) -> None:
    card = cards[key]
    assert card.key == key
    actual = {field: getattr(card, field) for field in EXPECTED[key]}
    assert actual == EXPECTED[key]


def test_every_card_has_every_format(cards: dict[CardKey, Card]) -> None:
    for card in cards.values():
        assert set(card.legality) == set(Format)
        assert set(card.banned) == set(Format)


@pytest.mark.parametrize(
    ("raw", "pitch"),
    [
        ("", Pitch.WHITE),
        ("1", Pitch.RED),
        ("2", Pitch.YELLOW),
        ("3", Pitch.BLUE),
        ("4", Pitch.PURPLE),
    ],
)
def test_map_pitch(raw: str, pitch: Pitch) -> None:
    assert map_pitch(raw) is pitch


def test_purple_card_maps_to_purple() -> None:
    card = map_card(
        RawCard.model_validate(_raw("Ball Lightning", "1") | {"pitch": "4"})
    )
    assert card.key == CardKey("Ball Lightning", Pitch.PURPLE)


@pytest.mark.parametrize(
    ("raw", "value"),
    [("0", 0), ("12", 12), ("", None), ("X", None), ("XX", None), ("X1", None),
     ("*", None), ("٣", None)],
)  # fmt: skip
def test_map_stat(raw: str, value: int | None) -> None:
    assert map_stat(raw) == value


def test_living_legend_and_suspended_are_not_cc_legal() -> None:
    suspended = RawCard.model_validate(_raw("Goldfin Harpoon") | {"cc_suspended": True})
    assert map_card(suspended).legality[Format.CC] is False
    assert map_card(suspended).banned[Format.CC] is False


def _vault(name: str, **fields: object) -> VaultCard:
    data: dict[str, Any] = {"card_id": "x", "name": name, "pitch": 0}
    return VaultCard.model_validate(data | {"cc": "legal", "sage": "legal"} | fields)


@pytest.mark.parametrize(
    ("cc", "legal", "banned"),
    [
        ("legal", True, False),
        ("restricted", True, False),
        ("banned", True, True),
        ("not legal", False, False),
    ],
)
def test_vault_status_maps_to_legality_and_ban(
    cc: str, *, legal: bool, banned: bool
) -> None:
    card = map_card(
        RawCard.model_validate(_raw("Goldfin Harpoon")), vault=_vault("x", cc=cc)
    )
    assert (card.legality[Format.CC], card.banned[Format.CC]) == (legal, banned)
    assert card.legality_source is LegalitySource.VAULT


def test_vault_overrides_community_flags() -> None:
    raw = RawCard.model_validate(_raw("Kano"))
    community = map_card(raw)
    assert community.banned[Format.SAGE]
    assert community.legality_source is LegalitySource.COMMUNITY
    vault = map_card(raw, vault=_vault("Kano", cc="not legal"))
    assert vault.legality == {Format.CC: False, Format.SAGE: True}
    assert not vault.banned[Format.SAGE]


def test_living_legend_banned_in_vault_stays_not_legal() -> None:
    """The vault shows Dash (a Living Legend) as CC "banned"."""
    raw = RawCard.model_validate(_raw("Dash, Inventor Extraordinaire"))
    card = map_card(raw, vault=_vault("Dash", cc="banned", sage="not legal"))
    assert (card.legality[Format.CC], card.banned[Format.CC]) == (False, False)
    assert card.living_legend


def test_vault_living_legend_flag_marks_new_living_legends() -> None:
    raw = RawCard.model_validate(_raw("Dorinthea Ironsong"))
    retired = _vault("Dorinthea Ironsong", cc="banned", living_legend=True)
    card = map_card(raw, vault=retired)
    assert card.living_legend
    assert (card.legality[Format.CC], card.banned[Format.CC]) == (False, False)
    assert not map_card(raw, vault=_vault("Dorinthea Ironsong")).living_legend


def test_living_legend_legal_in_vault_is_not_retired() -> None:
    hero = RawCard.model_validate(_raw("Aurora, Shooting Star"))
    assert map_card(hero).living_legend
    card = map_card(hero, vault=_vault("Aurora, Shooting Star"))
    assert not card.living_legend
    assert card.legality[Format.CC]


def test_cards_missing_from_vault_use_community_flags(
    cards: dict[CardKey, Card],
) -> None:
    missing = {
        key.name
        for key, card in cards.items()
        if card.legality_source is LegalitySource.COMMUNITY
    }
    assert missing == {
        "Teklovossen, the Mechropotent",
        "Nitro Mechanoid",
        "Blasmophet, Levia Consumed",
    }
    assert all(cards[CardKey(name)].is_back_face for name in missing)


def test_mutual_front_pair_is_resolved_by_override() -> None:
    assert MUTUAL_FRONT_BACKS == {"Levia, Redeemed": "Blasmophet, Levia Consumed"}
    raws = parse_raw_cards(
        [_raw("Levia, Redeemed"), _raw("Blasmophet, Levia Consumed")]
    )
    cards = map_cards(raws)
    assert not cards[CardKey("Levia, Redeemed")].is_back_face
    assert cards[CardKey("Blasmophet, Levia Consumed")].is_back_face


def test_mutual_front_pair_with_one_name_missing_fails() -> None:
    raws = parse_raw_cards([_raw("Levia, Redeemed")])
    with pytest.raises(ValueError, match="only one of the two"):
        map_cards(raws)


def test_living_legend_is_only_set_for_heroes() -> None:
    legend = _raw("Goldfin Harpoon") | {"cc_living_legend": True}
    assert not map_card(RawCard.model_validate(legend)).living_legend
    hero = _raw("Dorinthea Ironsong") | {"cc_living_legend": True}
    assert map_card(RawCard.model_validate(hero)).living_legend


def test_partial_back_face_is_not_a_back_face() -> None:
    # A card printed on its own as well as on the back of a DFC is a normal card.
    raw = _raw("Teklovossen, the Mechropotent")
    raw["printings"].append({"unique_id": "standalone", "id": "X001", "set_id": "X"})
    cards = map_cards(parse_raw_cards([_raw("Singularity", "1"), raw]))
    assert not cards[CardKey("Teklovossen, the Mechropotent")].is_back_face


def test_non_dfc_pairs_do_not_link() -> None:
    front = _raw("Singularity", "1")
    for printing in front["printings"]:
        for info in printing["double_sided_card_info"]:
            info["is_DFC"] = False
    back = _raw("Teklovossen, the Mechropotent")
    back["printings"] = [p | {"double_sided_card_info": []} for p in back["printings"]]
    cards = map_cards(parse_raw_cards([front, back]))
    assert not cards[CardKey("Singularity", Pitch.RED)].flips_to_demi_hero
    assert not cards[CardKey("Teklovossen, the Mechropotent")].is_back_face


def test_two_back_faces_fail() -> None:
    front = _raw("Singularity", "1")
    nitro = _raw("Nitro Mechanoid")
    extra = json.loads(json.dumps(front["printings"][0]))
    extra["unique_id"] = "second-front"
    extra["double_sided_card_info"][0]["other_face_unique_id"] = nitro["printings"][0][
        "unique_id"
    ]
    front["printings"].append(extra)
    raws = [front, _raw("Teklovossen, the Mechropotent"), nitro]
    with pytest.raises(ValueError, match="more than one back face"):
        map_cards(parse_raw_cards(raws))


def test_duplicate_key_identical_is_merged() -> None:
    raw = _raw("Goldfin Harpoon")
    assert len(map_cards(parse_raw_cards([raw, raw]))) == 1


def test_duplicate_key_conflict_fails() -> None:
    raw = _raw("Goldfin Harpoon")
    with pytest.raises(ValueError, match="conflicting"):
        map_cards(parse_raw_cards([raw, raw | {"power": "5"}]))


@pytest.mark.parametrize(
    ("types", "what"),
    [(["Generic", "Equipment", "Head", "Chest"], "zone"),
     (["Generic", "Weapon", "1H", "2H"], "hand use")],
)  # fmt: skip
def test_ambiguous_zone_or_hand_fails(types: list[str], what: str) -> None:
    raw = RawCard.model_validate(_raw("Goldfin Harpoon") | {"types": types})
    with pytest.raises(ValueError, match=what):
        map_card(raw)


def test_classes_and_talents_do_not_overlap() -> None:
    assert CLASSES.isdisjoint(TALENTS)
    assert "generic" not in CLASSES


def _pinned_card_json() -> Path | None:
    version_file = PINNED_DIR / "VERSION"
    if not version_file.exists():
        return None
    path = PINNED_DIR / version_file.read_text(encoding="utf-8").strip() / "card.json"
    return path if path.exists() else None


def test_essence_split_at_commas_is_joined() -> None:
    """card.json splits "Essence of Earth, Ice, and Lightning" at its commas."""
    raw = _raw("Aurora, Shooting Star") | {
        "card_keywords": ["Essence of Earth", "Ice", "and Lightning", "Go again"]
    }
    assert map_card(RawCard.model_validate(raw)).essence == {
        "earth",
        "ice",
        "lightning",
    }


def test_named_heroes(cards: dict[CardKey, Card]) -> None:
    """A type line naming a hero moniker (owner decision 2026-11-12)."""
    assert cards[CardKey("Sticky Fingers")].named_heroes == {"scurv"}
    assert cards[CardKey("Scurv, Stowaway")].named_heroes == frozenset()
    assert cards[CardKey("Polly Cranka")].named_heroes == {"puffin"}
    named = {key.name for key, card in cards.items() if card.named_heroes}
    assert named == {"Sticky Fingers", "Polly Cranka"}


def test_hero_monikers() -> None:
    raws = [
        RawCard.model_validate(_raw(name))
        for name in ("Scurv, Stowaway", "Kano", "Dorinthea Ironsong", "Parry Blade")
    ]
    assert hero_monikers(raws) == {"scurv", "kano", "dorinthea-ironsong"}


def test_hero_monikers_include_specializations() -> None:
    """Specialization keywords add monikers that are only part of a name."""
    steelblade = RawCard.model_validate(_raw("Glistening Steelblade", "2"))
    two = steelblade.model_copy(
        update={"card_keywords": ["Dromai or Fai Specialization"]}
    )
    assert hero_monikers([steelblade, two]) == {"dorinthea", "dromai", "fai"}


MONIKERS = frozenset({"scurv", "arakni", "ser-boltyn", "kassai-of-the-golden-sand"})


@pytest.mark.parametrize(
    ("type_text", "expected"),
    [
        ("Scurv Companion - Off-Hand Ally", {"scurv"}),
        ("Arakni Mentor", {"arakni"}),
        ("Ser Boltyn Companion", {"ser-boltyn"}),  # multi-word moniker
        ("Kassai of the Golden Sand Ally", {"kassai-of-the-golden-sand"}),
        ("Omens of the Third Age Macro", set()),  # "of", "the" are no monikers
        ("Ser - Boltyn Ally", set()),  # a run does not cross a separator
        ("Generic Action - Attack", set()),
    ],
)
def test_map_named_heroes(type_text: str, expected: set[str]) -> None:
    raw = RawCard.model_validate(_raw("Sticky Fingers") | {"type_text": type_text})
    assert map_named_heroes(raw, MONIKERS) == expected


def test_heroes_name_no_hero() -> None:
    hero = RawCard.model_validate(_raw("Scurv, Stowaway"))
    assert map_named_heroes(hero, frozenset({"scurv", "pirate"})) == frozenset()


@pytest.mark.parametrize(
    "type_text",
    [
        "Guardian / Action",  # right side has no supertype
        "Guardian / Wizard Action",  # sides differ from the types
        "Guardian Action / Warrior",  # left side is not only supertypes
        "Guardian / Warrior Action // Generic Instant",  # hybrid split card
    ],
)
def test_unreadable_hybrid_type_line_fails(type_text: str) -> None:
    raw = _raw("A Bit off the Side", "1") | {"type_text": type_text}
    with pytest.raises(ValueError, match="hybrid type line"):
        map_card(RawCard.model_validate(raw))


@pytest.mark.slow
def test_map_full_pinned_card_json() -> None:
    path = _pinned_card_json()
    if path is None:
        pytest.skip("pinned card.json not downloaded (scripts/fetch_cards.py)")
    raws = load_raw_cards(path)
    cards = map_cards(raws, LegalityIndex(load_pinned_snapshot(PINNED_DIR).cards))
    assert len(cards) == len(raws)
    back_faces = {card.key.name for card in cards.values() if card.is_back_face}
    assert {"Teklovossen, the Mechropotent", "Nitro Mechanoid"} <= back_faces
    for front, back in MUTUAL_FRONT_BACKS.items():
        assert back in back_faces
        assert front not in back_faces
        assert cards[CardKey(front)].back_face_types == cards[CardKey(back)].types
    assert all(card.is_hero for card in cards.values() if card.living_legend)
    # 18 in community v8.2.0, plus 8 new ones the vault shows (e.g. Dash I/O).
    assert sum(card.living_legend for card in cards.values()) == 26
    assert cards[CardKey("Dash I/O")].living_legend
    # Name normalization for vault matching never merges two community cards.
    assert len({vault_key(key.name, key.pitch) for key in cards}) == len(cards)
    # Cards the vault lacks: back faces, plus KNOWN_MISSING in fetch_legality.py.
    fallback = {
        card.key.name
        for card in cards.values()
        if card.legality_source is LegalitySource.COMMUNITY and not card.is_back_face
    }
    assert fallback == {"Bank Breaker", "Inner Chi", "Intellect Penalty"}
    sage = {card.key.name: card for card in cards.values() if card.is_hero}
    for name in ("Chane", "Briar", "Oldhim", "Oscilio"):
        assert sage[name].banned[Format.SAGE]
    for name in ("Kano", "Kayo", "Ira, Crimson Haze"):
        assert sage[name].legality[Format.SAGE]
        assert not sage[name].banned[Format.SAGE]
    for name in (  # legal in neither format, no Living Legend (owner-verified)
        "Brutus, Summa Rudis",
        "Ruu'di, Gem Keeper",
        "Taipanis, Dracai of Judgement",
        "The Librarian, Magister of History",
        "Theryon, Magister of Justice",
    ):
        assert sage[name].legality == {Format.CC: False, Format.SAGE: False}
        assert not sage[name].living_legend
        assert sage[name].legality_source is LegalitySource.VAULT
    assert "Fyendal's Spring Tunic" not in back_faces
    flips = [card.key.name for card in cards.values() if card.flips_to_demi_hero]
    assert flips == ["Singularity"]
    hybrids = {card.key.name for card in cards.values() if card.hybrid_supertypes}
    assert len(hybrids) == 82
    essence = {card.key.name for card in cards.values() if card.essence}
    assert len(essence) == 19
    assert cards[CardKey("Bravo, Star of the Show")].essence == {
        "earth",
        "ice",
        "lightning",
    }
    deck_equipment = [card for card in cards.values() if card.is_deck_equipment]
    assert len(deck_equipment) == 25 + 13
    assert all(card.counts_in_match_deck for card in deck_equipment)
    perched = sorted(card.key.name for card in cards.values() if card.is_perched)
    assert perched == ["Polly Cranka", "Sticky Fingers"]
    named = {
        card.key.name: card.named_heroes for card in cards.values() if card.named_heroes
    }
    assert named == {
        "Polly Cranka": {"puffin"},
        "Sticky Fingers": {"scurv"},
        "The Hand that Pulls the Strings": {"arakni"},
    }
    # Every card with a hand use is a loadout item, deck equipment or back face.
    assert not [
        card.key
        for card in cards.values()
        if card.hand_use is not None
        and not (
            card.is_equipment
            or card.is_weapon
            or card.is_deck_equipment
            or card.is_back_face
        )
    ]
    assert all(card.key.pitch is Pitch.WHITE for card in cards.values() if card.is_hero)
    assert all(card.classes <= CLASSES for card in cards.values())
