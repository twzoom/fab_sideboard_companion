"""Tests for the Loadout model and slot validation."""

from collections import Counter

import pytest

from fab_sideboard_companion.cards.database import CardDatabase, UnknownCardError
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import EquipZone, FlagLevel, Pitch
from fab_sideboard_companion.domain.flags import Flag
from fab_sideboard_companion.domain.loadout import (
    EMPTY_SLOT,
    HANDS_OVERFULL,
    MODULAR_OVERFLOW,
    NOT_LOADOUT_ITEM,
    SPARE_MODULAR,
    TOO_MANY_QUIVERS,
    UNUSED_QUIVER,
    WEAPON_NOT_ALLOWED,
    WRONG_ZONE,
    ZONE_OVERFULL,
    DefaultLoadoutError,
    Loadout,
    ModularAssignment,
    _unused_quiver_flag,
    assign_modular,
    empty_slot_flags,
    hands_after_adding,
    or_list,
    place,
    validate,
)

HEAD = CardKey("Teklo Base Head")
CHEST = CardKey("Alluvion Constellas")
CHEST_2 = CardKey("Aether Ironweave")
ARMS = CardKey("Aether Bindings of the Third Age")
LEGS = CardKey("Achilles Accelerator")
PLATING = CardKey("Adaptive Plating")
ANOTHOS = CardKey("Anothos")  # 2H hammer
BALL_BREAKER = CardKey("Ball Breaker")  # 1H
PARRY_BLADE = CardKey("Parry Blade")  # 1H weapon + equipment
LANTERN = CardKey("Arcane Lantern")  # off-hand
QUIVER = CardKey("Driftwood Quiver")
BOW = CardKey("Dreadbore")  # 2H bow
EVO_RECALL = CardKey("Evo Recall", Pitch.BLUE)  # Instant equipment (deck card)
NITRO = CardKey("Nitro Mechanoid")  # back face
BALL_LIGHTNING = CardKey("Ball Lightning", Pitch.RED)
DORINTHEA = CardKey("Dorinthea Ironsong")  # no slot exceptions
KAYO = CardKey("Kayo, Armed and Dangerous")  # 1 weapon zone
BOLFAR = CardKey("Bolfar, Bear Hands")  # can't equip weapons
GRAVY = CardKey("Gravy Bones, Shipwrecked Looter")
COMPASS = CardKey("Compass of Sunken Depths")  # off-hand
TALISHAR = CardKey("Talishar, the Lost Prince")  # generic 2H
POLLY = CardKey("Polly Cranka")  # Perched companion ally: off-hand


def codes(loadout: Loadout, db: CardDatabase, hero: CardKey = DORINTHEA) -> list[str]:
    """Return the flag codes of a validation, in flag order."""
    flags = validate(loadout, db, hero)
    assert len(flags.errors) == len(flags)  # loadout checks only raise errors
    return [flag.code for flag in flags]


@pytest.mark.parametrize(
    ("loadout", "expected"),
    [
        pytest.param(
            Loadout(HEAD, CHEST, ARMS, LEGS, hands=(BALL_BREAKER, LANTERN)),
            [],
            id="legal-full",
        ),
        pytest.param(Loadout(), [], id="legal-empty"),
        pytest.param(Loadout(hands=(BALL_BREAKER, POLLY)), [], id="legal-perched"),
        pytest.param(
            Loadout(hands=(ANOTHOS, POLLY)), [HANDS_OVERFULL], id="2h-plus-perched"
        ),
        pytest.param(Loadout(head=POLLY), [WRONG_ZONE], id="perched-in-head"),
        pytest.param(Loadout(hands=(ANOTHOS,)), [], id="legal-2h"),
        pytest.param(Loadout(hands=(PARRY_BLADE, BALL_BREAKER)), [], id="legal-two-1h"),
        pytest.param(
            Loadout(hands=(ANOTHOS, BALL_BREAKER)), [HANDS_OVERFULL], id="2h-plus-1h"
        ),
        pytest.param(
            Loadout(hands=(BALL_BREAKER, PARRY_BLADE, LANTERN)),
            [HANDS_OVERFULL],
            id="three-1h",
        ),
        pytest.param(
            Loadout(head=HEAD, chest=HEAD), [ZONE_OVERFULL], id="two-head-items"
        ),
        pytest.param(
            Loadout(chest=CHEST, arms=CHEST_2), [ZONE_OVERFULL], id="two-chest-items"
        ),
        pytest.param(Loadout(arms=HEAD), [WRONG_ZONE], id="head-item-in-arms"),
        pytest.param(Loadout(head=ANOTHOS), [WRONG_ZONE], id="weapon-in-zone"),
        pytest.param(Loadout(hands=(HEAD,)), [WRONG_ZONE], id="head-in-hands"),
        pytest.param(Loadout(hands=(PLATING,)), [WRONG_ZONE], id="modular-in-hands"),
        pytest.param(Loadout(hands=(BOW, QUIVER)), [], id="quiver-beside-bow"),
        pytest.param(Loadout(hands=(QUIVER,)), [], id="quiver-alone"),
        pytest.param(
            Loadout(hands=(QUIVER, BALL_BREAKER)), [], id="quiver-and-1h-share"
        ),
        pytest.param(
            Loadout(hands=(ANOTHOS, QUIVER)),
            [HANDS_OVERFULL],
            id="quiver-needs-a-bow-not-any-2h",
        ),
        pytest.param(
            Loadout(hands=(BOW, QUIVER, BALL_BREAKER)),
            [HANDS_OVERFULL],
            id="bow-quiver-1h",
        ),
        pytest.param(
            Loadout(hands=(BOW, QUIVER, QUIVER)),
            [HANDS_OVERFULL, TOO_MANY_QUIVERS],
            id="two-quivers",
        ),
        pytest.param(
            Loadout(head=HEAD, modular=(PLATING,)), [], id="modular-fills-free-zone"
        ),
        pytest.param(Loadout(legs=PLATING), [], id="modular-placed-explicitly"),
        pytest.param(
            Loadout(HEAD, CHEST, ARMS, LEGS, modular=(PLATING,)),
            [MODULAR_OVERFLOW],
            id="modular-no-free-zone",
        ),
        pytest.param(
            Loadout(HEAD, CHEST, ARMS, modular=(PLATING, PLATING)),
            [MODULAR_OVERFLOW],
            id="too-many-modular",
        ),
        pytest.param(Loadout(modular=(HEAD,)), [WRONG_ZONE], id="zoned-as-modular"),
        pytest.param(Loadout(head=EVO_RECALL), [NOT_LOADOUT_ITEM], id="deck-equipment"),
        pytest.param(Loadout(hands=(NITRO,)), [NOT_LOADOUT_ITEM], id="back-face"),
        pytest.param(
            Loadout(modular=(BALL_LIGHTNING,)), [NOT_LOADOUT_ITEM], id="deck-card"
        ),
    ],
)
def test_loadout_slots(
    card_db: CardDatabase, loadout: Loadout, expected: list[str]
) -> None:
    """Zones hold one item, hands one 2H or two 1H/off-hand (+ a bow's quiver)."""
    assert codes(loadout, card_db) == expected


def test_modular_assignment_is_deterministic() -> None:
    """Modular items take free zones in zone order; leftovers are reported."""
    loadout = Loadout(head=HEAD, arms=ARMS, modular=(PLATING, PLATING))
    assert assign_modular(loadout) == ModularAssignment(
        placed=((PLATING, EquipZone.CHEST), (PLATING, EquipZone.LEGS)), unplaced=()
    )
    full = Loadout(HEAD, CHEST, ARMS, modular=(PLATING, PLATING))
    assert assign_modular(full) == ModularAssignment(
        placed=((PLATING, EquipZone.LEGS),), unplaced=(PLATING,)
    )


def test_fingerprint_follows_condition(card_db: CardDatabase) -> None:
    """Hand order does not matter; different cards give a different flag."""
    a = validate(Loadout(hands=(ANOTHOS, BALL_BREAKER)), card_db, DORINTHEA)
    b = validate(Loadout(hands=(BALL_BREAKER, ANOTHOS)), card_db, DORINTHEA)
    c = validate(Loadout(hands=(ANOTHOS, PARRY_BLADE)), card_db, DORINTHEA)
    assert a == b
    assert a.errors[0].fingerprint != c.errors[0].fingerprint
    assert a.errors[0].subject == "hands"


def test_loadout_views() -> None:
    """Zones, free zones and items reflect the slots; hands are sorted."""
    loadout = Loadout(head=HEAD, legs=LEGS, hands=(LANTERN, BALL_BREAKER))
    assert loadout == Loadout(head=HEAD, legs=LEGS, hands=(BALL_BREAKER, LANTERN))
    assert loadout.zone(EquipZone.HEAD) == HEAD
    assert loadout.zone(EquipZone.CHEST) is None
    assert loadout.zones == {EquipZone.HEAD: HEAD, EquipZone.LEGS: LEGS}
    assert loadout.free_zones == (EquipZone.CHEST, EquipZone.ARMS)
    assert loadout.items == (HEAD, LEGS, LANTERN, BALL_BREAKER)


def test_unknown_card_raises(card_db: CardDatabase) -> None:
    """Cards missing from the database raise, like other lookups."""
    with pytest.raises(UnknownCardError):
        validate(Loadout(head=CardKey("No Such Helm")), card_db, DORINTHEA)


@pytest.mark.parametrize(
    ("hero", "loadout", "expected"),
    [
        pytest.param(KAYO, Loadout(hands=(BALL_BREAKER,)), [], id="kayo-one-1h"),
        pytest.param(KAYO, Loadout(hands=(LANTERN,)), [], id="kayo-off-hand"),
        pytest.param(
            KAYO, Loadout(hands=(ANOTHOS,)), [HANDS_OVERFULL], id="kayo-no-2h"
        ),
        pytest.param(
            KAYO,
            Loadout(hands=(BALL_BREAKER, LANTERN)),
            [HANDS_OVERFULL],
            id="kayo-two-items",
        ),
        pytest.param(BOLFAR, Loadout(hands=(LANTERN,)), [], id="bolfar-off-hand"),
        pytest.param(
            BOLFAR,
            Loadout(hands=(BALL_BREAKER, LANTERN)),
            [WEAPON_NOT_ALLOWED],
            id="bolfar-no-weapon",
        ),
        pytest.param(
            BOLFAR,
            Loadout(hands=(ANOTHOS, PARRY_BLADE)),
            [HANDS_OVERFULL, WEAPON_NOT_ALLOWED, WEAPON_NOT_ALLOWED],
            id="bolfar-one-flag-per-weapon",
        ),
        pytest.param(GRAVY, Loadout(hands=(COMPASS,)), [], id="gravy-compass"),
        pytest.param(
            GRAVY,
            Loadout(hands=(COMPASS, TALISHAR)),
            [HANDS_OVERFULL],
            id="gravy-compass-and-2h",
        ),
        pytest.param(GRAVY, Loadout(hands=(TALISHAR,)), [], id="gravy-2h"),
    ],
)
def test_hero_slot_rules(
    card_db: CardDatabase, hero: CardKey, loadout: Loadout, expected: list[str]
) -> None:
    """Kayo has one weapon zone, Bolfar can't equip weapons, Gravy is ordinary."""
    assert codes(loadout, card_db, hero) == expected


def test_hero_hands_message_and_fingerprint(card_db: CardDatabase) -> None:
    """The overfull message quotes the hero text; the slot count is in the print."""
    kayo = validate(Loadout(hands=(BALL_BREAKER, LANTERN)), card_db, KAYO)
    usual = validate(Loadout(hands=(BALL_BREAKER, LANTERN)), card_db, DORINTHEA)
    assert not usual
    assert "You have 1 weapon zone." in kayo.errors[0].message
    two_h = validate(Loadout(hands=(ANOTHOS, BALL_BREAKER)), card_db, KAYO)
    same = validate(Loadout(hands=(ANOTHOS, BALL_BREAKER)), card_db, DORINTHEA)
    assert two_h.errors[0].fingerprint != same.errors[0].fingerprint


def test_hero_must_be_a_hero(card_db: CardDatabase) -> None:
    """Validation needs a hero card for its slot rules."""
    with pytest.raises(ValueError, match="is not a hero"):
        validate(Loadout(), card_db, ANOTHOS)


def test_with_zone() -> None:
    """``with_zone`` fills or empties one zone slot and keeps the rest."""
    loadout = Loadout(head=HEAD, hands=(LANTERN,), modular=(PLATING,))
    assert loadout.with_zone(EquipZone.LEGS, LEGS) == Loadout(
        head=HEAD, legs=LEGS, hands=(LANTERN,), modular=(PLATING,)
    )
    assert loadout.with_zone(EquipZone.HEAD, None) == Loadout(
        hands=(LANTERN,), modular=(PLATING,)
    )


def empty_slots(
    loadout: Loadout,
    pool: dict[CardKey, int],
    db: CardDatabase,
    hero: CardKey = DORINTHEA,
) -> dict[str, list[CardKey]]:
    """Map each empty-slot warning's subject to the pool keys it names."""
    flags = empty_slot_flags(loadout, pool, db, hero)
    assert all(f.level is FlagLevel.WARNING for f in flags)
    assert all(
        f.code == {"quiver": UNUSED_QUIVER}.get(f.subject, EMPTY_SLOT)
        or f.code == SPARE_MODULAR
        for f in flags
    )
    return {
        flag.subject: [k for k in sorted(pool) if str(k) in flag.message]
        for flag in flags
    }


@pytest.mark.parametrize(
    ("hero", "loadout", "pool", "expected"),
    [
        pytest.param(
            DORINTHEA,
            Loadout(head=HEAD, hands=(ANOTHOS,)),
            {HEAD: 1, ANOTHOS: 1},
            {},
            id="everything-equipped",
        ),
        pytest.param(
            DORINTHEA,
            Loadout(chest=CHEST),
            {CHEST: 1, CHEST_2: 1, LEGS: 1},
            {"legs": [LEGS]},
            id="zone-left-empty",
        ),
        pytest.param(
            DORINTHEA,
            Loadout(hands=(BALL_BREAKER,)),
            {BALL_BREAKER: 2},
            {"hands": [BALL_BREAKER]},
            id="second-copy-fits-free-hand",
        ),
        pytest.param(
            DORINTHEA,
            Loadout(hands=(BALL_BREAKER,)),
            {BALL_BREAKER: 1, POLLY: 1},
            {"hands": [POLLY]},
            id="perched-companion-fits-free-hand",
        ),
        pytest.param(
            DORINTHEA,
            Loadout(hands=(LANTERN,)),
            {LANTERN: 1, ANOTHOS: 1, PARRY_BLADE: 1},
            {"hands": [PARRY_BLADE]},
            id="only-legal-candidates",
        ),
        pytest.param(
            GRAVY,
            Loadout(hands=(COMPASS,)),
            {COMPASS: 1, TALISHAR: 1},
            {},
            id="gravy-compass-no-2h-warning",
        ),
        pytest.param(
            DORINTHEA,
            Loadout(hands=(BOW,)),
            {BOW: 1, QUIVER: 1},
            {"quiver": [BOW, QUIVER]},
            id="unused-quiver-beside-bow",
        ),
        pytest.param(
            DORINTHEA,
            Loadout(hands=(BOW, QUIVER)),
            {BOW: 1, QUIVER: 2},
            {},
            id="quiver-already-equipped",
        ),
        pytest.param(
            DORINTHEA,
            Loadout(hands=(BALL_BREAKER,)),
            {BALL_BREAKER: 1, QUIVER: 1},
            {"hands": [QUIVER]},
            id="quiver-without-bow-is-hand-item",
        ),
        pytest.param(
            DORINTHEA,
            Loadout(),
            {QUIVER: 1},
            {"hands": [QUIVER]},
            id="quiver-alone-is-hand-item",
        ),
        pytest.param(
            KAYO,
            Loadout(hands=(BALL_BREAKER,)),
            {BALL_BREAKER: 2, LANTERN: 1},
            {},
            id="kayo-hand-full",
        ),
        pytest.param(
            BOLFAR,
            Loadout(),
            {BALL_BREAKER: 1, LANTERN: 1},
            {"hands": [LANTERN]},
            id="bolfar-no-weapon-candidates",
        ),
        pytest.param(
            DORINTHEA,
            Loadout(HEAD, CHEST, ARMS, modular=(PLATING,)),
            {HEAD: 1, CHEST: 1, ARMS: 1, PLATING: 1, LEGS: 1},
            {},
            id="modular-fills-last-zone",
        ),
        pytest.param(
            DORINTHEA,
            Loadout(HEAD, CHEST, modular=(PLATING,)),
            {HEAD: 1, CHEST: 1, PLATING: 2, LEGS: 1},
            {"legs": [LEGS], str(PLATING): [PLATING]},
            id="zone-open-after-modular",
        ),
        pytest.param(
            DORINTHEA,
            Loadout(chest=CHEST, modular=(PLATING,)),
            {CHEST: 1, PLATING: 1, HEAD: 1, ARMS: 1},
            # Plating is named as the modular item that would move to arms.
            {"arms": [PLATING, ARMS, HEAD]},
            id="zone-item-can-displace-modular",
        ),
        pytest.param(
            DORINTHEA,
            Loadout(chest=CHEST, arms=ARMS, modular=(PLATING,)),
            {CHEST: 1, ARMS: 1, PLATING: 1, HEAD: 1, LEGS: 1},
            {"legs": [LEGS, PLATING, HEAD]},
            id="modular-zone-is-not-empty",
        ),
        pytest.param(
            DORINTHEA,
            Loadout(HEAD, CHEST, ARMS, LEGS),
            {HEAD: 1, CHEST: 1, ARMS: 1, LEGS: 1, PLATING: 1},
            {},
            id="no-free-zone-for-modular",
        ),
        pytest.param(
            DORINTHEA,
            Loadout(),
            {BALL_LIGHTNING: 1, EVO_RECALL: 1},
            {},
            id="non-loadout-pool-ignored",
        ),
        pytest.param(
            DORINTHEA,
            Loadout(hands=(ANOTHOS, BALL_BREAKER)),
            {ANOTHOS: 1, BALL_BREAKER: 1, HEAD: 1},
            {},
            id="illegal-loadout-gets-no-warning",
        ),
    ],
)
def test_empty_slot_flags(
    card_db: CardDatabase,
    hero: CardKey,
    loadout: Loadout,
    pool: dict[CardKey, int],
    expected: dict[str, list[CardKey]],
) -> None:
    """An empty slot warns when an available card could legally fill it."""
    assert empty_slots(loadout, pool, card_db, hero) == expected


def test_empty_slot_fingerprint_follows_candidates(card_db: CardDatabase) -> None:
    """The ack holds while slot and candidates stay; it lapses when they change."""
    loadout = Loadout()
    one = empty_slot_flags(loadout, {BALL_BREAKER: 1, LANTERN: 1}, card_db, DORINTHEA)
    again = empty_slot_flags(
        loadout, Counter({LANTERN: 1, BALL_BREAKER: 1, ANOTHOS: 0}), card_db, DORINTHEA
    )
    more = empty_slot_flags(
        loadout, {BALL_BREAKER: 1, LANTERN: 1, PARRY_BLADE: 1}, card_db, DORINTHEA
    )
    assert one == again
    (flag,) = one
    assert flag.subject == "hands"
    assert flag.fingerprint not in {f.fingerprint for f in more}


def test_unused_quiver_condition(card_db: CardDatabase) -> None:
    """The quiver warning's condition is the bow plus the sorted quivers."""
    loadout = Loadout(hands=(BOW,))
    (flag,) = empty_slot_flags(loadout, {BOW: 1, QUIVER: 1}, card_db, DORINTHEA)
    assert flag.code == UNUSED_QUIVER
    assert flag.subject == "quiver"
    assert flag.level is FlagLevel.WARNING
    expected = Flag.create(
        FlagLevel.WARNING,
        UNUSED_QUIVER,
        "",
        "quiver",
        condition={"bow": BOW, "candidates": [QUIVER]},
    )
    assert flag.fingerprint == expected.fingerprint


def test_unused_quiver_not_for_hero_without_weapons(card_db: CardDatabase) -> None:
    """No bow can be equipped by Bolfar, so no quiver warning (hands warning only)."""
    flags = empty_slot_flags(Loadout(), {BOW: 1, QUIVER: 1}, card_db, BOLFAR)
    assert {f.code for f in flags} == {EMPTY_SLOT}


def test_spare_modular_is_one_flag_for_all_zones(card_db: CardDatabase) -> None:
    """One warning per spare modular key names every open zone; ack follows zones."""
    pool = {PLATING: 1}
    (flag,) = empty_slot_flags(
        Loadout(chest=CHEST), pool | {CHEST: 1}, card_db, DORINTHEA
    )
    assert flag.code == SPARE_MODULAR
    assert flag.subject == str(PLATING)
    assert flag.level is FlagLevel.WARNING
    for zone in ("head", "arms", "legs"):
        assert zone in flag.message
    expected = Flag.create(
        FlagLevel.WARNING,
        SPARE_MODULAR,
        "",
        str(PLATING),
        condition={"card": PLATING, "zones": ["head", "arms", "legs"]},
    )
    assert flag.fingerprint == expected.fingerprint
    (fewer,) = empty_slot_flags(
        Loadout(chest=CHEST, head=HEAD), pool | {CHEST: 1, HEAD: 1}, card_db, DORINTHEA
    )
    assert fewer.fingerprint != flag.fingerprint


def test_each_spare_modular_item_gets_its_own_flag(card_db: CardDatabase) -> None:
    """Zoned items keep per-zone warnings; modular items one flag each."""
    flags = empty_slot_flags(
        Loadout(head=HEAD, chest=CHEST, arms=ARMS),
        {HEAD: 1, CHEST: 1, ARMS: 1, LEGS: 1, PLATING: 1},
        card_db,
        DORINTHEA,
    )
    assert {(f.code, f.subject) for f in flags} == {
        (EMPTY_SLOT, "legs"),
        (SPARE_MODULAR, str(PLATING)),
    }


def test_displacing_spare_names_the_move(card_db: CardDatabase) -> None:
    """A zone shown holding a modular item is never called empty.

    The spare head item goes on the open legs warning, saying the modular item
    would move there; the condition lists it apart from direct candidates.
    """
    loadout = Loadout(chest=CHEST, arms=ARMS, modular=(PLATING,))
    assert assign_modular(loadout).placed == ((PLATING, EquipZone.HEAD),)
    (flag,) = empty_slot_flags(
        loadout, {CHEST: 1, ARMS: 1, PLATING: 1, HEAD: 1, LEGS: 1}, card_db, DORINTHEA
    )
    assert (flag.code, flag.subject) == (EMPTY_SLOT, "legs")
    assert flag.message == (
        f"legs slot is left empty, but {LEGS} could fill it; "
        f"{HEAD} could fill head, moving {PLATING} to legs"
    )
    expected = Flag.create(
        FlagLevel.WARNING,
        EMPTY_SLOT,
        "",
        "legs",
        condition={"slot": "legs", "candidates": [LEGS], "displacing": [HEAD]},
    )
    assert flag.fingerprint == expected.fingerprint
    (only_move,) = empty_slot_flags(
        loadout, {CHEST: 1, ARMS: 1, PLATING: 1, HEAD: 1}, card_db, DORINTHEA
    )
    assert only_move.message == (
        f"legs slot is left empty, but {HEAD} could fill head, moving {PLATING} to legs"
    )


def test_displacing_names_the_modular_item_that_lands(card_db: CardDatabase) -> None:
    """With two modular items they shift; the message names the one that lands.

    Regression (review A4-5): Dissolver sits in head and Plating in chest; a
    head item pushes Dissolver to chest and Plating to legs, not Dissolver.
    """
    dissolver = CardKey("Adaptive Dissolver")
    loadout = Loadout(arms=ARMS, modular=(dissolver, PLATING))
    assert assign_modular(loadout).placed == (
        (dissolver, EquipZone.HEAD),
        (PLATING, EquipZone.CHEST),
    )
    pool = {ARMS: 1, dissolver: 1, PLATING: 1, HEAD: 1}
    (flag,) = empty_slot_flags(loadout, pool, card_db, DORINTHEA)
    assert (flag.code, flag.subject) == (EMPTY_SLOT, "legs")
    after = assign_modular(loadout.with_zone(EquipZone.HEAD, HEAD)).placed
    assert (PLATING, EquipZone.LEGS) in after
    assert flag.message == (
        f"legs slot is left empty, but {HEAD} could fill head, "
        f"shifting modular items so {PLATING} moves to legs"
    )


@pytest.mark.parametrize(
    ("items", "expected"),
    [
        ([], ""),
        (["A"], "A"),
        (["A", "B"], "A or B"),
        (["A", "B", "C"], "A, B or C"),
        (["A", "B", "C", "D"], "A, B, C or D"),
    ],
)
def test_or_list(items: list[str], expected: str) -> None:
    """The list reads "A, B or C": no Oxford comma, one or two items stay short."""
    assert or_list(items) == expected


def test_empty_slot_message_uses_or_list(card_db: CardDatabase) -> None:
    """Candidates of the left-empty warning read "X, Y or Z" ("X or Y" for two)."""
    two = {BALL_BREAKER: 1, LANTERN: 1}
    (flag,) = empty_slot_flags(Loadout(), two, card_db, DORINTHEA)
    assert flag.message == (
        f"hands slot is left empty, but {LANTERN} or {BALL_BREAKER} could fill it"
    )
    three = {**two, PARRY_BLADE: 1}
    (flag,) = empty_slot_flags(Loadout(), three, card_db, DORINTHEA)
    assert flag.message == (
        f"hands slot is left empty, but {LANTERN}, {BALL_BREAKER} or {PARRY_BLADE} "
        "could fill it"
    )


def test_unused_quiver_message_uses_or_list() -> None:
    """The unused-quiver warning lists its quivers with "or"."""
    flag = _unused_quiver_flag(BOW, {QUIVER, CardKey("Other Quiver")})
    assert flag.message == (
        f"{BOW} is equipped without a quiver, but {QUIVER} or Other Quiver "
        "could sit beside it"
    )


def test_place_zone_hands_and_modular(card_db: CardDatabase) -> None:
    """Each card goes where its data says; a 2H weapon and a quiver go to hands."""
    loadout = Loadout()
    for key in (HEAD, ANOTHOS, QUIVER, PLATING):
        loadout = place(loadout, key, card_db)
    assert loadout == Loadout(HEAD, hands=(ANOTHOS, QUIVER), modular=(PLATING,))
    assert place(Loadout(), BALL_BREAKER, card_db).hands == (BALL_BREAKER,)


def test_place_rejects_non_loadout_card(card_db: CardDatabase) -> None:
    """A deck card is no loadout item."""
    with pytest.raises(DefaultLoadoutError, match="not loadout equipment"):
        place(Loadout(), BALL_LIGHTNING, card_db)


def test_place_rejects_a_filled_zone(card_db: CardDatabase) -> None:
    """A zone slot holds one item; ``place`` never replaces silently."""
    with pytest.raises(DefaultLoadoutError, match="chest slot already holds"):
        place(Loadout(chest=CHEST), CardKey("Aether Ironweave"), card_db)


DISSOLVER = CardKey("Adaptive Dissolver")  # modular, sorts before Plating


def test_assign_modular_honors_preferred_zones() -> None:
    """A preferred free zone is taken; the other items fill the rest in order."""
    loadout = Loadout(
        chest=CHEST,
        modular=(PLATING, DISSOLVER),
        preferred=((EquipZone.LEGS, DISSOLVER),),
    )
    assert assign_modular(loadout).placed == (
        (PLATING, EquipZone.HEAD),
        (DISSOLVER, EquipZone.LEGS),
    )
    filled = loadout.with_zone(EquipZone.LEGS, LEGS)
    assert filled.preferred == loadout.preferred
    assert assign_modular(filled).placed == (
        (DISSOLVER, EquipZone.HEAD),
        (PLATING, EquipZone.ARMS),
    )


def test_preference_never_decides_what_is_unplaced() -> None:
    """With too few zones the last in sorted order drops, preferred or not."""
    loadout = Loadout(
        head=HEAD,
        chest=CHEST,
        arms=ARMS,
        modular=(PLATING, DISSOLVER),
        preferred=((EquipZone.LEGS, PLATING),),
    )
    assignment = assign_modular(loadout)
    assert assignment.placed == ((DISSOLVER, EquipZone.LEGS),)
    assert assignment.unplaced == (PLATING,)


def test_preference_not_in_equality() -> None:
    """Moving a modular item is no loadout change."""
    plain = Loadout(modular=(PLATING,))
    moved = Loadout(modular=(PLATING,), preferred=((EquipZone.LEGS, PLATING),))
    assert plain == moved
    assert hash(plain) == hash(moved)


def test_empty_slot_flags_with_preferred_modular(card_db: CardDatabase) -> None:
    """The open zones are those no modular item sits in."""
    loadout = Loadout(
        chest=CHEST,
        arms=ARMS,
        modular=(PLATING,),
        preferred=((EquipZone.LEGS, PLATING),),
    )
    pool = {CHEST: 1, ARMS: 1, PLATING: 1, HEAD: 1, LEGS: 1}
    (flag,) = empty_slot_flags(loadout, pool, card_db, DORINTHEA)
    assert flag.subject == "head"
    assert flag.message == (
        f"head slot is left empty, but {HEAD} could fill it; "
        f"{LEGS} could fill legs, moving {PLATING} to head"
    )


@pytest.mark.parametrize(
    ("hero", "held", "new", "expected"),
    [
        (DORINTHEA, [LANTERN, BALL_BREAKER], PARRY_BLADE, [LANTERN, PARRY_BLADE]),
        (DORINTHEA, [LANTERN, BALL_BREAKER], ANOTHOS, [ANOTHOS]),
        (DORINTHEA, [ANOTHOS], BALL_BREAKER, [BALL_BREAKER]),
        (DORINTHEA, [BOW], QUIVER, [BOW, QUIVER]),
        (DORINTHEA, [BOW, QUIVER], BALL_BREAKER, [BALL_BREAKER, QUIVER]),
        (DORINTHEA, [BOW, QUIVER], ANOTHOS, [ANOTHOS]),
        (DORINTHEA, [QUIVER, BALL_BREAKER], BOW, [BOW, QUIVER]),
        (DORINTHEA, [], BALL_BREAKER, [BALL_BREAKER]),
        (KAYO, [BALL_BREAKER], LANTERN, [LANTERN]),
    ],
)
def test_hands_after_adding(
    card_db: CardDatabase,
    hero: CardKey,
    held: list[CardKey],
    new: CardKey,
    expected: list[CardKey],
) -> None:
    """As little as needed gives way, the rightmost first."""
    hands = hands_after_adding(held, new, card_db, hero)
    assert hands == tuple(sorted(expected))


def test_hands_after_adding_refuses_unusable(card_db: CardDatabase) -> None:
    """A hero that can't hold the item at all gets an error."""
    for hero, key in ((BOLFAR, BALL_BREAKER), (KAYO, ANOTHOS)):
        with pytest.raises(ValueError, match="can't be equipped"):
            hands_after_adding([], key, card_db, hero)
