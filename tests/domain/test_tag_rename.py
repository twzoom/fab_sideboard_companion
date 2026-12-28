"""Tests for renaming a tag inside rules (``domain/tag_rename.py``)."""

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    Condition,
    Line,
    Rule,
)
from fab_sideboard_companion.domain.tag_rename import (
    names_card_tag,
    rename_card_tag_in_rule,
    rename_opponent_tag_in_rule,
)
from tests.factories import cut_tag, put, put_tag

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


def test_card_tag_rename_in_lines() -> None:
    lines = (cut_tag("slow", 2, concentrate=True), put_tag("slow", 1), put(CARD))
    rule = general(lines, {"slow"})
    renamed = rename_card_tag_in_rule(rule, "slow", "late")
    # The opponent tag of the same name is another vocabulary.
    assert renamed == general(
        (cut_tag("late", 2, concentrate=True), put_tag("late", 1), put(CARD)), {"slow"}
    )
    assert names_card_tag(renamed, "late")
    assert not names_card_tag(renamed, "slow")
    assert rename_card_tag_in_rule(rule, "Slow", "x") is rule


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
