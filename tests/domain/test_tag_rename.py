"""Tests for renaming a tag inside rules (``domain/tag_rename.py``)."""

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    AddCut,
    Condition,
    HeroScope,
    Rule,
    TagSwap,
)
from fab_sideboard_companion.domain.tag_rename import (
    rename_opponent_tag_in_rule,
    rename_role_tag_in_rule,
)

RULE_ID = "01968a2e-4c1d-7a3b-9f00-0123456789aa"
CARD = CardKey("Alpha")


def general(actions: tuple[TagSwap | AddCut, ...], tags: set[str]) -> Rule:
    return Rule(
        id=RULE_ID,
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset(tags)),
        actions=actions,
        priority=0,
    )


def test_role_rename_in_tag_swaps() -> None:
    swap = TagSwap(cut_tag="slow", add_tag="slow", count=2, concentrate=True)
    other = TagSwap(cut_tag="kw:ward", add_tag="fast", count=1)
    rule = general((swap, other, AddCut(key=CARD, delta=1)), {"aggro"})
    renamed = rename_role_tag_in_rule(rule, "slow", "sluggish")
    assert renamed.actions == (
        TagSwap(cut_tag="sluggish", add_tag="sluggish", count=2, concentrate=True),
        other,
        AddCut(key=CARD, delta=1),
    )
    assert renamed.id == rule.id
    assert renamed.condition == rule.condition


def test_role_rename_leaves_other_rules() -> None:
    rule = general((TagSwap(cut_tag="kw:ward", add_tag="fast", count=1),), {"slow"})
    assert rename_role_tag_in_rule(rule, "slow", "x") is rule
    hero = Rule(
        id=RULE_ID,
        scope=HeroScope(hero=CardKey("Kano")),
        actions=(AddCut(key=CARD, delta=1),),
        priority=0,
    )
    assert rename_role_tag_in_rule(hero, "slow", "x") is hero


def test_opponent_rename_in_condition() -> None:
    rule = general((AddCut(key=CARD, delta=1),), {"aggro", "arcane"})
    renamed = rename_opponent_tag_in_rule(rule, "aggro", "fast")
    assert renamed.condition == Condition(opponent_tags=frozenset({"fast", "arcane"}))
    assert rename_opponent_tag_in_rule(rule, "nope", "x") is rule


def test_opponent_rename_merges_into_existing_entry() -> None:
    rule = general((AddCut(key=CARD, delta=1),), {"aggro", "fast"})
    renamed = rename_opponent_tag_in_rule(rule, "aggro", "fast")
    assert renamed.condition == Condition(opponent_tags=frozenset({"fast"}))
