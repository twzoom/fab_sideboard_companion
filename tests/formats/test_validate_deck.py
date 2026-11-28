"""Tests for deck-level validation."""

import datetime as dt
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import FlagLevel, Format, Pitch
from fab_sideboard_companion.formats.rules import CC_RULES, rules_for
from fab_sideboard_companion.formats.validate import (
    CARD_BANNED,
    CARD_NOT_LEGAL,
    CARDS_UNRELEASED,
    DECKLIST_TOO_LARGE,
    DECKLIST_UNDER_MAX,
    HERO_BANNED,
    HERO_NOT_LEGAL,
    HERO_RESTRICTION,
    MENTOR_NEEDS_YOUNG_HERO,
    NAMED_HERO_MISMATCH,
    NOT_IN_CARD_POOL,
    SPECIALIZATION_MISMATCH,
    SUPERTYPE_MISMATCH,
    TOO_MANY_COPIES,
    TOO_MANY_RESTRICTED,
    card_pool_flags,
    copy_limit,
    copy_limit_flag,
    display_name,
    has_moniker,
    legality_flags,
    restricted_flags,
    specializations,
    unreleased_flag,
    validate_deck,
)
from tests.factories import (
    SAGE_HERO,
    SAMPLE_HERO,
    make_card,
    sage_card_db,
    sage_decklist,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.domain.cards import Card
    from fab_sideboard_companion.domain.decklist import ZoneCounts
    from fab_sideboard_companion.domain.flags import Flag

TODAY = dt.date(2026, 11, 15)
"""The validation date of the tests: every sample card is released by then."""

DORINTHEA = CardKey("Dorinthea Ironsong")  # Warrior, CC legal
AURORA = CardKey("Aurora, Shooting Star")  # Elemental Runeblade, Living Legend
KANO = CardKey("Kano")  # young Wizard
EMPEROR = CardKey("Emperor, Dracai of Aesir")  # only red cards; not CC legal
SCURV = CardKey("Scurv, Stowaway")  # young Pirate Thief; not CC legal
PUFFIN = CardKey("Puffin")  # young Pirate Mechanologist; not CC legal

SINK_BELOW = CardKey("Sink Below", Pitch.RED)  # Generic
STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)  # Dorinthea Spec.
BIT_OFF = CardKey("A Bit off the Side", Pitch.RED)  # Guardian / Warrior hybrid
BLOOD_ON_HANDS = CardKey("Blood on Her Hands", Pitch.YELLOW)  # Kassai Spec.
PARRY_BLADE = CardKey("Parry Blade")  # Warrior weapon
ARCANE_LANTERN = CardKey("Arcane Lantern")  # Generic off-hand
COPPER_COG = CardKey("Copper Cog", Pitch.BLUE)  # Mechanologist, Unlimited
DROP_IN_OCEAN = CardKey("A Drop in the Ocean", Pitch.BLUE)  # Mystic, Legendary
BALL_LIGHTNING = CardKey("Ball Lightning", Pitch.RED)  # Lightning, CC banned
HALA = CardKey("Hala Goldenhelm")  # Warrior Mentor, CC legal
NEBULA_BLADE = CardKey("Nebula Blade")  # Runeblade 2H weapon, Living Legend
AETHER_FLARE = CardKey("Aether Flare", Pitch.RED)  # Wizard
COSMIC_AWAKENING = CardKey("Cosmic Awakening", Pitch.BLUE)  # Mystic
COMET_STORM = CardKey("Comet Storm // Shock", Pitch.RED)  # Wizard // Lightning
CROUCHING_TIGER = CardKey("Crouching Tiger")  # Ninja, Ephemeral
ARAKNI_REDBACK = CardKey("Arakni, Redback")  # Chaos Assassin Demi-Hero
ALLUVION = CardKey("Alluvion Constellas")  # Wizard chest
GOLDFIN_HARPOON = CardKey("Goldfin Harpoon")  # pitchless Pirate Ranger deck card
EVO_BATTERY = CardKey("Evo Battery Pack", Pitch.YELLOW)  # Evo deck equipment
SINGULARITY = CardKey("Singularity", Pitch.RED)  # flips into a Demi-Hero
STICKY_FINGERS = CardKey("Sticky Fingers")  # "Scurv Companion", off-hand loadout
POLLY = CardKey("Polly Cranka")  # "Puffin Companion", off-hand loadout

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
        "equipment copies summed across loadout and side equipment",
        frozenset({UNDER, TOO_MANY_COPIES}),
        zones={"default_loadout": {PARRY_BLADE: 2}, "side_equipment": {PARRY_BLADE: 2}},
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
        "hero-named card (Scurv Companion) in the loadout of another hero",
        frozenset({UNDER, NAMED_HERO_MISMATCH}),
        zones={"default_loadout": {STICKY_FINGERS: 1}},
    ),
    Case(
        "hero-named card in the sideboard equipment of another hero",
        frozenset({UNDER, NAMED_HERO_MISMATCH}),
        zones={"side_equipment": {STICKY_FINGERS: 1}},
    ),
    Case(
        "hero-named card with the named hero",
        frozenset({UNDER, HERO_NOT_LEGAL}),
        zones={"default_loadout": {STICKY_FINGERS: 1}},
        hero=SCURV,
    ),
    Case(
        "Emperor: non-red Evo deck equipment is restricted, red flip card is not",
        frozenset(
            {
                UNDER,
                HERO_NOT_LEGAL,
                HERO_RESTRICTION,
                SUPERTYPE_MISMATCH,
                SPECIALIZATION_MISMATCH,  # Singularity: Teklovossen Specialization
            }
        ),
        zones={"main": {EVO_BATTERY: 1, SINGULARITY: 1}},
        hero=EMPEROR,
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
    flags = validate_deck(deck, card_db, Format.CC, today=TODAY)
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
    flags = validate_deck(deck, card_db, Format.CC, today=TODAY)
    mismatches = {f.subject: f.message for f in flags if f.code == SUPERTYPE_MISMATCH}
    assert mismatches == {
        str(AETHER_FLARE): (
            "Aether Flare (red) needs class/talent Wizard, "
            "which Dorinthea Ironsong lacks"
        ),
        str(ARAKNI_REDBACK): (
            "Arakni, Redback needs class/talent Assassin/Chaos, "
            "which Dorinthea Ironsong lacks"
        ),
    }
    (under,) = flags.warnings
    assert under.subject == "decklist"
    assert under.message == "Decklist has 2 cards, under the maximum of 80"


def test_specialization_and_named_hero_messages(card_db: CardDatabase) -> None:
    dorinthea = card_db.get(DORINTHEA)
    (spec,) = card_pool_flags(card_db.get(BLOOD_ON_HANDS), dorinthea)
    assert spec.message == (
        "Blood on Her Hands (yellow) is a Kassai Specialization, "
        "not for Dorinthea Ironsong"
    )
    (named,) = card_pool_flags(card_db.get(STICKY_FINGERS), dorinthea)
    assert (named.code, named.level, named.subject) == (
        NAMED_HERO_MISMATCH,
        FlagLevel.ERROR,
        str(STICKY_FINGERS),
    )
    assert named.message == (
        "Sticky Fingers is a Scurv card (its type line names the hero), "
        "not for Dorinthea Ironsong"
    )


def test_polly_cranka_is_for_puffin(card_db: CardDatabase) -> None:
    polly = card_db.get(POLLY)
    assert card_pool_flags(polly, card_db.get(PUFFIN)) == []
    flags = card_pool_flags(polly, card_db.get(SCURV))
    assert [f.code for f in flags] == [NAMED_HERO_MISMATCH]
    assert "is a Puffin card" in flags[0].message


def test_named_hero_and_class_checks_are_independent(card_db: CardDatabase) -> None:
    sticky = card_db.get(STICKY_FINGERS)
    scurv = card_db.get(SCURV)
    assert card_pool_flags(sticky, scurv) == []
    wizard = sticky.model_copy(update={"classes": frozenset({"wizard"})})
    assert [f.code for f in card_pool_flags(wizard, scurv)] == [SUPERTYPE_MISMATCH]
    kano = card_db.get(KANO)
    assert [f.code for f in card_pool_flags(wizard, kano)] == [NAMED_HERO_MISMATCH]


@pytest.mark.parametrize(
    ("slug", "expected"),
    [("assassin", "Assassin"), ("data-doll", "Data Doll"), ("ruu'di", "Ruu'di")],
)
def test_display_name(slug: str, expected: str) -> None:
    assert display_name(slug) == expected


def test_hybrid_card_needs_one_side(card_db: CardDatabase) -> None:
    hybrid = card_db.get(BIT_OFF)
    (flag,) = card_pool_flags(hybrid, card_db.get(KANO))
    assert flag.code == SUPERTYPE_MISMATCH
    assert "needs class/talent Guardian or Warrior" in flag.message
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


@pytest.mark.parametrize(
    ("fmt", "hero"),
    [(Format.CC, SAMPLE_HERO), (Format.SAGE, SAGE_HERO)],
    ids=["CC", "SAGE"],
)
def test_size_and_copy_limits(
    card_db: CardDatabase, fmt: Format, hero: CardKey
) -> None:
    rules = rules_for(fmt)
    legality = {Format.CC: True, Format.SAGE: True}
    action = frozenset({"action"})
    # One more distinct card than the maximum, so sizes need no second copy.
    singles = [
        make_card(f"Single {n:02d}", types=action, legality=legality)
        for n in range(rules.max_decklist + 1)
    ]
    legend = make_card("Legend", types=action, legality=legality, legendary=True)
    base = sage_card_db(card_db)
    db = CardDatabase({card.key: card for card in (*base, *singles, legend)})

    def check(main: dict[CardKey, int]) -> list[tuple[str, FlagLevel]]:
        deck = DeckList(hero, db, main=main)
        return [(f.code, f.level) for f in validate_deck(deck, db, fmt, today=TODAY)]

    def of_size(total: int) -> list[tuple[str, FlagLevel]]:
        return check({card.key: 1 for card in singles[:total]})

    under = (DECKLIST_UNDER_MAX, FlagLevel.WARNING)
    too_many = (TOO_MANY_COPIES, FlagLevel.ERROR)
    assert of_size(rules.max_decklist) == []
    assert of_size(rules.max_decklist - 1) == [under]
    assert of_size(rules.max_decklist + 1) == [(DECKLIST_TOO_LARGE, FlagLevel.ERROR)]
    card = singles[0].key
    assert check({card: rules.max_copies}) == [under]
    assert sorted(check({card: rules.max_copies + 1})) == sorted([under, too_many])
    assert sorted(check({legend.key: 2})) == sorted([under, too_many])


def test_sage_sample_deck_only_warns_under_max(card_db: CardDatabase) -> None:
    db = sage_card_db(card_db)
    (flag,) = validate_deck(sage_decklist(db), db, Format.SAGE, today=TODAY)
    assert flag.code == DECKLIST_UNDER_MAX
    assert "55" in flag.message


def test_adult_hero_not_legal_in_sage(card_db: CardDatabase) -> None:
    deck = DeckList(DORINTHEA, card_db, main=LEGAL_MAIN)
    flags = validate_deck(deck, card_db, Format.SAGE, today=TODAY)
    assert HERO_NOT_LEGAL in {f.code for f in flags}


def test_hero_restriction_flag(card_db: CardDatabase) -> None:
    deck = DeckList(
        EMPEROR,
        card_db,
        main={AETHER_FLARE: 1, COSMIC_AWAKENING: 1, EVO_BATTERY: 1, SINGULARITY: 1},
        side_cards={GOLDFIN_HARPOON: 1},
        default_loadout={ALLUVION: 1},
    )
    flags = [
        f
        for f in validate_deck(deck, card_db, Format.CC, today=TODAY)
        if f.code == HERO_RESTRICTION
    ]
    assert all(f.level is FlagLevel.ERROR for f in flags)
    assert sorted(f.subject for f in flags) == sorted(
        [str(COSMIC_AWAKENING), str(EVO_BATTERY), str(GOLDFIN_HARPOON)]
    )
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


def test_unreleased_warning_until_release_date(card_db: CardDatabase) -> None:
    """Unreleased cards are legal; a warning names them until their release."""
    cards = {card.key: card for card in card_db}
    hero_day, card_day = dt.date(2027, 2, 5), dt.date(2027, 2, 12)
    cards[DORINTHEA] = cards[DORINTHEA].model_copy(update={"release_date": hero_day})
    cards[SINK_BELOW] = cards[SINK_BELOW].model_copy(update={"release_date": card_day})
    db = CardDatabase(cards)
    deck = DeckList(DORINTHEA, db, main=LEGAL_MAIN)
    assert SINK_BELOW in deck.main

    def unreleased(today: dt.date) -> list[Flag]:
        flags = validate_deck(deck, db, Format.CC, today=today)
        assert {flag.code for flag in flags} <= {UNDER, CARDS_UNRELEASED}
        return [flag for flag in flags if flag.code == CARDS_UNRELEASED]

    (before,) = unreleased(dt.date(2027, 2, 4))
    assert before.level is FlagLevel.WARNING
    assert before.subject == "decklist"
    assert before.message == (
        "Not released yet: Dorinthea Ironsong on 2027-02-05, "
        "Sink Below (red) on 2027-02-12"
    )
    (between,) = unreleased(hero_day)  # the hero is out on its release day
    assert between.message == "Not released yet: Sink Below (red) on 2027-02-12"
    assert between.fingerprint != before.fingerprint  # a new ack is needed
    assert unreleased(card_day) == []


def test_unreleased_flag_names_unknown_dates() -> None:
    """Owner 2026-11-17: no known release date = unreleased, date unknown."""
    released = make_card("Released")
    undated = make_card("Undated", release_date=None)
    later = make_card("Later", release_date=dt.date(2027, 1, 1))
    assert unreleased_flag([released], TODAY) is None
    flag = unreleased_flag([undated, released, later], TODAY, subject="matchup")
    assert flag is not None
    assert flag.level is FlagLevel.WARNING
    assert flag.subject == "matchup"
    assert flag.message == (
        "Not released yet: Later (red) on 2027-01-01, "
        "Undated (red) (release date unknown)"
    )
    only_undated = unreleased_flag([undated, later], dt.date(2027, 1, 1))
    assert only_undated is not None
    assert (
        only_undated.message == "Not released yet: Undated (red) (release date unknown)"
    )
    assert only_undated.fingerprint != flag.fingerprint
    assert unreleased_flag([later, released], dt.date(2027, 1, 1)) is None


CRUSH_RED = CardKey("Crippling Crush", Pitch.RED)
CRUSH_BLUE = CardKey("Crippling Crush", Pitch.BLUE)


def crush_cards(*restricted: CardKey) -> dict[CardKey, Card]:
    """Two colors of one name, restricted in LL for the keys in ``restricted``."""
    return {
        key: make_card(
            key.name,
            key.pitch,
            restricted={Format.LL: True} if key in restricted else {},
        )
        for key in (CRUSH_RED, CRUSH_BLUE)
    }


def test_restricted_one_copy_is_fine() -> None:
    cards = crush_cards(CRUSH_RED, CRUSH_BLUE)
    assert restricted_flags({CRUSH_RED: 1}, cards, Format.LL) == []


def test_restricted_two_copies_error() -> None:
    cards = crush_cards(CRUSH_RED, CRUSH_BLUE)
    (flag,) = restricted_flags({CRUSH_RED: 2}, cards, Format.LL)
    assert (flag.code, flag.level, flag.subject) == (
        TOO_MANY_RESTRICTED,
        FlagLevel.ERROR,
        "Crippling Crush",
    )
    assert flag.message == (
        "2 copies of Crippling Crush, at most 1 allowed: restricted in LL"
    )


def test_restricted_counts_all_colors() -> None:
    cards = crush_cards(CRUSH_RED, CRUSH_BLUE)
    (flag,) = restricted_flags({CRUSH_RED: 1, CRUSH_BLUE: 1}, cards, Format.LL)
    assert flag.message == (
        "2 copies of Crippling Crush (all colors together), at most 1 allowed: "
        "restricted in LL"
    )
    (one_color,) = restricted_flags({CRUSH_RED: 2}, cards, Format.LL)
    assert flag.fingerprint != one_color.fingerprint


def test_restricted_only_in_living_legend() -> None:
    cards = crush_cards(CRUSH_RED, CRUSH_BLUE)
    counts = {CRUSH_RED: 2, CRUSH_BLUE: 1}
    assert restricted_flags(counts, cards, Format.CC) == []


def test_restricted_color_entry_counts_its_pitch() -> None:
    cards = crush_cards(CRUSH_RED)
    assert restricted_flags({CRUSH_RED: 1, CRUSH_BLUE: 2}, cards, Format.LL) == []
    (flag,) = restricted_flags({CRUSH_RED: 2, CRUSH_BLUE: 2}, cards, Format.LL)
    assert flag.message.startswith("2 copies of Crippling Crush, at most 1")


def test_validate_deck_restricted(card_db: CardDatabase) -> None:
    sink = card_db.get(SINK_BELOW).model_copy(
        update={"legality": {Format.LL: True}, "restricted": {Format.LL: True}}
    )
    db = CardDatabase({card.key: card for card in card_db} | {SINK_BELOW: sink})
    deck = DeckList(DORINTHEA, db, main={SINK_BELOW: 1}, side_cards={SINK_BELOW: 1})
    flags = validate_deck(deck, db, Format.LL, today=TODAY)
    (flag,) = [f for f in flags if f.code == TOO_MANY_RESTRICTED]
    assert flag.subject == SINK_BELOW.name
    assert flag.message.startswith("2 copies of Sink Below, at most 1")


def test_living_legend_banned_card(card_db: CardDatabase) -> None:
    banned = card_db.get(SINK_BELOW).model_copy(
        update={"legality": {Format.LL: True}, "banned": {Format.LL: True}}
    )
    db = CardDatabase({card.key: card for card in card_db} | {SINK_BELOW: banned})
    deck = DeckList(DORINTHEA, db, main={SINK_BELOW: 1})
    flags = validate_deck(deck, db, Format.LL, today=TODAY)
    (flag,) = [f for f in flags if f.code == CARD_BANNED]
    assert flag.message == "Card Sink Below (red) is banned in LL"
