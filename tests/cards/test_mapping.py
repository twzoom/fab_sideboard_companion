"""Tests for mapping raw vault cards to domain cards."""

import datetime as dt
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.legality import (
    CardLegality,
    LegalityData,
    LegalityError,
    Status,
    load_legality_data,
)
from fab_sideboard_companion.cards.mapping import (
    PLACEHOLDER_PREFIX,
    card_facts,
    hero_monikers,
    map_cards,
    map_face,
    map_name,
    map_named_heroes,
    map_pitch,
    map_stat,
    token_names,
    type_words,
)
from fab_sideboard_companion.cards.schema import (
    CardDataError,
    RawCard,
    RawFace,
    load_raw_cards,
)
from fab_sideboard_companion.cards.tokens import TokenNames
from fab_sideboard_companion.domain.cards import (
    CLASSES,
    SUPERTYPES,
    TALENTS,
    Card,
    CardKey,
    to_slug,
)
from fab_sideboard_companion.domain.enums import EquipZone, Format, HandUse, Pitch

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase

SAMPLE = Path(__file__).parent.parent / "fixtures" / "cards_sample.csv"
SAMPLE_LEGALITY = Path(__file__).parent.parent / "fixtures" / "legality_sample.json"


@pytest.fixture(scope="module")
def raws() -> list[RawCard]:
    return load_raw_cards(SAMPLE)


@pytest.fixture(scope="module")
def cards(raws: list[RawCard]) -> dict[CardKey, Card]:
    return map_cards(raws, _sample_legality())


def _sample_legality() -> LegalityData:
    return load_legality_data(SAMPLE_LEGALITY)


def _no_lists() -> LegalityData:
    """Return the sample release dates with empty policy lists (for a few cards)."""
    sample = _sample_legality()
    empty = sample.policy.model_copy(
        update=dict.fromkeys(type(sample.policy).model_fields, ())
    )
    return sample.model_copy(update={"policy": empty})


def _raw(card_id: str) -> RawCard:
    return next(raw for raw in load_raw_cards(SAMPLE) if raw.card_id == card_id)


def _face(card_id: str, **changes: object) -> RawFace:
    return _raw(card_id).front.model_copy(update=changes)


def _legality(
    cc: Status = "legal",
    sage: Status = "legal",
    ll: Status = "legal",
    *,
    living_legend: bool = False,
    ll_restricted: bool = False,
) -> CardLegality:
    date = dt.date(2025, 1, 31)
    return CardLegality(cc, sage, ll, living_legend, ll_restricted, release_date=date)


ALL = {Format.CC: True, Format.SAGE: True, Format.LL: True}
NONE = {Format.CC: False, Format.SAGE: False, Format.LL: False}
CC_AND_LL = {Format.CC: True, Format.SAGE: False, Format.LL: True}
CC_AND_SAGE_BANS = {Format.CC: True, Format.SAGE: True, Format.LL: False}
LL_ONLY = {Format.CC: False, Format.SAGE: False, Format.LL: True}

# Expected field and property values per fixture card ("field by field").
EXPECTED: dict[CardKey, dict[str, object]] = {
    CardKey("Goldfin Harpoon"): {  # pitchless deck card
        "cost": 0, "power": 2, "defense": None,
        "types": {"pirate", "ranger", "action", "arrow", "attack"},
        "keywords": set(),
        "classes": {"pirate", "ranger"}, "talents": set(), "legendary": False,
        "legality": ALL, "banned": NONE,
        "counts_toward_decklist": True, "counts_in_match_deck": True,
        "sideboardable": True,
    },
    CardKey("Crouching Tiger"): {  # Ephemeral
        "cost": 0, "power": 0, "defense": None,
        "types": {"ninja", "action", "attack"},
        "keywords": {"ephemeral", "go-again"},
        "classes": {"ninja"}, "talents": set(), "legendary": False,
        "legality": ALL, "banned": NONE,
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
        "legendary": True, "is_back_face": False,
        "counts_in_match_deck": True, "sideboardable": True,
    },
    CardKey("Teklovossen, the Mechropotent"): {  # back face of Singularity
        "is_back_face": True, "is_demi_hero": True,
        "classes": {"mechanologist"}, "talents": {"shadow"}, "equip_zone": None,
        "is_equipment": False, "counts_toward_decklist": False,
        "counts_in_match_deck": False, "sideboardable": False,
    },
    CardKey("Construct Nitro Mechanoid", Pitch.YELLOW): {
        "counts_in_match_deck": True,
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
        "essence": {"lightning"}, "is_hero": True, "legality": LL_ONLY, "banned": NONE,
        "classes": {"runeblade"}, "talents": {"elemental"}, "living_legend": True,
        "counts_toward_decklist": False,
    },
    CardKey("Dorinthea Ironsong"): {
        "is_hero": True, "living_legend": False, "legality": CC_AND_LL,
    },
    CardKey("Levia, Redeemed"): {  # front face (the vault names it)
        "is_back_face": False, "is_demi_hero": True, "living_legend": False,
        "counts_toward_decklist": True,
        "counts_in_match_deck": False, "sideboardable": False,
    },
    CardKey("Blasmophet, Levia Consumed"): {  # its back face
        "is_back_face": True, "is_demi_hero": True,
        "counts_toward_decklist": False, "sideboardable": False,
    },
    CardKey("Kano"): {  # young hero, SAGE legal
        "legality": {Format.CC: False, Format.SAGE: True, Format.LL: False},
        "banned": NONE, "release_date": dt.date(2020, 3, 27),
    },
    CardKey("Chane"): {  # benched in SAGE: legal and banned
        "legality": {Format.CC: False, Format.SAGE: True, Format.LL: False},
        "banned": {Format.CC: False, Format.SAGE: True, Format.LL: False},
        "living_legend": False,
    },
    CardKey("Kayo, Armed and Dangerous"): {  # Living Legend (policy table)
        "legality": LL_ONLY, "banned": NONE, "living_legend": True,
    },
    CardKey("Dash, Inventor Extraordinaire"): {  # Living Legend (policy table)
        "legality": LL_ONLY, "banned": NONE, "is_hero": True,
        "living_legend": True,
    },
    CardKey("Nebula Blade"): {  # a Living Legend weapon (sample table)
        "legality": {Format.CC: False, Format.SAGE: True, Format.LL: True},
        "banned": NONE, "living_legend": False,
    },
    CardKey("Brand with Cinderclaw", Pitch.RED): {  # CC legal
        "legality": ALL, "banned": NONE,
    },

    CardKey("Ball Lightning", Pitch.YELLOW): {  # banned in both formats
        "legality": ALL, "banned": CC_AND_SAGE_BANS,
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
        "is_deck_equipment": False, "legality": CC_AND_LL, "banned": NONE,
        "counts_toward_decklist": True, "counts_in_match_deck": False,
        "sideboardable": True,
    },
    CardKey("Soul of Existence", Pitch.PURPLE): {  # the one purple card
        "types": {"shadow", "resource", "gem"}, "talents": {"shadow"},
        "legendary": True, "counts_in_match_deck": True, "legality": CC_AND_LL,
    },
    CardKey("Violent Gusto", Pitch.RED): {
        "cost": 2, "power": 6, "defense": 3, "keywords": set(),
        "types": {"generic", "action", "attack"}, "counts_in_match_deck": True,
    },
    CardKey("Bravo, Star of the Show"): {  # Essence written with commas
        "essence": {"earth", "ice", "lightning"},
        "keywords": {"essence-of-earth-ice-and-lightning", "dominate", "go-again"},
    },
    CardKey("Fabric of Spring", Pitch.YELLOW): {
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
        assert card.release_date is not None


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
    ("status", "legal", "banned"),
    [("legal", True, False), ("banned", True, True), ("not legal", False, False)],
)
def test_status_maps_to_legality_and_ban(
    status: Status, *, legal: bool, banned: bool
) -> None:
    card = map_face(_face("goldfin-harpoon"), legality=_legality(sage=status))
    assert (card.legality[Format.SAGE], card.banned[Format.SAGE]) == (legal, banned)
    assert (card.legality[Format.CC], card.banned[Format.CC]) == (True, False)
    assert card.release_date == dt.date(2025, 1, 31)


@pytest.mark.parametrize(
    ("status", "legal", "banned"),
    [("legal", True, False), ("banned", True, True), ("not legal", False, False)],
)
def test_living_legend_status_maps_to_legality_and_ban(
    status: Status, *, legal: bool, banned: bool
) -> None:
    card = map_face(_face("goldfin-harpoon"), legality=_legality(ll=status))
    assert (card.legality[Format.LL], card.banned[Format.LL]) == (legal, banned)
    assert (card.legality[Format.CC], card.banned[Format.CC]) == (True, False)


@pytest.mark.parametrize("restricted", [True, False])
def test_restricted_is_set_for_living_legend(*, restricted: bool) -> None:
    legality = _legality(ll_restricted=restricted)
    card = map_face(_face("goldfin-harpoon"), legality=legality)
    assert card.restricted == {Format.LL: restricted}


def test_living_legend_is_only_set_for_heroes() -> None:
    legend = _legality(cc="not legal", living_legend=True)
    assert not map_face(_face("nebula-blade"), legality=legend).living_legend
    assert map_face(_face("dorinthea-ironsong"), legality=legend).living_legend


def test_shared_back_face_takes_its_fronts_status(cards: dict[CardKey, Card]) -> None:
    chi = cards[CardKey("Inner Chi")]
    front = cards[CardKey("A Drop in the Ocean", Pitch.BLUE)]
    assert chi.legality == front.legality


def test_legality_lists_that_do_not_fit_fail(raws: list[RawCard]) -> None:
    sample = _sample_legality()
    promos = sample.policy.model_copy(update={"special_use_promos": ("Nope",)})
    with pytest.raises(LegalityError, match="'Nope' matches no card"):
        map_cards(raws, sample.model_copy(update={"policy": promos}))
    dates = dict(sample.release_dates)
    del dates["Arcane Rising"]
    undated = sample.model_copy(update={"release_dates": dates})
    with pytest.raises(LegalityError, match=r"don't know 1 products .*'Arcane Rising'"):
        map_cards(raws, undated)


def test_card_facts(raws: list[RawCard]) -> None:
    kano = card_facts(_raw("kano"))
    assert (kano.key, kano.hero, kano.young) == (CardKey("Kano"), True, True)
    assert kano.rarities == {"token"}
    assert kano.products == {"Arcane Rising"}
    sink = card_facts(_raw("sink-below-1"))
    assert (sink.hero, sink.young) == (False, False)
    assert {"common", "gold", "promo", "promo-marvel", "rare"} == sink.rarities


def test_card_facts_has_type_words() -> None:
    raw = _raw("kano")
    front = raw.front.model_copy(update={"typebox": "Guardian Hero - Pit-Fighter"})
    facts = card_facts(raw.model_copy(update={"front": front}))
    assert facts.types == {"guardian", "hero", "pit-fighter"}


def test_same_key_different_cards_fail(raws: list[RawCard]) -> None:
    ole = next(raw for raw in raws if raw.card_id == "ol-3")
    other = ole.model_copy(update={"front": ole.front.model_copy(update={"cost": "5"})})
    with pytest.raises(CardDataError, match=r"Olé \(blue\): conflicting cards"):
        map_cards([*raws, other], _sample_legality())


def test_same_key_different_wording_keeps_the_first(raws: list[RawCard]) -> None:
    """New wording on one of two card ids must not stop the card data loading."""
    ole = next(raw for raw in raws if raw.card_id == "ol-3")
    front = ole.front.model_copy(update={"textbox": "Other words."})
    other = ole.model_copy(update={"front": front})
    key = CardKey("Olé", Pitch.BLUE)
    first = map_cards(raws, _sample_legality())[key]
    assert first.text
    assert map_cards([*raws, other], _sample_legality())[key] == first


def test_differing_back_faces_of_one_key_fail(raws: list[RawCard]) -> None:
    drop = _raw("a-drop-in-the-ocean-3--inner-chi-3")
    assert drop.back is not None
    back = drop.back.model_copy(update={"textbox": "**Go again**"})
    kano = _raw("kano").model_copy(update={"back": back})
    others = [raw for raw in raws if raw.card_id != "kano"]
    with pytest.raises(CardDataError, match=r"Inner Chi: the back faces .* differ"):
        map_cards([*others, kano], _sample_legality())


def test_back_face_named_like_its_front_is_the_front() -> None:
    """The vault repeats Min, Genius as its own back face: no back-face card."""
    kano = _raw("kano")
    looped = kano.model_copy(update={"back": kano.front})
    cards = map_cards([looped], _no_lists())
    assert list(cards) == [CardKey("Kano")]
    assert not cards[CardKey("Kano")].is_back_face


@pytest.mark.parametrize(
    ("typebox", "what"),
    [("Generic Equipment - Head Chest", "zone"),
     ("Generic Weapon - Sword (1H) (2H)", "hand use")],
)  # fmt: skip
def test_ambiguous_zone_or_hand_fails(typebox: str, what: str) -> None:
    with pytest.raises(CardDataError, match=what):
        map_face(_face("goldfin-harpoon", typebox=typebox), legality=_legality())


def test_classes_and_talents_do_not_overlap() -> None:
    assert CLASSES.isdisjoint(TALENTS)
    assert "generic" not in CLASSES


def test_named_heroes(cards: dict[CardKey, Card]) -> None:
    """A type line naming a hero moniker (owner decision)."""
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
        map_face(face, legality=_legality())


NOT_TALENT_WORDS = frozenset({"Arakni", "Puffin", "Scurv"})
"""Words of the vault's talent column that are hero monikers, not talents."""

SET_NAME_WORDS = frozenset({"Omens of the Third Age", "Outbreak", "Rosetta"})
"""Words of the vault's talent column that are set names (Macro and token types)."""


@pytest.mark.slow
def test_vault_class_and_talent_columns_are_known(
    downloaded_raw_cards: tuple[RawCard, ...],
) -> None:
    """A new class or talent in the card data fails here (extend the lists)."""
    classes: set[str] = set()
    talents: set[str] = set()
    for raw in downloaded_raw_cards:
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
    assert all(card.is_hero for card in cards.values() if card.living_legend)
    assert cards[CardKey("Dash I/O")].living_legend
    heroes = {card.key.name: card for card in cards.values() if card.is_hero}
    for name in ("Chane", "Briar", "Oldhim", "Oscilio"):  # benched in SAGE
        assert heroes[name].banned[Format.SAGE]
    for name in ("Kano", "Kayo", "Ira, Crimson Haze"):
        assert heroes[name].legality[Format.SAGE]
        assert not heroes[name].banned[Format.SAGE]
    assert cards[CardKey("Singularity", Pitch.RED)].counts_in_match_deck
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
def test_placeholder_looking_entries_are_named_placeholder(
    downloaded_raw_cards: tuple[RawCard, ...],
) -> None:
    """A placeholder entry the name rule would miss fails here (owner decides)."""
    missed = [
        raw.card_id
        for raw in downloaded_raw_cards
        if "placeholder"
        in f"{raw.card_id} {raw.front.name} {raw.front.typebox} {raw.front.textbox}".casefold()
        and not raw.front.name.startswith(PLACEHOLDER_PREFIX)
    ]
    assert not missed


def test_map_keyword_ways() -> None:
    text = (
        "**Go again**{br}If it has **stealth**, it gets **go again**.{br}**Legendary**"
    )
    card = map_face(_face("goldfin-harpoon", textbox=text), legality=_legality())
    assert card.keywords == {"go-again", "stealth", "legendary"}
    assert card.unconditional_keywords == {"go-again", "legendary"}
    assert card.conditional_keywords == {"go-again"}
    assert card.reference_keywords == {"stealth"}
    assert card.text == "Go again\nIf it has stealth, it gets go again.\nLegendary"


def test_token_names() -> None:
    """Faces with Token in the type line; Ash also matches in lowercase."""
    base = _face("sticky-fingers")
    gold = base.model_copy(update={"name": "Gold", "typebox": "Generic Token - Item"})
    ash = base.model_copy(update={"name": "Ash", "typebox": "Draconic Token - Ash"})
    gate = base.model_copy(
        update={"name": "Gate to i'Arathael", "typebox": "Shadow Token - Aura"}
    )
    names = token_names([base, gold, ash, gate])
    assert names == TokenNames(
        {"Gold": "gold", "Ash": "ash", "Gate to i'Arathael": "gate-to-iarathael"},
        frozenset({"Ash"}),
    )


def test_token_facts() -> None:
    """``map_face`` fills the token facts, except on token cards."""
    tokens = TokenNames({"Gold": "gold", "Silver": "silver"})
    text = "Create a Gold token. Destroy a Silver you control."
    face = _face("sticky-fingers", textbox=text)
    card = map_face(face, legality=_legality(), tokens=tokens)
    assert card.tokens_made == {"gold"}
    assert card.tokens_used == {"silver"}
    token = face.model_copy(update={"typebox": "Generic Token - Item"})
    token_card = map_face(token, legality=_legality(), tokens=tokens)
    assert token_card.tokens_made == token_card.tokens_used == frozenset()
    plain = map_face(face, legality=_legality())
    assert plain.tokens_made == plain.tokens_used == frozenset()
