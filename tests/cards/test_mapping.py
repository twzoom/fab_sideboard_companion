"""Tests for mapping raw vault cards to domain cards."""

from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from fab_sideboard_companion.cards.legality import (
    LegalityError,
    LegalityIndex,
    VaultCard,
    load_snapshot,
)
from fab_sideboard_companion.cards.mapping import (
    PLACEHOLDER_PREFIX,
    combined_vault,
    hero_monikers,
    map_cards,
    map_face,
    map_name,
    map_named_heroes,
    map_pitch,
    map_stat,
    type_words,
)
from fab_sideboard_companion.cards.schema import (
    CardDataError,
    RawCard,
    RawFace,
    load_raw_cards,
)
from fab_sideboard_companion.domain.cards import (
    CLASSES,
    SUPERTYPES,
    TALENTS,
    Card,
    CardKey,
    to_slug,
)
from fab_sideboard_companion.domain.enums import (
    EquipZone,
    Format,
    HandUse,
    LegalitySource,
    Pitch,
)
from tests.factories import downloaded_card_csv

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase

SAMPLE = Path(__file__).parent.parent / "fixtures" / "cards_sample.csv"
SAMPLE_LEGALITY = Path(__file__).parent.parent / "fixtures" / "legality_sample.json"


@pytest.fixture(scope="module")
def raws() -> list[RawCard]:
    return load_raw_cards(SAMPLE)


@pytest.fixture(scope="module")
def cards(raws: list[RawCard]) -> dict[CardKey, Card]:
    return map_cards(raws, _sample_index())


def _sample_index() -> LegalityIndex:
    return LegalityIndex(load_snapshot(SAMPLE_LEGALITY).cards)


def _raw(card_id: str) -> RawCard:
    return next(raw for raw in load_raw_cards(SAMPLE) if raw.card_id == card_id)


def _face(card_id: str, **changes: object) -> RawFace:
    return _raw(card_id).front.model_copy(update=changes)


def _vault(card_id: str = "x", **fields: object) -> VaultCard:
    data: dict[str, Any] = {"card_id": card_id, "name": card_id, "pitch": 0}
    return VaultCard.model_validate(data | {"cc": "legal", "sage": "legal"} | fields)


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
    CardKey("Singularity", Pitch.RED): {  # "Legendary X Specialization" splits
        "keywords": {"legendary", "teklovossen-specialization", "transform"},
        "legendary": True, "is_back_face": False, "flips_to_demi_hero": True,
        "back_face_types": {"shadow", "mechanologist", "demi-hero", "equipment", "evo"},
        "counts_in_match_deck": True, "sideboardable": True,
    },
    CardKey("Teklovossen, the Mechropotent"): {  # back face of Singularity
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
    CardKey("Dorinthea Ironsong"): {
        "is_hero": True, "living_legend": False, "legality": CC_ONLY,
    },
    CardKey("Levia, Redeemed"): {  # front face (the vault names it)
        "is_back_face": False, "is_demi_hero": True, "living_legend": False,
        "back_face_types": {"shadow", "demi-hero", "demon"},
        "flips_to_demi_hero": False, "counts_toward_decklist": True,
        "counts_in_match_deck": False, "sideboardable": False,
    },
    CardKey("Blasmophet, Levia Consumed"): {  # its back face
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
        "legality": NEITHER, "banned": NEITHER, "is_hero": True,
        "living_legend": True,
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
        "back_face_types": {"mystic", "resource", "chi"},
    },
    CardKey("A Bit off the Side", Pitch.RED): {  # hybrid "Guardian / Warrior"
        "classes": {"guardian", "warrior"},
        "hybrid_supertypes": (frozenset({"guardian"}), frozenset({"warrior"})),
        "supertypes": {"guardian", "warrior"}, "essence": set(),
    },
    CardKey("Comet Storm // Shock", Pitch.RED): {  # split card: not hybrid
        "supertypes": {"wizard", "lightning"}, "hybrid_supertypes": (),
        "types": {"wizard", "action", "lightning", "instant"},
        "keywords": {"meld"}, "cost": 2, "defense": 3,  # both halves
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
    CardKey("Soul of Existence", Pitch.PURPLE): {  # the one purple card
        "types": {"shadow", "resource", "gem"}, "talents": {"shadow"},
        "legendary": True, "counts_in_match_deck": True, "legality": CC_ONLY,
    },
    CardKey("Violent Gusto", Pitch.RED): {  # newer than community v8.2.0
        "cost": 2, "power": 6, "defense": 3, "keywords": set(),
        "types": {"generic", "action", "attack"}, "counts_in_match_deck": True,
    },
    CardKey("Bravo, Star of the Show"): {  # Essence written with commas
        "essence": {"earth", "ice", "lightning"},
        "keywords": {"essence-of-earth-ice-and-lightning", "dominate", "go-again"},
    },
    CardKey("Fabric of Spring", Pitch.YELLOW): {
        "back_face_types": {"generic", "equipment", "chest"},
        "keywords": {"legendary", "negate"},
    },
    CardKey("Fyendal's Spring Tunic"): {  # a back face printed on its own too
        "is_back_face": False, "is_equipment": True, "equip_zone": EquipZone.CHEST,
        "counts_toward_decklist": True,
    },
    CardKey("Inner Chi"): {  # back face of 12 Mystic cards
        "is_back_face": True, "types": {"mystic", "resource", "chi"},
        "counts_toward_decklist": False, "sideboardable": False,
    },
    CardKey("Olé", Pitch.BLUE): {  # two vault card ids, one card
        "types": {"warrior", "attack-reaction"}, "cost": 1, "defense": 3,
    },
    CardKey("Marked"): {"types": set(), "is_non_deck": True},
    CardKey("Placeholder Weapon"): {  # owner: non-deck, like Macros
        "types": {"guardian", "weapon", "hammer", "1h", "placeholder-card"},
        "is_non_deck": True, "is_weapon": False, "is_equipment": False,
        "counts_toward_decklist": False, "sideboardable": False,
    },
    CardKey("Placeholder Equipment"): {
        "types": {"equipment", "placeholder-card"}, "is_non_deck": True,
        "is_equipment": False, "counts_toward_decklist": False,
        "sideboardable": False,
    },
    CardKey("Treasure Island"): {  # "High Seas Macro - Landmark"
        "types": {"high-seas", "macro", "landmark"}, "is_non_deck": True,
    },
}  # fmt: skip


@pytest.mark.parametrize("key", EXPECTED, ids=str)
def test_vault_csv_mapping(cards: dict[CardKey, Card], key: CardKey) -> None:
    """Fixture rows -> cards, field by field (double-faced, split, hybrid, ...)."""
    card = cards[key]
    assert card.key == key
    actual = {field: getattr(card, field) for field in EXPECTED[key]}
    assert actual == EXPECTED[key]


def test_sample_maps_fronts_and_back_faces(
    raws: list[RawCard], cards: dict[CardKey, Card]
) -> None:
    """One card per card id (Olé's two ids merge) plus one per new back face."""
    back_faces = {key for key, card in cards.items() if card.is_back_face}
    assert back_faces == {
        CardKey("Teklovossen, the Mechropotent"),
        CardKey("Nitro Mechanoid"),
        CardKey("Blasmophet, Levia Consumed"),
        CardKey("Inner Chi"),
    }
    assert len(cards) == len(raws) - 1 + len(back_faces)


def test_every_card_has_every_format(cards: dict[CardKey, Card]) -> None:
    for card in cards.values():
        assert set(card.legality) == set(Format)
        assert set(card.banned) == set(Format)
        assert card.legality_source is LegalitySource.VAULT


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


@pytest.mark.parametrize(
    ("raw", "value"),
    [("0", 0), ("12", 12), ("", None), ("X", None), ("XX", None), ("X1", None),
     ("*", None), ("\N{ARABIC-INDIC DIGIT THREE}", None)],
)  # fmt: skip
def test_map_stat(raw: str, value: int | None) -> None:
    assert map_stat(raw) == value


@pytest.mark.parametrize(
    ("raw", "name"),
    [
        ("Comet Storm||Shock", "Comet Storm // Shock"),
        ("Null || Shock", "Null // Shock"),
        (" Inner Chi ", "Inner Chi"),
        ("Olé", "Olé"),
    ],
)
def test_map_name(raw: str, name: str) -> None:
    assert map_name(raw) == name


@pytest.mark.parametrize(
    ("typebox", "words"),
    [
        ("Warrior Weapon - Sword (2H)", {"warrior", "weapon", "sword", "2h"}),
        ("Generic Attack Reaction", {"generic", "attack-reaction"}),
        ("Shadow Runeblade Hero - Demon ", {"shadow", "runeblade", "hero", "demon"}),
        (
            "Generic Token \N{EN DASH} Disease Aura",
            {"generic", "token", "disease", "aura"},
        ),
        (
            "Wizard Action||Lightning Instant",
            {"wizard", "action", "lightning", "instant"},
        ),
        ("High Seas Macro - Landmark", {"high-seas", "macro", "landmark"}),
        ("Omens of the Third Age Macro", {"omens-of-the-third-age", "macro"}),
        ("", set()),
    ],
)
def test_type_words(typebox: str, words: set[str]) -> None:
    assert type_words(typebox) == words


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
    card = map_face(_face("goldfin-harpoon"), vault=_vault(cc=cc))
    assert (card.legality[Format.CC], card.banned[Format.CC]) == (legal, banned)
    assert card.legality_source is LegalitySource.VAULT


def test_living_legend_banned_in_vault_stays_not_legal() -> None:
    """The vault shows Dash (a Living Legend) as CC "banned"."""
    face = _face("dash-inventor-extraordinaire")
    retired = _vault(cc="banned", sage="not legal", living_legend=True)
    card = map_face(face, vault=retired)
    assert (card.legality[Format.CC], card.banned[Format.CC]) == (False, False)
    assert card.living_legend
    assert not map_face(face, vault=_vault()).living_legend


def test_living_legend_is_only_set_for_heroes() -> None:
    legend = _vault(cc="not legal", living_legend=True)
    assert not map_face(_face("nebula-blade"), vault=legend).living_legend
    assert map_face(_face("dorinthea-ironsong"), vault=legend).living_legend


def test_living_legend_legal_in_cc_is_not_retired() -> None:
    card = map_face(_face("aurora-shooting-star"), vault=_vault(living_legend=True))
    assert not card.living_legend
    assert card.legality[Format.CC]


def test_combined_vault_is_the_most_permissive() -> None:
    adult = _vault("viserai-the-forsaken", cc="legal", sage="not legal")
    young = _vault("viserai-between-worlds", cc="not legal", sage="banned")
    both = combined_vault([adult, young])
    assert (both.cc, both.sage) == ("legal", "banned")
    assert combined_vault([adult]) is adult
    legends = [_vault(living_legend=True), _vault(living_legend=False)]
    assert not combined_vault(legends).living_legend


def test_shared_back_face_takes_its_fronts_status(cards: dict[CardKey, Card]) -> None:
    chi = cards[CardKey("Inner Chi")]
    front = cards[CardKey("A Drop in the Ocean", Pitch.BLUE)]
    assert chi.legality == front.legality


def test_card_missing_from_the_snapshot_fails(raws: list[RawCard]) -> None:
    index = LegalityIndex(
        card for card in load_snapshot(SAMPLE_LEGALITY).cards if card.card_id != "kano"
    )
    with pytest.raises(LegalityError, match=r"1 cards are not in .*: kano"):
        map_cards(raws, index)
    with pytest.raises(LegalityError, match=r"cards are not in .*, \.\.\.; the"):
        map_cards(raws, LegalityIndex([]))


def test_same_key_different_cards_fail(raws: list[RawCard]) -> None:
    ole = next(raw for raw in raws if raw.card_id == "ol-3")
    other = ole.model_copy(update={"front": ole.front.model_copy(update={"cost": "5"})})
    with pytest.raises(CardDataError, match=r"Olé \(blue\): conflicting cards"):
        map_cards([*raws, other], _sample_index())


def test_differing_back_faces_of_one_key_fail(raws: list[RawCard]) -> None:
    drop = _raw("a-drop-in-the-ocean-3--inner-chi-3")
    assert drop.back is not None
    back = drop.back.model_copy(update={"textbox": "**Go again**"})
    kano = _raw("kano").model_copy(update={"back": back})
    others = [raw for raw in raws if raw.card_id != "kano"]
    with pytest.raises(CardDataError, match=r"Inner Chi: the back faces .* differ"):
        map_cards([*others, kano], _sample_index())


def test_back_face_named_like_its_front_is_the_front() -> None:
    """The vault repeats Min, Genius as its own back face: no back-face card."""
    kano = _raw("kano")
    looped = kano.model_copy(update={"back": kano.front})
    cards = map_cards([looped], _sample_index())
    assert list(cards) == [CardKey("Kano")]
    assert not cards[CardKey("Kano")].is_back_face
    assert cards[CardKey("Kano")].back_face_types == cards[CardKey("Kano")].types


@pytest.mark.parametrize(
    ("typebox", "what"),
    [("Generic Equipment - Head Chest", "zone"),
     ("Generic Weapon - Sword (1H) (2H)", "hand use")],
)  # fmt: skip
def test_ambiguous_zone_or_hand_fails(typebox: str, what: str) -> None:
    with pytest.raises(CardDataError, match=what):
        map_face(_face("goldfin-harpoon", typebox=typebox), vault=_vault())


def test_classes_and_talents_do_not_overlap() -> None:
    assert CLASSES.isdisjoint(TALENTS)
    assert "generic" not in CLASSES


def test_named_heroes(cards: dict[CardKey, Card]) -> None:
    """A type line naming a hero moniker (owner decision 2026-11-12)."""
    assert cards[CardKey("Sticky Fingers")].named_heroes == {"scurv"}
    assert cards[CardKey("Scurv, Stowaway")].named_heroes == frozenset()
    assert cards[CardKey("Polly Cranka")].named_heroes == {"puffin"}
    named = {key.name for key, card in cards.items() if card.named_heroes}
    assert named == {"Sticky Fingers", "Polly Cranka"}


def test_hero_monikers() -> None:
    faces = [
        _raw(card_id).front
        for card_id in ("scurv-stowaway", "kano", "dorinthea-ironsong", "parry-blade")
    ]
    assert hero_monikers(faces) == {"scurv", "kano", "dorinthea-ironsong"}


def test_hero_monikers_include_specializations() -> None:
    """Specialization keywords add monikers that are only part of a name."""
    steelblade = _face("glistening-steelblade-2")
    two = steelblade.model_copy(update={"textbox": "**Dromai or Fai Specialization**"})
    assert hero_monikers([steelblade, two]) == {"dorinthea", "dromai", "fai"}


MONIKERS = frozenset({"scurv", "arakni", "ser-boltyn", "kassai-of-the-golden-sand"})


@pytest.mark.parametrize(
    ("typebox", "expected"),
    [
        ("Scurv Companion - Off-Hand Ally", {"scurv"}),
        ("Arakni Mentor", {"arakni"}),
        ("Ser Boltyn Companion", {"ser-boltyn"}),  # multi-word moniker
        ("Kassai of the Golden Sand Ally", {"kassai-of-the-golden-sand"}),
        ("Omens of the Third Age Macro", set()),  # "of", "the" are no monikers
        ("Ser - Boltyn Ally", set()),  # a run does not cross a separator
        ("Ser||Boltyn Ally", set()),  # nor the halves of a split card
        ("Generic Action - Attack", set()),
    ],
)
def test_map_named_heroes(typebox: str, expected: set[str]) -> None:
    face = _face("sticky-fingers", typebox=typebox)
    assert map_named_heroes(face, MONIKERS) == expected


def test_heroes_name_no_hero() -> None:
    hero = _face("scurv-stowaway")
    assert map_named_heroes(hero, frozenset({"scurv", "pirate"})) == frozenset()


@pytest.mark.parametrize(
    "typebox",
    [
        "Guardian / Action",  # right side has no supertype
        "Guardian Action / Warrior",  # left side is not only supertypes
        "Guardian / Warrior Action||Generic Instant",  # hybrid split card
    ],
)
def test_unreadable_hybrid_type_line_fails(typebox: str) -> None:
    face = _face("a-bit-off-the-side-1", typebox=typebox)
    with pytest.raises(CardDataError, match="hybrid type line"):
        map_face(face, vault=_vault())


NOT_TALENT_WORDS = frozenset({"Arakni", "Puffin", "Scurv"})
"""Words of the vault's talent column that are hero monikers, not talents."""

SET_NAME_WORDS = frozenset({"Omens of the Third Age", "Outbreak", "Rosetta"})
"""Words of the vault's talent column that are set names (Macro and token types)."""


@pytest.mark.slow
def test_vault_class_and_talent_columns_are_known() -> None:
    """A new class or talent in the card data fails here (extend the lists)."""
    path = downloaded_card_csv()
    if path is None:
        pytest.skip("card data not downloaded (scripts/fetch_cards.py)")
    classes: set[str] = set()
    talents: set[str] = set()
    for raw in load_raw_cards(path):
        for face in (raw.front, raw.back):
            if face is not None:
                classes.update(face.classes)
                talents.update(face.talents)
    assert {to_slug(word) for word in classes} - CLASSES == {"generic"}
    unknown = talents - NOT_TALENT_WORDS - SET_NAME_WORDS
    assert {to_slug(word) for word in unknown} <= TALENTS


@pytest.mark.slow
def test_map_downloaded_card_data(pinned_card_db: CardDatabase) -> None:
    """Invariants of the real data (it changes under the test: no exact counts)."""
    cards = {card.key: card for card in pinned_card_db}
    back_faces = {key.name for key, card in cards.items() if card.is_back_face}
    assert {
        "Teklovossen, the Mechropotent",
        "Nitro Mechanoid",
        "Blasmophet, Levia Consumed",
        "Inner Chi",
    } <= back_faces
    assert "Fyendal's Spring Tunic" not in back_faces  # also printed on its own
    levia = cards[CardKey("Levia, Redeemed")]
    assert not levia.is_back_face
    assert levia.back_face_types == cards[CardKey("Blasmophet, Levia Consumed")].types
    assert all(card.is_hero for card in cards.values() if card.living_legend)
    assert cards[CardKey("Dash I/O")].living_legend
    heroes = {card.key.name: card for card in cards.values() if card.is_hero}
    for name in ("Chane", "Briar", "Oldhim", "Oscilio"):  # benched in SAGE
        assert heroes[name].banned[Format.SAGE]
    for name in ("Kano", "Kayo", "Ira, Crimson Haze"):
        assert heroes[name].legality[Format.SAGE]
        assert not heroes[name].banned[Format.SAGE]
    flips = {card.key for card in cards.values() if card.flips_to_demi_hero}
    assert CardKey("Singularity", Pitch.RED) in flips
    assert all(cards[key].counts_in_match_deck for key in flips)
    for card in cards.values():
        if card.hybrid_supertypes:
            first, second = card.hybrid_supertypes
            assert first
            assert second
            assert first | second == card.supertypes, card.key
        assert card.essence <= SUPERTYPES
        assert not card.essence or card.is_hero, card.key
        if card.is_hero:
            assert card.key.pitch is Pitch.WHITE
        if card.is_deck_equipment:  # Evo cards, Necromancer action equipment
            assert card.counts_in_match_deck
        # A card with a hand use is a loadout item, deck equipment, a back face
        # or a non-deck entry.
        if card.hand_use is not None:
            assert (
                card.is_equipment
                or card.is_weapon
                or card.is_deck_equipment
                or card.is_back_face
                or card.is_non_deck  # Event equipment (Bloodied Shield), placeholders
            ), card.key
    assert sum(bool(card.hybrid_supertypes) for card in cards.values()) > 0
    bravo = cards[CardKey("Bravo, Star of the Show")]
    assert bravo.essence == {"earth", "ice", "lightning"}
    perched = {card.key.name for card in cards.values() if card.is_perched}
    assert {"Polly Cranka", "Sticky Fingers"} <= perched
    named = {
        card.key.name: card.named_heroes for card in cards.values() if card.named_heroes
    }
    assert named["Polly Cranka"] == {"puffin"}
    assert named["Sticky Fingers"] == {"scurv"}
    assert named["The Hand that Pulls the Strings"] == {"arakni"}
    assert cards[CardKey("Soul of Existence", Pitch.PURPLE)].counts_in_match_deck
    placeholders = [
        card for card in cards.values() if "placeholder" in card.key.name.casefold()
    ]
    assert placeholders
    for card in placeholders:
        assert card.is_non_deck, card.key
        assert not card.is_equipment, card.key
        assert not card.is_weapon, card.key
        assert not card.counts_toward_decklist, card.key


@pytest.mark.slow
def test_placeholder_looking_entries_are_named_placeholder() -> None:
    """A placeholder entry the name rule would miss fails here (owner decides)."""
    path = downloaded_card_csv()
    if path is None:
        pytest.skip("card data not downloaded (scripts/fetch_cards.py)")
    missed = [
        raw.card_id
        for raw in load_raw_cards(path)
        if "placeholder"
        in f"{raw.card_id} {raw.front.name} {raw.front.typebox} {raw.front.textbox}".casefold()
        and not raw.front.name.startswith(PLACEHOLDER_PREFIX)
    ]
    assert not missed
