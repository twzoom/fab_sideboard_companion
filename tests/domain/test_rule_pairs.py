"""Tests for the pairing of equipment and weapon lines (``domain/rule_pairs.py``)."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.rule_pairs import (
    ItemKind,
    can_replace,
    check_pairs,
    item_kind,
    kind_of,
    pair_problems,
    split_lines,
)
from fab_sideboard_companion.domain.rules import GENERAL, Condition, Line, Rule, Side
from tests.factories import cut, put, swap_lines

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase

HEAD = CardKey("Teklo Base Head")
CHEST = CardKey("Alluvion Constellas")
CHEST_2 = CardKey("Aether Ironweave")
ARMS = CardKey("Aether Bindings of the Third Age")
PLATING = CardKey("Adaptive Plating")
ANOTHOS = CardKey("Anothos")
BALL_BREAKER = CardKey("Ball Breaker")
LANTERN = CardKey("Arcane Lantern")
QUIVER = CardKey("Driftwood Quiver")
SINK = CardKey("Sink Below", Pitch.RED)
GONE = CardKey("Not In The Data")


def make_rule(*lines: Line) -> Rule:
    return Rule(
        id="01968a2e-4c1d-7a3b-9f00-0123456789ab",
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"aggro"})),
        lines=lines,
        priority=0,
    )


@pytest.mark.parametrize(
    ("key", "kind"),
    [
        (SINK, ItemKind.DECK),
        (HEAD, ItemKind.ZONE),
        (PLATING, ItemKind.MODULAR),
        (ANOTHOS, ItemKind.WEAPON),
        (BALL_BREAKER, ItemKind.WEAPON),
        (LANTERN, ItemKind.HAND),
        (QUIVER, ItemKind.HAND),
    ],
)
def test_item_kind(card_db: CardDatabase, key: CardKey, kind: ItemKind) -> None:
    assert item_kind(card_db.get(key)) is kind
    assert kind_of(key, card_db) is kind


def test_kind_of_unknown_card_is_deck(card_db: CardDatabase) -> None:
    assert kind_of(GONE, card_db) is ItemKind.DECK


@pytest.mark.parametrize(
    ("added", "removed", "allowed"),
    [
        (ANOTHOS, BALL_BREAKER, True),  # weapon for weapon
        (BALL_BREAKER, ANOTHOS, True),
        (LANTERN, QUIVER, True),  # off-hand for quiver
        (CHEST_2, CHEST, True),  # same zone
        (ARMS, CHEST, False),  # other zone
        (HEAD, CHEST, False),
        (PLATING, CHEST, True),  # modular for any zone piece
        (CHEST, PLATING, True),  # and the reverse
        (PLATING, PLATING, True),
        (PLATING, ANOTHOS, False),  # never a weapon, off-hand or quiver
        (ANOTHOS, PLATING, False),
        (LANTERN, PLATING, False),
        (ANOTHOS, CHEST, False),  # weapon for equipment
        (CHEST, LANTERN, False),
        (LANTERN, ANOTHOS, False),
        (SINK, SINK, False),  # a deck card never pairs
        (SINK, CHEST, False),
        (CHEST, SINK, False),
    ],
)
def test_can_replace(
    card_db: CardDatabase, added: CardKey, removed: CardKey, *, allowed: bool
) -> None:
    assert can_replace(card_db.get(added), card_db.get(removed)) is allowed


def test_deck_lines_need_no_pair(card_db: CardDatabase) -> None:
    rule = make_rule(cut(SINK), Line.tag(Side.ADD, "fast", 1))

    assert pair_problems(rule, card_db) == []
    check_pairs(rule, card_db)


def test_a_swap_is_fine(card_db: CardDatabase) -> None:
    rule = make_rule(*swap_lines(CHEST, CHEST_2), *swap_lines(ANOTHOS, BALL_BREAKER))

    assert pair_problems(rule, card_db) == []


def test_added_equipment_without_a_removed_one_is_a_problem(
    card_db: CardDatabase,
) -> None:
    rule = make_rule(put(CHEST))

    assert pair_problems(rule, card_db) == [
        f"{CHEST} is added without replacing an item"
    ]
    with pytest.raises(ValueError, match="without replacing"):
        check_pairs(rule, card_db)


def test_removed_equipment_without_an_added_one_is_a_problem(
    card_db: CardDatabase,
) -> None:
    rule = make_rule(cut(CHEST))

    assert pair_problems(rule, card_db) == [
        f"{CHEST} is removed 1x but 0x added in its place"
    ]


def test_counts_must_add_up(card_db: CardDatabase) -> None:
    rule = make_rule(cut(CHEST, 2), put(CHEST_2, 1, replaces=CHEST))

    assert pair_problems(rule, card_db) == [
        f"{CHEST} is removed 2x but 1x added in its place"
    ]


def test_one_removed_item_may_have_several_replacements(card_db: CardDatabase) -> None:
    rule = make_rule(
        cut(PLATING, 2), put(CHEST, 1, replaces=PLATING), put(ARMS, 1, replaces=PLATING)
    )

    assert pair_problems(rule, card_db) == []


def test_wrong_kind_is_a_problem(card_db: CardDatabase) -> None:
    rule = make_rule(cut(CHEST), put(ANOTHOS, 1, replaces=CHEST))

    assert f"{ANOTHOS} can't take the place of {CHEST}" in pair_problems(rule, card_db)


def test_a_deck_card_cannot_replace(card_db: CardDatabase) -> None:
    rule = make_rule(cut(CHEST), put(SINK, 1, replaces=CHEST))

    problems = pair_problems(rule, card_db)

    assert f"{SINK} is a deck card: it can't replace {CHEST}" in problems


def test_unknown_card_is_a_problem(card_db: CardDatabase) -> None:
    rule = make_rule(cut(GONE))

    assert pair_problems(rule, card_db) == [f"{GONE} is not in the card data"]


def test_split_lines(card_db: CardDatabase) -> None:
    rule = make_rule(
        cut(SINK),
        Line.tag(Side.ADD, "fast", 1),
        *swap_lines(CHEST, CHEST_2),
        *swap_lines(ANOTHOS, BALL_BREAKER),
    )

    split = split_lines(rule, card_db)

    assert {line.key for line in split.deck if line.key} == {SINK}
    assert len(split.deck) == 2
    assert {swap.key for swap in split.swaps} == {CHEST, ANOTHOS}
    assert split.stray == ()
    swap = next(s for s in split.swaps if s.key == CHEST)
    assert [line.key for line in swap.added] == [CHEST_2]
    assert swap.problem(card_db) is None


def test_split_lines_stray_and_swap_problem(card_db: CardDatabase) -> None:
    rule = make_rule(put(CHEST), cut(ARMS), put(PLATING, 2, replaces=ARMS))

    split = split_lines(rule, card_db)

    assert [line.key for line in split.stray] == [CHEST]
    (swap,) = split.swaps
    assert swap.problem(card_db) == f"{ARMS} is removed 1x but 2x added"
    crossed = make_rule(cut(CHEST), put(ANOTHOS, 1, replaces=CHEST))
    (bad,) = split_lines(crossed, card_db).swaps
    assert bad.problem(card_db) == f"{ANOTHOS} can't take the place of {CHEST}"
