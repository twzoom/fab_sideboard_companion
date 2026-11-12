"""Tests for deck-level validation."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import FlagLevel, Format, Pitch
from fab_sideboard_companion.formats.rules import CC_RULES
from fab_sideboard_companion.formats.validate import (
    CARD_BANNED,
    CARD_NOT_LEGAL,
    DECKLIST_TOO_LARGE,
    DECKLIST_UNDER_MAX,
    HERO_BANNED,
    HERO_NOT_LEGAL,
    HERO_RESTRICTION,
    MENTOR_NEEDS_YOUNG_HERO,
    NOT_IN_CARD_POOL,
    SPECIALIZATION_MISMATCH,
    SUPERTYPE_MISMATCH,
    TOO_MANY_COPIES,
    card_pool_flags,
    copy_limit,
    copy_limit_flag,
    has_moniker,
    legality_flags,
    specializations,
    validate_deck,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.decklist import ZoneCounts

DORINTHEA = CardKey("Dorinthea Ironsong")  # Warrior, CC legal
AURORA = CardKey("Aurora, Shooting Star")  # Elemental Runeblade, Living Legend
KANO = CardKey("Kano")  # young Wizard
EMPEROR = CardKey("Emperor, Dracai of Aesir")  # only red cards; not CC legal

SINK_BELOW = CardKey("Sink Below", Pitch.RED)  # Generic
STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)  # Dorinthea Spec.
BIT_OFF = CardKey("A Bit off the Side", Pitch.RED)  # Guardian / Warrior hybrid
BLOOD_ON_HANDS = CardKey("Blood on Her Hands", Pitch.YELLOW)  # Kassai Spec.
PARRY_BLADE = CardKey("Parry Blade")  # Warrior weapon
ARCANE_LANTERN = CardKey("Arcane Lantern")  # Generic off-hand
COPPER_COG = CardKey("Copper Cog", Pitch.BLUE)  # Mechanologist, Unlimited
DROP_IN_OCEAN = CardKey("A Drop in the Ocean", Pitch.BLUE)  # Mystic, Legendary
BALL_LIGHTNING = CardKey("Ball Lightning", Pitch.RED)  # Lightning, CC banned
HALA = CardKey("Hala Goldenhelm")  # Warrior Mentor, CC legal per the vault
NEBULA_BLADE = CardKey("Nebula Blade")  # Runeblade 2H weapon, Living Legend
AETHER_FLARE = CardKey("Aether Flare", Pitch.RED)  # Wizard
COSMIC_AWAKENING = CardKey("Cosmic Awakening", Pitch.BLUE)  # Mystic
COMET_STORM = CardKey("Comet Storm // Shock", Pitch.RED)  # Wizard // Lightning
CROUCHING_TIGER = CardKey("Crouching Tiger")  # Ninja, Ephemeral
ARAKNI_REDBACK = CardKey("Arakni, Redback")  # Chaos Assassin Demi-Hero
ALLUVION = CardKey("Alluvion Constellas")  # Wizard chest
GOLDFIN_HARPOON = CardKey("Goldfin Harpoon")  # pitchless Pirate Ranger deck card

LEGAL_MAIN = {SINK_BELOW: 3, STEELBLADE: 3, BIT_OFF: 3}
LEGAL_LOADOUT = {PARRY_BLADE: 1, ARCANE_LANTERN: 1}
UNDER = DECKLIST_UNDER_MAX


@dataclass(frozen=True)
class Case:
    """One deck and the flag codes it must raise (nothing else)."""

    id: str
    expected: frozenset[str]
    zones: ZoneCounts
    hero: CardKey = DORINTHEA


CASES = [
    Case(
        "legal deck under max: generic, hybrid and specialization fit",
        frozenset({UNDER}),
        zones={"main": LEGAL_MAIN, "default_loadout": LEGAL_LOADOUT},
    ),
    Case(
        "decklist over max",
        frozenset({DECKLIST_TOO_LARGE, TOO_MANY_COPIES}),
        zones={"main": {SINK_BELOW: 81}},
    ),
    Case(
        "unlimited card at exactly max",
        frozenset({SUPERTYPE_MISMATCH}),
        zones={"main": {COPPER_COG: 80}},
    ),
    Case(
        "copies summed across zones",
        frozenset({UNDER, TOO_MANY_COPIES}),
        zones={"main": {SINK_BELOW: 3}, "side_cards": {SINK_BELOW: 1}},
    ),
    Case(
        "legendary capped at one",
        frozenset({UNDER, TOO_MANY_COPIES, SUPERTYPE_MISMATCH}),
        zones={"main": {DROP_IN_OCEAN: 2}},
    ),
    Case(
        "banned card",
        frozenset({UNDER, CARD_BANNED, SUPERTYPE_MISMATCH}),
        zones={"main": {BALL_LIGHTNING: 1}},
    ),
    Case(
        "Mentor without young hero",
        frozenset({UNDER, MENTOR_NEEDS_YOUNG_HERO}),
        zones={"main": {HALA: 1}},
    ),
    Case(
        "card not legal (non-hero Living Legend; vault says not legal)",
        frozenset({UNDER, CARD_NOT_LEGAL, SUPERTYPE_MISMATCH}),
        zones={"side_equipment": {NEBULA_BLADE: 1}},
    ),
    Case(
        "Living Legend hero; Essence of Lightning lets in a Lightning card",
        frozenset({UNDER, HERO_NOT_LEGAL, CARD_BANNED}),
        zones={"main": {BALL_LIGHTNING: 1}},
        hero=AURORA,
    ),
    Case(
        "class mismatch",
        frozenset({UNDER, SUPERTYPE_MISMATCH}),
        zones={"main": {AETHER_FLARE: 1}},
    ),
    Case(
        "talent mismatch",
        frozenset({UNDER, SUPERTYPE_MISMATCH}),
        zones={"main": {COSMIC_AWAKENING: 1}},
    ),
    Case(
        "split card needs the supertypes of both halves",
        frozenset({UNDER, SUPERTYPE_MISMATCH}),
        zones={"main": {COMET_STORM: 1}},
    ),
    Case(
        "specialization of another hero",
        frozenset({UNDER, SPECIALIZATION_MISMATCH}),
        zones={"main": {BLOOD_ON_HANDS: 1}},
    ),
    Case(
        "ephemeral card",
        frozenset({UNDER, NOT_IN_CARD_POOL, SUPERTYPE_MISMATCH}),
        zones={"main": {CROUCHING_TIGER: 1}},
    ),
    Case(
        "Emperor with only red deck cards (and pitchless equipment)",
        frozenset({UNDER, HERO_NOT_LEGAL}),
        zones={
            "main": {AETHER_FLARE: 3, SINK_BELOW: 3, BIT_OFF: 3},
            "default_loadout": {ALLUVION: 1},
        },
        hero=EMPEROR,
    ),
    Case(
        "Emperor with a blue deck card and a pitchless deck card, also in side",
        frozenset({UNDER, HERO_NOT_LEGAL, HERO_RESTRICTION, SUPERTYPE_MISMATCH}),
        zones={
            "main": {AETHER_FLARE: 3, COSMIC_AWAKENING: 1},
            "side_cards": {GOLDFIN_HARPOON: 1},
        },
        hero=EMPEROR,
    ),
    Case(
        "Demi-Hero and sideboard equipment are checked",
        frozenset({UNDER, SUPERTYPE_MISMATCH}),
        zones={"demi_heroes": {ARAKNI_REDBACK: 1}, "side_equipment": {ALLUVION: 1}},
    ),
]


@pytest.mark.parametrize("case", CASES, ids=[case.id for case in CASES])
def test_deck_validation_cases(card_db: CardDatabase, case: Case) -> None:
    deck = DeckList(case.hero, card_db, **case.zones)
    flags = validate_deck(deck, card_db, Format.CC)
    assert {flag.code for flag in flags} == case.expected
    assert all(
        flag.level is (FlagLevel.WARNING if flag.code == UNDER else FlagLevel.ERROR)
        for flag in flags
    )


def test_flags_name_the_cards(card_db: CardDatabase) -> None:
    deck = DeckList(
        DORINTHEA,
        card_db,
        main={AETHER_FLARE: 1},
        demi_heroes={ARAKNI_REDBACK: 1},
    )
    flags = validate_deck(deck, card_db, Format.CC)
    mismatches = {f.subject: f.message for f in flags if f.code == SUPERTYPE_MISMATCH}
    assert mismatches == {
        str(AETHER_FLARE): (
            "Aether Flare (red) needs class/talent wizard, "
            "which Dorinthea Ironsong lacks"
        ),
        str(ARAKNI_REDBACK): (
            "Arakni, Redback needs class/talent assassin/chaos, "
            "which Dorinthea Ironsong lacks"
        ),
    }
    (under,) = flags.warnings
    assert under.subject == "decklist"
    assert under.message == "Decklist has 2 cards, under the maximum of 80"


def test_hybrid_card_needs_one_side(card_db: CardDatabase) -> None:
    hybrid = card_db.get(BIT_OFF)
    (flag,) = card_pool_flags(hybrid, card_db.get(KANO))
    assert flag.code == SUPERTYPE_MISMATCH
    assert "needs class/talent guardian or warrior" in flag.message
    guardian = card_db.get(DORINTHEA).model_copy(
        update={"classes": frozenset({"guardian"})}
    )
    assert card_pool_flags(hybrid, guardian) == []


def test_mentor_fits_young_hero(card_db: CardDatabase) -> None:
    young_warrior = card_db.get(KANO).model_copy(
        update={"classes": frozenset({"warrior"})}
    )
    assert card_pool_flags(card_db.get(HALA), young_warrior) == []


def test_banned_hero(card_db: CardDatabase) -> None:
    hero = card_db.get(DORINTHEA)
    banned = hero.model_copy(update={"banned": {Format.CC: True}})
    (flag,) = legality_flags(banned, Format.CC)
    assert (flag.code, flag.message) == (
        HERO_BANNED,
        "Hero Dorinthea Ironsong is banned in CC",
    )
    assert legality_flags(hero, Format.CC) == []


def test_living_legend_hero_message(card_db: CardDatabase) -> None:
    (flag,) = legality_flags(card_db.get(AURORA), Format.CC)
    assert flag.message.endswith("is not legal in CC (Living Legend)")


def test_copy_limits(card_db: CardDatabase) -> None:
    assert copy_limit(card_db.get(SINK_BELOW), CC_RULES) == CC_RULES.max_copies
    assert copy_limit(card_db.get(DROP_IN_OCEAN), CC_RULES) == 1
    assert copy_limit(card_db.get(COPPER_COG), CC_RULES) is None
    assert copy_limit_flag(card_db.get(SINK_BELOW), 3, CC_RULES) is None
    flag = copy_limit_flag(card_db.get(DROP_IN_OCEAN), 2, CC_RULES)
    assert flag is not None
    assert flag.message == (
        "2 copies of A Drop in the Ocean (blue), at most 1 allowed (Legendary)"
    )
    same = copy_limit_flag(card_db.get(DROP_IN_OCEAN), 2, CC_RULES)
    other = copy_limit_flag(card_db.get(DROP_IN_OCEAN), 3, CC_RULES)
    assert same is not None
    assert other is not None
    assert flag.fingerprint == same.fingerprint != other.fingerprint


def test_specializations(card_db: CardDatabase) -> None:
    assert specializations(card_db.get(STEELBLADE)) == {"dorinthea"}
    assert specializations(card_db.get(SINK_BELOW)) == frozenset()
    two = card_db.get(STEELBLADE).model_copy(
        update={"keywords": frozenset({"dromai-or-fai-specialization"})}
    )
    assert specializations(two) == {"dromai", "fai"}


@pytest.mark.parametrize(
    ("hero_name", "moniker", "expected"),
    [
        ("Dorinthea Ironsong", "dorinthea", True),
        ("Dorinthea", "dorinthea", True),
        ("Ser Boltyn, Breaker of Dawn", "boltyn", True),
        ("Dash I/O", "dash", True),
        ("Data Doll MKII", "data-doll", True),
        ("Kassai of the Golden Sand", "kassai", True),
        ("Kassai, Cintari Sellsword", "kassai", True),
        ("Ruu'di, Gem Keeper", "ruu'di", True),
        ("Dorinthea Ironsong", "kassai", False),
        ("Aurora, Shooting Star", "shooting", False),
        ("Dashing Hero", "dash", False),
    ],
)
def test_has_moniker(
    card_db: CardDatabase, hero_name: str, moniker: str, *, expected: bool
) -> None:
    hero = card_db.get(DORINTHEA).model_copy(update={"key": CardKey(hero_name)})
    assert has_moniker(hero, moniker) is expected


def test_sage_not_yet_supported(card_db: CardDatabase) -> None:
    deck = DeckList(DORINTHEA, card_db, main=LEGAL_MAIN)
    with pytest.raises(NotImplementedError, match="T66"):
        validate_deck(deck, card_db, Format.SAGE)


def test_hero_restriction_flag(card_db: CardDatabase) -> None:
    deck = DeckList(
        EMPEROR,
        card_db,
        main={AETHER_FLARE: 1, COSMIC_AWAKENING: 1},
        side_cards={GOLDFIN_HARPOON: 1},
        default_loadout={ALLUVION: 1},
    )
    flags = [
        f for f in validate_deck(deck, card_db, Format.CC) if f.code == HERO_RESTRICTION
    ]
    assert all(f.level is FlagLevel.ERROR for f in flags)
    assert sorted(f.subject for f in flags) == [
        str(COSMIC_AWAKENING),
        str(GOLDFIN_HARPOON),
    ]
    assert flags[0].message.endswith('"You may only have red cards in your deck."')
    assert len({f.fingerprint for f in flags}) == len(flags)


def test_hero_restriction_ignores_other_heroes_and_non_deck_cards(
    card_db: CardDatabase,
) -> None:
    blue = card_db.get(COSMIC_AWAKENING)
    assert HERO_RESTRICTION not in {
        f.code for f in card_pool_flags(blue, card_db.get(DORINTHEA))
    }
    emperor = card_db.get(EMPEROR)
    for key in (ALLUVION, PARRY_BLADE, ARAKNI_REDBACK):
        flags = card_pool_flags(card_db.get(key), emperor)
        assert HERO_RESTRICTION not in {f.code for f in flags}
