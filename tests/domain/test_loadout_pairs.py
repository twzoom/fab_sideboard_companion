"""Tests for the pairing of a loadout difference (``domain/loadout_pairs.py``)."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.loadout import Loadout
from fab_sideboard_companion.domain.loadout_pairs import pair_loadouts
from fab_sideboard_companion.domain.rule_pairs import check_pairs
from fab_sideboard_companion.domain.rules import GENERAL, Condition, Rule
from tests.factories import swap_lines

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase

HEAD = CardKey("Teklo Base Head")
CHEST = CardKey("Alluvion Constellas")
CHEST_2 = CardKey("Aether Ironweave")
ARMS = CardKey("Aether Bindings of the Third Age")
PLATING = CardKey("Adaptive Plating")
DISSOLVER = CardKey("Adaptive Dissolver")
ANOTHOS = CardKey("Anothos")
BALL_BREAKER = CardKey("Ball Breaker")
LANTERN = CardKey("Arcane Lantern")
QUIVER = CardKey("Driftwood Quiver")


def test_no_difference_no_lines(card_db: CardDatabase) -> None:
    loadout = Loadout(head=HEAD, hands=(ANOTHOS,))

    paired = pair_loadouts(loadout, loadout, card_db)

    assert (paired.lines, paired.unpaired) == ((), ())


def test_a_zone_piece_swap(card_db: CardDatabase) -> None:
    paired = pair_loadouts(Loadout(chest=CHEST), Loadout(chest=CHEST_2), card_db)

    assert paired.lines == swap_lines(CHEST, CHEST_2)
    assert paired.unpaired == ()


def test_a_weapon_swap(card_db: CardDatabase) -> None:
    paired = pair_loadouts(
        Loadout(hands=(ANOTHOS,)), Loadout(hands=(BALL_BREAKER,)), card_db
    )

    assert paired.lines == swap_lines(ANOTHOS, BALL_BREAKER)


def test_positions_of_modular_items_are_no_difference(card_db: CardDatabase) -> None:
    before = Loadout(modular=(PLATING,))
    after = Loadout(head=PLATING)

    paired = pair_loadouts(before, after, card_db)

    # Only which items are worn counts: the same item stays the same item.
    assert paired.lines == ()
    assert paired.unpaired == ()


def test_modular_item_takes_a_zone_piece_place(card_db: CardDatabase) -> None:
    paired = pair_loadouts(Loadout(chest=CHEST), Loadout(modular=(PLATING,)), card_db)

    assert paired.lines == swap_lines(CHEST, PLATING)


def test_filling_an_empty_slot_is_unpaired(card_db: CardDatabase) -> None:
    paired = pair_loadouts(Loadout(head=HEAD), Loadout(head=HEAD, arms=ARMS), card_db)

    assert paired.lines == ()
    assert paired.unpaired == (ARMS,)


def test_emptying_a_slot_is_unpaired(card_db: CardDatabase) -> None:
    paired = pair_loadouts(Loadout(head=HEAD, arms=ARMS), Loadout(head=HEAD), card_db)

    assert paired.lines == ()
    assert paired.unpaired == (ARMS,)


def test_hands_setup_that_changes_size_pairs_what_it_can(
    card_db: CardDatabase,
) -> None:
    before = Loadout(hands=(BALL_BREAKER, LANTERN))
    after = Loadout(hands=(ANOTHOS,))

    paired = pair_loadouts(before, after, card_db)

    assert paired.lines == swap_lines(BALL_BREAKER, ANOTHOS)
    assert paired.unpaired == (LANTERN,)


def test_off_hand_swaps_with_a_quiver(card_db: CardDatabase) -> None:
    paired = pair_loadouts(
        Loadout(hands=(BALL_BREAKER, LANTERN)),
        Loadout(hands=(BALL_BREAKER, QUIVER)),
        card_db,
    )

    assert paired.lines == swap_lines(LANTERN, QUIVER)


def test_an_added_item_pairs_with_one_removed_item_only(card_db: CardDatabase) -> None:
    before = Loadout(head=HEAD, chest=CHEST, arms=ARMS)
    after = Loadout(modular=(PLATING,))

    paired = pair_loadouts(before, after, card_db)

    assert len(paired.lines) == 2
    assert len(paired.unpaired) == 2


def test_a_modular_item_never_takes_the_only_partner(card_db: CardDatabase) -> None:
    before = Loadout(chest=CHEST, modular=(PLATING,))
    after = Loadout(head=HEAD, chest=CHEST_2)

    # The plating sorts first and fits the new chest, the old chest's only partner.
    paired = pair_loadouts(before, after, card_db)

    assert paired.unpaired == ()
    assert set(paired.lines) == {
        *swap_lines(CHEST, CHEST_2),
        *swap_lines(PLATING, HEAD),
    }


def test_zone_pieces_cross_before_modular_items_pair(card_db: CardDatabase) -> None:
    before = Loadout(chest=CHEST, modular=(DISSOLVER,))
    after = Loadout(head=HEAD, modular=(PLATING,))

    # Dissolver to Plating would leave the chest and the head piece over.
    paired = pair_loadouts(before, after, card_db)

    assert paired.unpaired == ()
    assert set(paired.lines) == {
        *swap_lines(CHEST, PLATING),
        *swap_lines(DISSOLVER, HEAD),
    }


def test_an_item_goes_to_the_one_with_as_many_copies(card_db: CardDatabase) -> None:
    bow, blade = CardKey("Dreadbore"), CardKey("Nebula Blade")
    before = Loadout(hands=(ANOTHOS, BALL_BREAKER, BALL_BREAKER))
    after = Loadout(hands=(bow, bow, blade))

    paired = pair_loadouts(before, after, card_db)

    assert paired.unpaired == ()
    assert set(paired.lines) == {
        *swap_lines(ANOTHOS, blade),
        *swap_lines(BALL_BREAKER, bow, 2),
    }


def test_paired_lines_pass_the_pair_check(card_db: CardDatabase) -> None:
    before = Loadout(chest=CHEST, hands=(ANOTHOS,))
    after = Loadout(chest=CHEST_2, hands=(BALL_BREAKER,))
    paired = pair_loadouts(before, after, card_db)
    rule = Rule(
        id="01968a2e-4c1d-7a3b-9f00-0123456789ab",
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"aggro"})),
        lines=paired.lines,
        priority=0,
    )

    check_pairs(rule, card_db)
    assert paired.unpaired == ()
