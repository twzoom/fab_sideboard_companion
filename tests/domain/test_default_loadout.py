"""Tests for deriving the default loadout from the main deck's equipment."""

from collections import Counter

import pytest

from fab_sideboard_companion.cards.database import CardDatabase, UnknownCardError
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.loadout import (
    HANDS_OVERFULL,
    MODULAR_OVERFLOW,
    TOO_MANY_QUIVERS,
    ZONE_OVERFULL,
    DefaultLoadoutError,
    Loadout,
    LoadoutConflict,
    NeedsChoice,
    derive_default,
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


def conflict_codes(result: NeedsChoice) -> dict[str, list[str]]:
    """Map each conflict's subject to its flag codes."""
    return {c.subject: [f.code for f in c.flags] for c in result.options}


def test_fits_without_choice(card_db: CardDatabase) -> None:
    """Equipment that fits becomes the loadout, quiver beside the bow included."""
    main = Counter({HEAD: 1, CHEST: 1, ARMS: 1, BOW: 1, QUIVER: 1, PLATING: 1})
    result = derive_default(main, card_db)
    assert result == Loadout(
        head=HEAD, chest=CHEST, arms=ARMS, hands=(BOW, QUIVER), modular=(PLATING,)
    )
    assert isinstance(result, Loadout)
    assert not validate(result, card_db)
    assert derive_default(Counter(), card_db) == Loadout()


def test_two_one_handers_fit(card_db: CardDatabase) -> None:
    """Two copies of a 1H weapon fill both hands."""
    result = derive_default({BALL_BREAKER: 2, LEGS: 1}, card_db)
    assert result == Loadout(legs=LEGS, hands=(BALL_BREAKER, BALL_BREAKER))


def test_overflow_requires_choice(card_db: CardDatabase) -> None:
    """Overflowing zones and hands are reported with their candidates."""
    main = Counter(
        {HEAD: 1, CHEST: 1, CHEST_2: 1, ANOTHOS: 1, BALL_BREAKER: 1, LANTERN: 1}
    )
    result = derive_default(main, card_db)
    assert isinstance(result, NeedsChoice)
    assert [c.subject for c in result.options] == ["chest", "hands"]
    chest, hands = result.options
    assert chest.candidates == (CHEST_2, CHEST)
    assert [f.code for f in chest.flags] == [ZONE_OVERFULL]
    assert hands.candidates == (ANOTHOS, LANTERN, BALL_BREAKER)
    assert [f.code for f in hands.flags] == [HANDS_OVERFULL]
    assert result.fixed == (HEAD,)
    # Deterministic: insertion order of the input does not matter.
    assert derive_default(dict(reversed(main.items())), card_db) == result


def test_two_quivers_need_choice(card_db: CardDatabase) -> None:
    """Two quivers beside a bow are one hands conflict with both flags."""
    result = derive_default({BOW: 1, QUIVER: 2}, card_db)
    assert isinstance(result, NeedsChoice)
    assert conflict_codes(result) == {"hands": [HANDS_OVERFULL, TOO_MANY_QUIVERS]}


def test_modular_overflow_requires_choice(card_db: CardDatabase) -> None:
    """Modular items need free zones; any zoned item can make room."""
    main = Counter({HEAD: 1, CHEST: 1, ARMS: 1, LEGS: 1, PLATING: 1, ANOTHOS: 1})
    result = derive_default(main, card_db)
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
    assert derive_default(main, card_db) == Loadout(
        head=HEAD, chest=CHEST, arms=ARMS, modular=(PLATING,)
    )


def test_choice_applied(card_db: CardDatabase) -> None:
    """A legal subset of the main equipment becomes the default loadout."""
    main = Counter(
        {HEAD: 1, CHEST: 1, CHEST_2: 1, ANOTHOS: 1, BALL_BREAKER: 1, LANTERN: 1}
    )
    choice = Counter({HEAD: 1, CHEST_2: 1, BALL_BREAKER: 1, LANTERN: 1})
    assert derive_default(main, card_db, choice) == Loadout(
        head=HEAD, chest=CHEST_2, hands=(BALL_BREAKER, LANTERN)
    )
    # A Loadout converts back to a choice.
    loadout = Loadout(head=HEAD, chest=CHEST, hands=(ANOTHOS,))
    assert derive_default(main, card_db, Counter(loadout.items)) == loadout


def test_choice_resolves_modular_overflow(card_db: CardDatabase) -> None:
    """Dropping a zoned item makes room for the modular one."""
    main = Counter({HEAD: 1, CHEST: 1, ARMS: 1, LEGS: 1, PLATING: 1})
    choice = {HEAD: 1, CHEST: 1, ARMS: 1, PLATING: 1}
    assert derive_default(main, card_db, choice) == Loadout(
        head=HEAD, chest=CHEST, arms=ARMS, modular=(PLATING,)
    )


@pytest.mark.parametrize(
    ("choice", "message"),
    [
        pytest.param({LEGS: 1}, "not part of the main equipment: Achilles", id="key"),
        pytest.param({HEAD: 2}, "not part of the main equipment: Teklo", id="copies"),
        pytest.param({CHEST: 1, CHEST_2: 1}, "does not fit the slots", id="illegal"),
        pytest.param({HEAD: 0}, "choice counts must be at least 1", id="zero"),
    ],
)
def test_bad_choice_raises(
    card_db: CardDatabase, choice: dict[CardKey, int], message: str
) -> None:
    """A choice must be a legal sub-multiset of the main equipment."""
    main = Counter({HEAD: 1, CHEST: 1, CHEST_2: 1})
    with pytest.raises(DefaultLoadoutError, match=message):
        derive_default(main, card_db, choice)


def test_bad_main_equipment_raises(card_db: CardDatabase) -> None:
    """Deck equipment, bad counts and unknown cards are rejected."""
    with pytest.raises(DefaultLoadoutError, match="not loadout equipment"):
        derive_default({EVO_RECALL: 1}, card_db)
    with pytest.raises(DefaultLoadoutError, match="main equipment counts"):
        derive_default({HEAD: -1}, card_db)
    with pytest.raises(UnknownCardError):
        derive_default({CardKey("No Such Helm"): 1}, card_db)
