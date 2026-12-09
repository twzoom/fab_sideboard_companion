"""Tests for the matchup model and the stacking ``RulePair``."""

import uuid
from typing import Any

import pytest
from pydantic import ValidationError

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch, PlanKind, TurnOrder
from fab_sideboard_companion.domain.flags import fingerprint_of
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    Condition,
    HeroScope,
    Rule,
    RulePair,
    Scope,
    new_rule_id,
)
from tests.factories import put

KANO = CardKey("Kano")
DORI = CardKey("Dori")
CARD = CardKey("Some Card", Pitch.RED)
FP = fingerprint_of("code", 1)


def _rule(scope: Scope, priority: int = 0, rule_id: str | None = None) -> Rule:
    return Rule(
        id=rule_id or new_rule_id(),
        scope=scope,
        condition=Condition(opponent_tags=frozenset({"aggro"}))
        if scope == GENERAL
        else None,
        lines=(put(CARD),),
        priority=priority,
    )


def _id(n: int) -> str:
    return str(uuid.UUID(int=n))


@pytest.mark.parametrize("default", list(TurnOrder))
@pytest.mark.parametrize("own", [None, *TurnOrder])
def test_effective_turn_order_falls_back_to_deck_default(
    own: TurnOrder | None, default: TurnOrder
) -> None:
    matchup = Matchup(hero=KANO, turn_order=own)
    assert matchup.effective_turn_order(default) is (own or default)


def test_defaults() -> None:
    matchup = Matchup(hero=KANO)
    assert matchup.disabled_rule_ids == frozenset()
    assert matchup.turn_order is None
    assert matchup.note == ""
    assert matchup.fat_deck is False
    assert matchup.acknowledged_fingerprints == frozenset()
    assert Matchup(hero=KANO) == matchup
    assert hash(Matchup(hero=KANO)) == hash(matchup)


@pytest.mark.parametrize(
    "bad",
    [
        {"hero": CardKey("Kano", Pitch.RED)},
        {"hero": ("Kano", 0)},
        {"disabled_rule_ids": frozenset({"nope"})},
        {"disabled_rule_ids": frozenset({_id(0xAB).upper()})},
        {"disabled_rule_ids": {_id(1)}},
        {"disabled_rule_ids": [_id(1)]},
        {"disabled_rule_ids": frozenset({1})},
        {"acknowledged_fingerprints": frozenset({"abc"})},
        {"acknowledged_fingerprints": frozenset({FP.upper()})},
        {"acknowledged_fingerprints": frozenset({"g" * 64})},
        {"acknowledged_fingerprints": frozenset({FP + "0"})},
        {"acknowledged_fingerprints": [FP]},
        {"turn_order": "first"},
        {"note": None},
        {"note": 1},
        {"note": b"x"},
        {"fat_deck": 1},
        {"fat_deck": "yes"},
        {"unknown": 1},
    ],
)
def test_invalid_values_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Matchup.model_validate({"hero": KANO, **bad})


def test_valid_sets_accepted() -> None:
    matchup = Matchup(
        hero=KANO,
        disabled_rule_ids=frozenset({_id(1), _id(2)}),
        acknowledged_fingerprints=frozenset({FP}),
        fat_deck=True,
        turn_order=TurnOrder.SECOND,
    )
    assert matchup.disabled_rule_ids == {_id(1), _id(2)}
    assert matchup.acknowledged_fingerprints == {FP}


@pytest.mark.parametrize(
    "note",
    ["", "  ", "\n", " x ", "one\ntwo\n", "a\r\nb\tc\x00", "é" * 5000],
)
def test_note_is_kept_as_typed(note: str) -> None:
    assert Matchup(hero=KANO, note=note).note == note
    assert Matchup(hero=KANO).note == ""


def test_replace_revalidates() -> None:
    matchup = Matchup(hero=KANO, note="a")
    changed = matchup.replace(note="b", fat_deck=True)
    assert (changed.note, changed.fat_deck) == ("b", True)
    assert matchup.note == "a"
    assert changed.hero == KANO
    with pytest.raises(ValidationError):
        matchup.replace(hero=CardKey("Kano", Pitch.BLUE))
    with pytest.raises(ValidationError):
        matchup.replace(disabled_rule_ids=frozenset({"x"}))
    with pytest.raises(ValidationError):
        matchup.replace(nope=1)


def test_hero_rules_filters_and_orders() -> None:
    a = _rule(HeroScope(hero=KANO), 5, _id(3))
    b = _rule(HeroScope(hero=KANO), 1, _id(9))
    c = _rule(HeroScope(hero=KANO), 1, _id(2))
    other = _rule(HeroScope(hero=DORI), 0)
    general = _rule(GENERAL, 0)
    matchup = Matchup(hero=KANO)
    assert matchup.hero_rules([a, other, b, general, c]) == [c, b, a]
    assert Matchup(hero=DORI).hero_rules([a, other, general]) == [other]
    assert matchup.hero_rules([]) == []


def test_is_enabled() -> None:
    rule = _rule(GENERAL)
    assert Matchup(hero=KANO).is_enabled(rule)
    off = Matchup(hero=KANO, disabled_rule_ids=frozenset({rule.id}))
    assert not off.is_enabled(rule)


def test_rule_pair_is_unordered() -> None:
    a, b = _id(1), _id(2)
    assert RulePair.of(a, b) == RulePair.of(b, a) == RulePair(first=b, second=a)
    assert hash(RulePair.of(a, b)) == hash(RulePair.of(b, a))
    assert len({RulePair.of(a, b), RulePair.of(b, a)}) == 1
    assert RulePair.of(b, a).first == a
    assert RulePair.of(a, b) != RulePair.of(a, _id(3))


@pytest.mark.parametrize(
    ("a", "b"),
    [(_id(1), _id(1)), (_id(1), "nope"), ("x", _id(1)), (_id(1), _id(0xAB).upper())],
)
def test_rule_pair_refuses_invalid(a: str, b: str) -> None:
    with pytest.raises(ValidationError):
        RulePair.of(a, b)


def test_rule_pair_refuses_wrong_types() -> None:
    with pytest.raises(ValidationError):
        RulePair.model_validate({"first": _id(1), "second": 2})


def test_rule_pair_is_frozen_and_strict() -> None:
    pair = RulePair.of(_id(1), _id(2))
    with pytest.raises(ValidationError):
        pair.first = _id(3)
    with pytest.raises(ValidationError):
        RulePair.model_validate({"first": _id(1), "second": _id(2), "extra": 1})
    assert RulePair.model_validate(pair) == pair
    with pytest.raises(ValidationError):
        RulePair.model_validate([_id(1), _id(2)])


def test_hero_rules_keep_disabled_rules() -> None:
    rule = _rule(HeroScope(hero=KANO))
    matchup = Matchup(hero=KANO, disabled_rule_ids=frozenset({rule.id}))
    assert matchup.hero_rules([rule]) == [rule]
    assert not matchup.is_enabled(rule)


def test_turn_order_precedence() -> None:
    unset = Matchup(hero=KANO)
    own = Matchup(hero=KANO, turn_order=TurnOrder.SECOND)
    first, second = TurnOrder.FIRST, TurnOrder.SECOND
    assert unset.effective_turn_order(second, first) is first
    assert unset.effective_turn_order(second, None) is second
    assert own.effective_turn_order(first, first) is second


@pytest.mark.parametrize(
    ("kind", "name"),
    [
        (PlanKind.CUSTOM, ""),
        (PlanKind.CUSTOM, " padded"),
        (PlanKind.CUSTOM, "x" * 41),
        (PlanKind.CUSTOM, "going FIRST"),
        (PlanKind.CUSTOM, "Matchup"),
        (PlanKind.FIRST, "named"),
        (PlanKind.PLAIN, "named"),
    ],
)
def test_plan_key_refuses_bad_names(kind: PlanKind, name: str) -> None:
    with pytest.raises(ValueError, match=r"."):
        PlanKey(CardKey("Kano"), kind, name)


def test_plan_key_order_and_display() -> None:
    hero = CardKey("Kano")
    plans = [
        PlanKey(hero, PlanKind.CUSTOM, "zeal"),
        PlanKey(hero, PlanKind.SECOND),
        PlanKey(hero, PlanKind.CUSTOM, "Aggro"),
        PlanKey(hero),
        PlanKey(hero, PlanKind.FIRST),
    ]
    assert [p.display("Kano") for p in sorted(plans)] == [
        "Kano",
        "Kano — Going first",
        "Kano — Going second",
        "Kano — Aggro",
        "Kano — zeal",
    ]
    assert str(PlanKey(hero)) == "Kano"
    assert PlanKey(hero, PlanKind.CUSTOM, "ZEAL").slot == plans[0].slot


@pytest.mark.parametrize("kind", [PlanKind.FIRST, PlanKind.SECOND])
def test_builtin_preference(kind: PlanKind) -> None:
    hero = CardKey("Kano")
    with pytest.raises(ValueError, match="turn order"):
        Matchup(hero=hero, kind=kind, turn_order=TurnOrder.FIRST)
    built_in = Matchup(hero=hero, kind=kind)
    custom = Matchup(hero=hero, kind=PlanKind.CUSTOM, variant_name="x")
    first, second = TurnOrder.FIRST, TurnOrder.SECOND
    assert built_in.effective_turn_order(first, first, second) is second
    assert built_in.effective_turn_order(first, second, None) is second
    assert built_in.effective_turn_order(second, None, None) is second
    assert custom.effective_turn_order(first, None, second) is first


def test_no_preference_is_a_choice_that_variants_inherit() -> None:
    none, first = TurnOrder.NO_PREFERENCE, TurnOrder.FIRST
    own = Matchup(hero=KANO, turn_order=none)
    assert own.effective_turn_order(first, first) is none
    variant = Matchup(hero=KANO, kind=PlanKind.SECOND)
    assert variant.effective_turn_order(first, first, none) is none
