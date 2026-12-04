"""Tests for matchup targets: classes, talents and opponent tags (#134)."""

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.rules import AddCut, HeroScope, Rule
from fab_sideboard_companion.domain.targets import (
    Target,
    TargetKind,
    covers,
    opponent_tag_vocabulary,
    parse_target,
)

WIZARD = Target(TargetKind.CLASS, "wizard")
LIGHTNING = Target(TargetKind.TALENT, "lightning")
AGGRO = Target(TargetKind.TAG, "Aggro")
NONE: frozenset[str] = frozenset()


@pytest.mark.parametrize(
    ("target", "name", "label"),
    [
        (WIZARD, "@class:wizard", "Wizard (class)"),
        (LIGHTNING, "@talent:lightning", "Lightning (talent)"),
        (AGGRO, "@tag:Aggro", "Aggro (tag)"),
        (Target(TargetKind.TAG, "go: wide"), "@tag:go: wide", "go: wide (tag)"),
    ],
)
def test_target_names_round_trip(target: Target, name: str, label: str) -> None:
    assert target.name == name
    assert parse_target(name) == target
    assert str(CardKey(name)) == label


@pytest.mark.parametrize(
    "name", ["Kano", "@", "@tag:", "@tag: x", "@color:red", "@wizard", "a@tag:x"]
)
def test_other_names_are_no_target(name: str) -> None:
    assert parse_target(name) is None
    assert str(CardKey(name)) == name


@pytest.mark.parametrize("value", ["", " x", "x "])
def test_target_value_is_trimmed(value: str) -> None:
    with pytest.raises(ValueError, match="outer whitespace"):
        Target(TargetKind.TAG, value)


def test_covers_classes_essence_and_tags() -> None:
    wizard = frozenset({"wizard"})
    lightning = frozenset({"lightning"})
    aggro = frozenset({"Aggro"})
    assert covers(WIZARD, supertypes=wizard, essence=NONE, opponent_tags=NONE)
    assert covers(LIGHTNING, supertypes=NONE, essence=lightning, opponent_tags=NONE)
    assert not covers(WIZARD, supertypes=NONE, essence=NONE, opponent_tags=wizard)
    assert covers(AGGRO, supertypes=NONE, essence=NONE, opponent_tags=aggro)
    assert not covers(
        AGGRO, supertypes=NONE, essence=NONE, opponent_tags=frozenset({"aggro"})
    )


def test_vocabulary_includes_tags_without_heroes() -> None:
    found = opponent_tag_vocabulary(
        ["tagged"], ["@tag:Aggro", "@class:wizard", "Kano"], ["ruled"]
    )
    assert found == {"tagged", "Aggro", "ruled"}


def test_plan_and_rule_scope_take_a_target() -> None:
    key = CardKey(AGGRO.name)
    assert str(PlanKey(key)) == "Aggro (tag)"
    assert str(PlanKey(CardKey("Aggro"))) != str(PlanKey(key))
    assert Matchup(hero=key).hero == key
    rule = Rule(
        id="00000000-0000-4000-8000-000000000001",
        scope=HeroScope(hero=key),
        actions=(AddCut(key=CardKey("A"), delta=1),),
        priority=0,
    )
    assert Rule.from_json(rule.to_json()) == rule
