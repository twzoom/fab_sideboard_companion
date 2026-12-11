"""Tests for renaming a tag inside rules (``domain/tag_rename.py``)."""

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    Condition,
    HeroScope,
    Line,
    Rule,
)
from fab_sideboard_companion.domain.tag_rename import (
    rename_opponent_tag_in_rule,
    rename_role_tag_in_rule,
)
from tests.factories import put, tag_swap

RULE_ID = "01968a2e-4c1d-7a3b-9f00-0123456789aa"
CARD = CardKey("Alpha")


def general(lines: tuple[Line, ...], tags: set[str]) -> Rule:
    return Rule(
        id=RULE_ID,
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset(tags)),
        lines=lines,
        priority=0,
    )


def test_role_rename_in_tag_swaps() -> None:
    swap = tag_swap("slow", "slow", 2, concentrate=True)
    other = tag_swap("kw:ward", "fast", 1)
    rule = general((*swap, *other, put(CARD)), {"aggro"})
    renamed = rename_role_tag_in_rule(rule, "slow", "sluggish")
    assert (
        renamed.lines
        == Rule(
            id=RULE_ID,
            scope=GENERAL,
            condition=rule.condition,
            lines=(
                *tag_swap("sluggish", "sluggish", 2, concentrate=True),
                *other,
                put(CARD),
            ),
            priority=0,
        ).lines
    )
    assert renamed.id == rule.id
    assert renamed.condition == rule.condition


def test_role_rename_leaves_other_rules() -> None:
    rule = general(tag_swap("kw:ward", "fast", 1), {"slow"})
    assert rename_role_tag_in_rule(rule, "slow", "x") is rule
    hero = Rule(
        id=RULE_ID,
        scope=HeroScope(hero=CardKey("Kano")),
        lines=(put(CARD),),
        priority=0,
    )
    assert rename_role_tag_in_rule(hero, "slow", "x") is hero


def test_opponent_rename_in_condition() -> None:
    rule = general((put(CARD),), {"aggro", "arcane"})
    renamed = rename_opponent_tag_in_rule(rule, "aggro", "fast")
    assert renamed.condition == Condition(opponent_tags=frozenset({"fast", "arcane"}))
    assert rename_opponent_tag_in_rule(rule, "nope", "x") is rule


def test_opponent_rename_merges_into_existing_entry() -> None:
    rule = general((put(CARD),), {"aggro", "fast"})
    renamed = rename_opponent_tag_in_rule(rule, "aggro", "fast")
    assert renamed.condition == Condition(opponent_tags=frozenset({"fast"}))


def test_opponent_rename_keeps_and_moves_listed_heroes() -> None:
    kano = CardKey("Kano")
    rule = Rule(
        id=RULE_ID,
        scope=GENERAL,
        condition=Condition(
            opponent_tags=frozenset({"aggro"}),
            heroes=frozenset({kano, CardKey("@tag:aggro"), CardKey("@tag:other")}),
        ),
        lines=(put(CARD),),
        priority=0,
    )

    renamed = rename_opponent_tag_in_rule(rule, "aggro", "fast")

    assert renamed.condition == Condition(
        opponent_tags=frozenset({"fast"}),
        heroes=frozenset({kano, CardKey("@tag:fast"), CardKey("@tag:other")}),
    )
    listed_only = rule.replace(
        condition=Condition(heroes=frozenset({kano, CardKey("@tag:aggro")}))
    )
    moved = rename_opponent_tag_in_rule(listed_only, "aggro", "fast")
    assert moved.condition == Condition(heroes=frozenset({kano, CardKey("@tag:fast")}))
    assert rename_opponent_tag_in_rule(listed_only, "other", "x") is listed_only
