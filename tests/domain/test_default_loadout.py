"""Tests for deriving the default loadout from the main deck's equipment."""

import time
from collections import Counter

import pytest

from fab_sideboard_companion.cards.database import CardDatabase, UnknownCardError
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import FlagLevel, Pitch
from fab_sideboard_companion.domain.flags import FlagSet
from fab_sideboard_companion.domain.loadout import (
    CHOICE_DROPPED,
    EMPTY_SLOT,
    HANDS_OVERFULL,
    MODULAR_OVERFLOW,
    SPARE_MODULAR,
    UNUSED_QUIVER,
    ZONE_OVERFULL,
    DefaultLoadoutError,
    DerivedLoadout,
    Loadout,
    LoadoutConflict,
    NeedsChoice,
    choice_conflicts,
    derive_default,
    maximal_selections,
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
EVO_RECALL = CardKey("Evo Recall", Pitch.BLUE)  # deck equipment
HERO = CardKey("Dorinthea Ironsong")  # no slot exceptions
KAYO = CardKey("Kayo, Armed and Dangerous")  # 1 weapon zone
BOLFAR = CardKey("Bolfar, Bear Hands")  # can't equip weapons
GRAVY = CardKey("Gravy Bones, Shipwrecked Looter")
COMPASS = CardKey("Compass of Sunken Depths")  # off-hand
TALISHAR = CardKey("Talishar, the Lost Prince")  # generic 2H
POLLY = CardKey("Polly Cranka")  # Perched companion ally: off-hand


def conflict_codes(result: NeedsChoice) -> dict[str, list[str]]:
    """Map each conflict's subject to its flag codes."""
    return {c.subject: [f.code for f in c.flags] for c in result.options}


def derived(result: DerivedLoadout | NeedsChoice) -> DerivedLoadout:
    """Narrow a derivation result to ``DerivedLoadout``."""
    assert isinstance(result, DerivedLoadout), result
    return result


def test_fits_without_choice(card_db: CardDatabase) -> None:
    """Equipment that fits becomes the loadout, quiver beside the bow included."""
    main = Counter({HEAD: 1, CHEST: 1, ARMS: 1, BOW: 1, QUIVER: 1, PLATING: 1})
    result = derived(derive_default(main, card_db, HERO))
    assert result == DerivedLoadout(
        Loadout(
            head=HEAD, chest=CHEST, arms=ARMS, hands=(BOW, QUIVER), modular=(PLATING,)
        )
    )
    assert not validate(result.loadout, card_db, HERO)
    assert derive_default(Counter(), card_db, HERO) == DerivedLoadout(Loadout())


def test_two_one_handers_fit(card_db: CardDatabase) -> None:
    """Two copies of a 1H weapon fill both hands."""
    result = derived(derive_default({BALL_BREAKER: 2, LEGS: 1}, card_db, HERO))
    assert result.loadout == Loadout(legs=LEGS, hands=(BALL_BREAKER, BALL_BREAKER))


def test_perched_companion_takes_a_hand(card_db: CardDatabase) -> None:
    """A Perched companion in the main equipment goes beside a 1H weapon."""
    result = derived(derive_default({BALL_BREAKER: 1, POLLY: 1}, card_db, HERO))
    assert result.loadout == Loadout(hands=(BALL_BREAKER, POLLY))


def test_overflow_requires_choice(card_db: CardDatabase) -> None:
    """Overflowing zones and hands are reported with their candidates."""
    main = Counter(
        {HEAD: 1, CHEST: 1, CHEST_2: 1, ANOTHOS: 1, BALL_BREAKER: 1, LANTERN: 1}
    )
    result = derive_default(main, card_db, HERO)
    assert isinstance(result, NeedsChoice)
    assert [c.subject for c in result.options] == ["chest", "hands"]
    chest, hands = result.options
    assert chest.candidates == (CHEST_2, CHEST)
    assert [f.code for f in chest.flags] == [ZONE_OVERFULL]
    assert hands.candidates == (ANOTHOS, LANTERN, BALL_BREAKER)
    assert [f.code for f in hands.flags] == [HANDS_OVERFULL]
    assert result.fixed == (HEAD,)
    assert result.dropped == ()
    assert not result.flags
    # Deterministic: insertion order of the input does not matter.
    assert derive_default(dict(reversed(main.items())), card_db, HERO) == result


def test_bow_with_two_quivers_is_forced(card_db: CardDatabase) -> None:
    """A bow takes one quiver; the second copy is a spare, not a choice."""
    result = derived(derive_default({BOW: 1, QUIVER: 2}, card_db, HERO))
    assert result.loadout == Loadout(hands=(BOW, QUIVER))
    assert result.spares == (QUIVER,)
    assert not result.flags


def test_modular_overflow_requires_choice(card_db: CardDatabase) -> None:
    """Modular items need free zones; any zoned item can make room."""
    main = Counter({HEAD: 1, CHEST: 1, ARMS: 1, LEGS: 1, PLATING: 1, ANOTHOS: 1})
    result = derive_default(main, card_db, HERO)
    assert isinstance(result, NeedsChoice)
    assert result == NeedsChoice(
        options=(
            LoadoutConflict(
                "modular",
                (LEGS, PLATING, ARMS, CHEST, HEAD),
                result.options[0].flags,
            ),
        ),
        fixed=(ANOTHOS,),
    )
    assert conflict_codes(result) == {"modular": [MODULAR_OVERFLOW]}


def test_modular_fills_free_zone(card_db: CardDatabase) -> None:
    """Modular equipment takes a zone left free by the other items."""
    main = Counter({HEAD: 1, CHEST: 1, ARMS: 1, PLATING: 1})
    assert derived(derive_default(main, card_db, HERO)).loadout == Loadout(
        head=HEAD, chest=CHEST, arms=ARMS, modular=(PLATING,)
    )


def test_choice_applied(card_db: CardDatabase) -> None:
    """A legal subset of the main equipment becomes the default loadout."""
    main = Counter(
        {HEAD: 1, CHEST: 1, CHEST_2: 1, ANOTHOS: 1, BALL_BREAKER: 1, LANTERN: 1}
    )
    choice = Counter({HEAD: 1, CHEST_2: 1, BALL_BREAKER: 1, LANTERN: 1})
    assert derive_default(main, card_db, HERO, choice) == DerivedLoadout(
        Loadout(head=HEAD, chest=CHEST_2, hands=(BALL_BREAKER, LANTERN)),
        spares=(CHEST, ANOTHOS),
    )
    # A Loadout converts back to a choice.
    loadout = Loadout(head=HEAD, chest=CHEST, hands=(ANOTHOS,))
    result = derived(derive_default(main, card_db, HERO, Counter(loadout.items)))
    assert result.loadout == loadout
    assert not result.flags


def test_choice_resolves_modular_overflow(card_db: CardDatabase) -> None:
    """Dropping a zoned item makes room for the modular one."""
    main = Counter({HEAD: 1, CHEST: 1, ARMS: 1, LEGS: 1, PLATING: 1})
    choice = {HEAD: 1, CHEST: 1, ARMS: 1, PLATING: 1}
    assert derived(derive_default(main, card_db, HERO, choice)).loadout == Loadout(
        head=HEAD, chest=CHEST, arms=ARMS, modular=(PLATING,)
    )


def test_choice_honored_without_overflow_warns_empty_slot(
    card_db: CardDatabase,
) -> None:
    """A deliberate gap is kept, with a warning naming the slot and candidates."""
    main = Counter({HEAD: 1, LEGS: 1, BALL_BREAKER: 1})
    result = derived(derive_default(main, card_db, HERO, {HEAD: 1, BALL_BREAKER: 1}))
    assert result.loadout == Loadout(head=HEAD, hands=(BALL_BREAKER,))
    (flag,) = result.flags
    assert (flag.level, flag.code, flag.subject) == (
        FlagLevel.WARNING,
        EMPTY_SLOT,
        "legs",
    )
    assert str(LEGS) in flag.message
    assert result.flags.blocking()
    assert not result.flags.blocking({flag.fingerprint})


def test_stale_choice_drops_missing_keys(card_db: CardDatabase) -> None:
    """Keys and copies no longer in the main equipment are dropped and reported."""
    main = Counter({HEAD: 1, CHEST: 1, CHEST_2: 1, BALL_BREAKER: 1})
    choice = {HEAD: 2, CHEST: 1, LEGS: 1, BALL_BREAKER: 1}
    result = derived(derive_default(main, card_db, HERO, choice))
    assert result.loadout == Loadout(head=HEAD, chest=CHEST, hands=(BALL_BREAKER,))
    assert result.dropped == (LEGS, HEAD)
    assert [f.code for f in result.flags] == [CHOICE_DROPPED]
    assert not result.flags.errors
    assert not result.flags.warnings
    assert not result.flags.blocking()


def test_stale_unknown_card_is_dropped(card_db: CardDatabase) -> None:
    """A dropped key is never looked up, so a card gone from the data is fine."""
    gone = CardKey("No Such Helm")
    result = derived(derive_default({HEAD: 1}, card_db, HERO, {HEAD: 1, gone: 1}))
    assert result.loadout == Loadout(head=HEAD)
    assert result.dropped == (gone,)


def test_stale_choice_that_no_longer_fits_needs_choice(card_db: CardDatabase) -> None:
    """When nothing of the choice is usable, the overflow is asked again."""
    main = Counter({CHEST: 1, CHEST_2: 1})
    result = derive_default(main, card_db, HERO, {LEGS: 1, CHEST: 1, CHEST_2: 1})
    assert isinstance(result, NeedsChoice)
    assert conflict_codes(result) == {"chest": [ZONE_OVERFULL]}
    assert result.dropped == (LEGS,)
    assert [f.code for f in result.flags] == [CHOICE_DROPPED]


def test_fully_stale_choice_asks_again(card_db: CardDatabase) -> None:
    """Nothing left of the choice: treated as no choice, so the overflow is asked.

    Regression (review A4-1): the empty rest used to form an empty loadout.
    """
    main = Counter({CHEST: 1, CHEST_2: 1})
    result = derive_default(main, card_db, HERO, {LEGS: 1})
    assert isinstance(result, NeedsChoice)
    assert conflict_codes(result) == {"chest": [ZONE_OVERFULL]}
    assert result.dropped == (LEGS,)
    assert [f.code for f in result.flags] == [CHOICE_DROPPED]
    fits = derived(derive_default({HEAD: 1, CHEST: 1}, card_db, HERO, {LEGS: 1}))
    assert fits.loadout == Loadout(head=HEAD, chest=CHEST)
    assert fits.dropped == (LEGS,)
    assert [f.code for f in fits.flags] == [CHOICE_DROPPED]


def test_stale_choice_ignored_when_main_fits(card_db: CardDatabase) -> None:
    """Once the main equipment fits, a stale choice no longer restricts it.

    Regression (review A4-1); a non-stale choice is still honored.
    """
    main = Counter({HEAD: 1, CHEST: 1, BALL_BREAKER: 1})
    choice = {HEAD: 1, CHEST_2: 1, BALL_BREAKER: 1}
    result = derived(derive_default(main, card_db, HERO, choice))
    assert result.loadout == Loadout(head=HEAD, chest=CHEST, hands=(BALL_BREAKER,))
    assert result.dropped == (CHEST_2,)
    assert [f.code for f in result.flags] == [CHOICE_DROPPED]
    kept = derived(derive_default(main, card_db, HERO, {HEAD: 1, BALL_BREAKER: 1}))
    assert kept.loadout == Loadout(head=HEAD, hands=(BALL_BREAKER,))


def test_illegal_choice_needs_choice(card_db: CardDatabase) -> None:
    """A choice that does not fit the slots is ignored and the user is asked."""
    main = Counter({CHEST: 1, CHEST_2: 1})
    result = derive_default(main, card_db, HERO, {CHEST: 1, CHEST_2: 1})
    assert result == derive_default(main, card_db, HERO)
    assert isinstance(result, NeedsChoice)


def test_kayo_has_one_weapon_zone(card_db: CardDatabase) -> None:
    """Two 1H items overflow Kayo's single weapon zone; a 2H never fits."""
    main = Counter({BALL_BREAKER: 1, LANTERN: 1, ANOTHOS: 1})
    usual = derive_default({BALL_BREAKER: 1, LANTERN: 1}, card_db, HERO)
    assert isinstance(usual, DerivedLoadout)
    result = derive_default(main, card_db, KAYO)
    assert isinstance(result, NeedsChoice)
    assert conflict_codes(result) == {"hands": [HANDS_OVERFULL]}
    assert derived(derive_default(main, card_db, KAYO, {LANTERN: 1})) == (
        DerivedLoadout(Loadout(hands=(LANTERN,)), spares=(ANOTHOS, BALL_BREAKER))
    )
    assert isinstance(derive_default(main, card_db, KAYO, {ANOTHOS: 1}), NeedsChoice)


def test_gravy_bones_compass_without_2h_warning(card_db: CardDatabase) -> None:
    """Compass of Sunken Depths leaves one hand free, but a 2H cannot use it."""
    main = Counter({COMPASS: 1, TALISHAR: 1})
    result = derive_default(main, card_db, GRAVY, {COMPASS: 1})
    assert result == DerivedLoadout(
        Loadout(hands=(COMPASS,)), FlagSet(), spares=(TALISHAR,)
    )


@pytest.mark.parametrize(
    ("choice", "message"),
    [
        pytest.param({HEAD: 0}, "choice counts must be at least 1", id="zero"),
        pytest.param({HEAD: -1, LEGS: 1}, "choice counts", id="negative"),
    ],
)
def test_bad_choice_raises(
    card_db: CardDatabase, choice: dict[CardKey, int], message: str
) -> None:
    """Choice counts below 1 are invalid input, not a stale choice."""
    main = Counter({HEAD: 1, CHEST: 1, CHEST_2: 1})
    with pytest.raises(DefaultLoadoutError, match=message):
        derive_default(main, card_db, HERO, choice)


def test_bad_main_equipment_raises(card_db: CardDatabase) -> None:
    """Deck equipment, bad counts, unknown cards and non-heroes are rejected."""
    with pytest.raises(DefaultLoadoutError, match="not loadout equipment"):
        derive_default({EVO_RECALL: 1}, card_db, HERO)
    with pytest.raises(DefaultLoadoutError, match="main equipment counts"):
        derive_default({HEAD: -1}, card_db, HERO)
    with pytest.raises(UnknownCardError):
        derive_default({CardKey("No Such Helm"): 1}, card_db, HERO)
    with pytest.raises(ValueError, match="is not a hero"):
        derive_default({HEAD: 1}, card_db, ANOTHOS)


def test_choice_leaving_quiver_and_modular_out_warns(card_db: CardDatabase) -> None:
    """Deliberately left-out quiver and modular items get their own warnings."""
    main = Counter({HEAD: 1, BOW: 1, QUIVER: 1, PLATING: 1})
    result = derived(derive_default(main, card_db, HERO, {HEAD: 1, BOW: 1}))
    assert result.loadout == Loadout(head=HEAD, hands=(BOW,))
    assert {(f.level, f.code, f.subject) for f in result.flags} == {
        (FlagLevel.WARNING, UNUSED_QUIVER, "quiver"),
        (FlagLevel.WARNING, SPARE_MODULAR, str(PLATING)),
    }
    assert len(result.flags.blocking()) == 2


@pytest.mark.parametrize("copies", [3, 4])
def test_extra_one_handed_copies_need_no_choice(
    card_db: CardDatabase, copies: int
) -> None:
    """Spare copies of a 1H weapon stay unequipped, without a flag or a choice."""
    result = derived(derive_default({BALL_BREAKER: copies}, card_db, HERO))
    assert result == DerivedLoadout(
        Loadout(hands=(BALL_BREAKER, BALL_BREAKER)),
        spares=(BALL_BREAKER,) * (copies - 2),
    )
    assert not result.flags


def test_extra_copies_with_other_slots_filled(card_db: CardDatabase) -> None:
    """Trimmed copies do not stop other conflicts from being reported."""
    main = Counter({BALL_BREAKER: 3, CHEST: 1, CHEST_2: 1})
    result = derive_default(main, card_db, HERO)
    assert isinstance(result, NeedsChoice)
    assert [c.subject for c in result.options] == ["chest"]
    assert result.fixed == (BALL_BREAKER, BALL_BREAKER)


@pytest.mark.parametrize(
    ("main", "hero", "expected"),
    [
        pytest.param(
            {BALL_BREAKER: 3},
            KAYO,
            DerivedLoadout(Loadout(hands=(BALL_BREAKER,)), spares=(BALL_BREAKER,) * 2),
            id="kayo-one-weapon-zone-takes-one-of-three",
        ),
        pytest.param(
            {ANOTHOS: 2},
            HERO,
            DerivedLoadout(Loadout(hands=(ANOTHOS,)), spares=(ANOTHOS,)),
            id="two-handed-copies-equip-one",
        ),
        pytest.param(
            {HEAD: 2},
            HERO,
            DerivedLoadout(Loadout(head=HEAD), spares=(HEAD,)),
            id="zone-piece-copies-equip-one",
        ),
    ],
)
def test_extra_copies_equip_one(
    card_db: CardDatabase,
    main: dict[CardKey, int],
    hero: CardKey,
    expected: DerivedLoadout,
) -> None:
    """Spare copies of a card that fits once stay unequipped."""
    assert derived(derive_default(main, card_db, hero)) == expected


def test_extra_quiver_copies_equip_one(card_db: CardDatabase) -> None:
    """Copies of one quiver follow the one-quiver rule (a bow stays a choice)."""
    result = derived(derive_default({QUIVER: 2}, card_db, HERO))
    assert result.loadout == Loadout(hands=(QUIVER,))
    assert not result.flags


def test_mixed_one_handed_still_need_choice(card_db: CardDatabase) -> None:
    """Different 1H candidates are a real choice, with every copy listed."""
    main = Counter({BALL_BREAKER: 3, PARRY_BLADE: 1})
    result = derive_default(main, card_db, HERO)
    assert isinstance(result, NeedsChoice)
    assert result.options[0].candidates == (
        BALL_BREAKER,
        BALL_BREAKER,
        BALL_BREAKER,
        PARRY_BLADE,
    )
    pick = derived(derive_default(main, card_db, HERO, {BALL_BREAKER: 2}))
    assert pick.loadout == Loadout(hands=(BALL_BREAKER, BALL_BREAKER))
    assert not pick.flags


def test_choice_of_two_from_three_copies(card_db: CardDatabase) -> None:
    """An explicit choice of fewer copies than main holds is honored."""
    one = derived(derive_default({BALL_BREAKER: 3}, card_db, HERO, {BALL_BREAKER: 1}))
    assert one.loadout == Loadout(hands=(BALL_BREAKER,))
    two = derived(derive_default({BALL_BREAKER: 3}, card_db, HERO, {BALL_BREAKER: 2}))
    assert two.loadout == Loadout(hands=(BALL_BREAKER, BALL_BREAKER))
    assert not two.flags


def test_stale_choice_ignored_when_copies_fit(card_db: CardDatabase) -> None:
    """A stale choice is ignored when trimmed main no longer overflows."""
    stale = {BALL_BREAKER: 1, HEAD: 1}
    result = derived(derive_default({BALL_BREAKER: 3}, card_db, HERO, stale))
    assert result.loadout == Loadout(hands=(BALL_BREAKER, BALL_BREAKER))
    assert result.dropped == (HEAD,)


def test_spares_on_every_path(card_db: CardDatabase) -> None:
    """Spares are the main equipment minus the equipped items on each path."""
    fits = derived(derive_default({HEAD: 1, BALL_BREAKER: 1}, card_db, HERO))
    assert fits.spares == ()
    trimmed = derived(derive_default({BALL_BREAKER: 3, HEAD: 1}, card_db, HERO))
    assert trimmed.spares == (BALL_BREAKER,)
    main = Counter({BALL_BREAKER: 2, PARRY_BLADE: 1, PLATING: 1})
    picked = derived(derive_default(main, card_db, HERO, {PARRY_BLADE: 1}))
    assert picked.spares == (PLATING, BALL_BREAKER, BALL_BREAKER)
    stale = derived(derive_default(main, card_db, HERO, {PARRY_BLADE: 1, HEAD: 1}))
    assert stale.dropped == (HEAD,)
    assert stale.spares == (PLATING, BALL_BREAKER, BALL_BREAKER)
    ignored = derived(derive_default({BALL_BREAKER: 3}, card_db, HERO, {HEAD: 1}))
    assert ignored.spares == (BALL_BREAKER,)


def test_needs_choice_leaves_out_forced_spares(card_db: CardDatabase) -> None:
    """Copies no choice could keep are neither fixed nor contested."""
    main = Counter({BALL_BREAKER: 3, CHEST: 1, CHEST_2: 1, HEAD: 2})
    result = derive_default(main, card_db, HERO)
    assert isinstance(result, NeedsChoice)
    assert result.fixed == (BALL_BREAKER, BALL_BREAKER, HEAD)
    contested = {key for conflict in result.options for key in conflict.candidates}
    assert not contested & {BALL_BREAKER, HEAD}


def test_zone_and_hands_trim_together(card_db: CardDatabase) -> None:
    """A zone trim and a hands trim in the same main equipment both apply."""
    result = derived(derive_default({HEAD: 2, BALL_BREAKER: 3}, card_db, HERO))
    assert result.loadout == Loadout(head=HEAD, hands=(BALL_BREAKER, BALL_BREAKER))
    assert result.spares == (BALL_BREAKER, HEAD)


def test_two_handed_copies_with_a_one_handed_still_ask(card_db: CardDatabase) -> None:
    """Anothos x2 beside a 1H weapon: 2H or 1H is a real choice."""
    result = derive_default({ANOTHOS: 2, BALL_BREAKER: 1}, card_db, HERO)
    assert isinstance(result, NeedsChoice)
    assert result.options[0].candidates == (ANOTHOS, ANOTHOS, BALL_BREAKER)


def test_unequippable_copies_still_ask(card_db: CardDatabase) -> None:
    """A hero who can equip none of the copies keeps the prompt."""
    bolfar = CardKey("Bolfar, Bear Hands")
    result = derive_default({BALL_BREAKER: 3}, card_db, bolfar)
    assert isinstance(result, NeedsChoice)
    kayo = derive_default({ANOTHOS: 2}, card_db, KAYO)
    assert isinstance(kayo, NeedsChoice)
    assert kayo.options[0].candidates == (ANOTHOS, ANOTHOS)


def test_kayo_bow_and_quiver_resolve_to_the_quiver(card_db: CardDatabase) -> None:
    """Kayo's one weapon zone cannot hold the bow, so the quiver is forced.

    Only reachable in an already-illegal deck: bow and quiver are Ranger cards,
    so the card-pool check flags them for Kayo (Brute).
    """
    result = derived(derive_default({BOW: 1, QUIVER: 1}, card_db, KAYO))
    assert result.loadout == Loadout(hands=(QUIVER,))
    assert result.spares == (BOW,)


def test_illegal_choice_is_replaced_by_trimmed_main(card_db: CardDatabase) -> None:
    """A choice naming all three copies is ignored once main fits trimmed."""
    result = derived(
        derive_default({BALL_BREAKER: 3}, card_db, HERO, {BALL_BREAKER: 3})
    )
    assert result.loadout == Loadout(hands=(BALL_BREAKER, BALL_BREAKER))
    assert not result.flags


def test_kayo_two_handed_and_one_handed_equips_the_one_handed(
    card_db: CardDatabase,
) -> None:
    """Realistic Kayo case: the 2H cannot fit, so the 1H is forced."""
    result = derived(derive_default({ANOTHOS: 1, BALL_BREAKER: 1}, card_db, KAYO))
    assert result.loadout == Loadout(hands=(BALL_BREAKER,))
    assert result.spares == (ANOTHOS,)


@pytest.mark.parametrize("hero", [HERO, KAYO])
def test_many_distinct_hand_keys_stay_fast(
    card_db: CardDatabase, hero: CardKey
) -> None:
    """Every fixture hand item x3 resolves quickly (selections are size-capped)."""
    keys = [c.key for c in card_db if c.counts_toward_decklist and c.hand_use]
    assert len(keys) >= 12
    start = time.perf_counter()
    result = derive_default(dict.fromkeys(keys, 3), card_db, hero)
    assert isinstance(result, NeedsChoice)
    assert time.perf_counter() - start < 2


# --- choice_conflicts (the loadout picker) ----------------------------------


def test_choice_that_fits_has_no_conflicts(card_db: CardDatabase) -> None:
    choice = Counter({ANOTHOS: 1, HEAD: 1, PLATING: 1})
    assert choice_conflicts(choice, card_db, HERO) == ()


def test_choice_conflicts_name_the_slot_group(card_db: CardDatabase) -> None:
    choice = Counter({ANOTHOS: 1, BALL_BREAKER: 1, CHEST: 1, CHEST_2: 1})
    conflicts = choice_conflicts(choice, card_db, HERO)
    assert {c.subject: [f.code for f in c.flags] for c in conflicts} == {
        "chest": [ZONE_OVERFULL],
        "hands": [HANDS_OVERFULL],
    }


def test_choice_conflicts_keep_copies(card_db: CardDatabase) -> None:
    """Unlike ``derive_default``, copies are not trimmed: a choice is exact."""
    conflicts = choice_conflicts(Counter({BALL_BREAKER: 3}), card_db, HERO)
    assert [c.subject for c in conflicts] == ["hands"]


def test_choice_conflicts_follow_hero_slots(card_db: CardDatabase) -> None:
    choice = Counter({BALL_BREAKER: 2})
    assert choice_conflicts(choice, card_db, HERO) == ()
    assert [c.subject for c in choice_conflicts(choice, card_db, KAYO)] == ["hands"]


def test_choice_conflicts_reject_bad_counts(card_db: CardDatabase) -> None:
    with pytest.raises(DefaultLoadoutError, match="at least 1"):
        choice_conflicts({HEAD: 0}, card_db, HERO)


# --- maximal_selections (matchup pool picks) ---------------------------------


def test_maximal_selections_list_every_real_choice(card_db: CardDatabase) -> None:
    items = {ANOTHOS: 1, BALL_BREAKER: 1, LANTERN: 1, HEAD: 2, CHEST: 1}
    assert maximal_selections(items, card_db, HERO) == (
        Counter({ANOTHOS: 1, HEAD: 1, CHEST: 1}),
        Counter({BALL_BREAKER: 1, LANTERN: 1, HEAD: 1, CHEST: 1}),
    )


def test_maximal_selections_single_when_everything_fits(card_db: CardDatabase) -> None:
    items = Counter({HEAD: 1, PLATING: 1, BOW: 1, QUIVER: 1})
    assert maximal_selections(items, card_db, HERO) == (items,)


def test_maximal_selections_modular_against_zones(card_db: CardDatabase) -> None:
    """A modular item for a full body replaces any one zoned item."""
    items = {HEAD: 1, CHEST: 1, ARMS: 1, LEGS: 1, PLATING: 1}
    selections = maximal_selections(items, card_db, HERO)
    assert Counter({HEAD: 1, CHEST: 1, ARMS: 1, LEGS: 1}) in selections
    assert len(selections) == 5
    assert sum(selection[PLATING] for selection in selections) == 4


def test_maximal_selections_empty_when_nothing_fits(card_db: CardDatabase) -> None:
    assert maximal_selections({ANOTHOS: 1}, card_db, BOLFAR) == (Counter(),)


def test_maximal_selections_reject_bad_items(card_db: CardDatabase) -> None:
    with pytest.raises(DefaultLoadoutError, match="at least 1"):
        maximal_selections({HEAD: 0}, card_db, HERO)
    with pytest.raises(DefaultLoadoutError, match="not loadout equipment"):
        maximal_selections({EVO_RECALL: 1}, card_db, HERO)
