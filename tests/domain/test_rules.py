"""Tests for the rule model and its stored JSON form."""

import json
import uuid
from typing import TYPE_CHECKING, Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from fab_sideboard_companion.domain.cards import SUPERTYPES, CardKey
from fab_sideboard_companion.domain.enums import EquipZone, Pitch
from fab_sideboard_companion.domain.hero_slots import HAND_SLOTS
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    MAX_COUNT,
    MAX_HAND_ITEMS,
    MAX_NAME_LENGTH,
    MAX_PRIORITY,
    MIN_PRIORITY,
    RULE_JSON_VERSION,
    Action,
    AddCut,
    CardCount,
    ConcreteSwap,
    Condition,
    GeneralScope,
    HandsChange,
    HeroScope,
    ModularChange,
    Rule,
    Scope,
    TagSwap,
    ZoneChange,
    new_rule_id,
)
from fab_sideboard_companion.domain.tags import CORE

if TYPE_CHECKING:
    from collections.abc import Callable

RULE_ID = "01968a2e-4c1d-7a3b-9f00-0123456789ab"
A_RED = CardKey("Alpha", Pitch.RED)
A_WHITE = CardKey("Alpha")
B_BLUE = CardKey("Bravo", Pitch.BLUE)
HELM = CardKey("Helm of Isen's Peak")
DAGGER = CardKey("Kunai of Retribution")
BOW = CardKey("Death Dealer")
QUIVER = CardKey("Quiver of Abyssal Depths")
PLATING = CardKey("Adaptive Plating")
KANO = CardKey("Kano")
AGGRO = Condition(opponent_tags=frozenset({"aggro"}))
TRUE: Any = json.loads("true")  # a bool where an int belongs

ACTIONS: dict[str, Action] = {
    "concrete_swap": ConcreteSwap.of({A_RED: 2}, {B_BLUE: 2}),
    "concrete_swap_uneven": ConcreteSwap.of({A_RED: 1}, {B_BLUE: 2, A_WHITE: 1}),
    "concrete_swap_outs_only": ConcreteSwap.of(outs={A_RED: 1}),
    "tag_swap": TagSwap(cut_tag="slow", add_tag="anti-aggro", count=2),
    "tag_swap_concentrate": TagSwap(
        cut_tag="kw:go-again", add_tag=CORE, count=1, concentrate=True
    ),
    "tag_swap_same_tag": TagSwap(cut_tag="slow", add_tag="slow", count=2),
    "add": AddCut(key=A_WHITE, delta=1),
    "cut": AddCut(key=A_RED, delta=-2),
    "zone": ZoneChange(zone=EquipZone.HEAD, item=HELM),
    "zone_empty": ZoneChange(zone=EquipZone.LEGS, item=None),
    "hands_none": HandsChange(items=()),
    "hands_one": HandsChange(items=(BOW,)),
    "hands_two": HandsChange(items=(QUIVER, BOW)),
    "hands_two_copies": HandsChange(items=(DAGGER, DAGGER)),
    "modular_wear": ModularChange(item=PLATING, wear=True, count=1),
    "modular_wear_two": ModularChange(item=PLATING, wear=True, count=2),
    "modular_remove": ModularChange(item=PLATING, wear=False, count=1),
}

SCOPES: dict[str, tuple[Scope, Condition | None]] = {
    "general": (GENERAL, AGGRO),
    "hero": (HeroScope(hero=KANO), None),
}


def _rule(
    *actions: Action,
    scope: Scope = GENERAL,
    condition: Condition | None = AGGRO,
    priority: int = 0,
    name: str | None = None,
) -> Rule:
    return Rule(
        id=RULE_ID,
        name=name,
        scope=scope,
        condition=condition,
        actions=actions or (ACTIONS["add"],),
        priority=priority,
    )


def _data(rule: Rule) -> dict[str, Any]:
    return json.loads(rule.to_json())


def _load(data: object) -> Rule:
    return Rule.from_json(json.dumps(data))


@pytest.mark.parametrize("scope_name", SCOPES)
@pytest.mark.parametrize("action_name", ACTIONS)
def test_rule_json_roundtrip(action_name: str, scope_name: str) -> None:
    scope, condition = SCOPES[scope_name]
    rule = _rule(ACTIONS[action_name], scope=scope, condition=condition, priority=-3)

    text = rule.to_json()
    loaded = Rule.from_json(text)

    assert loaded == rule
    assert hash(loaded) == hash(rule)
    assert loaded.to_json() == text  # stable


def test_rule_json_roundtrip_several_actions() -> None:
    condition = Condition(
        opponent_tags=frozenset({"go-wide", "aggro"}),
        classes_talents=frozenset({"wizard", "ice"}),
    )
    rule = _rule(*ACTIONS.values(), condition=condition, priority=7, name="Big plan")

    loaded = Rule.from_json(rule.to_json().encode())

    assert loaded == rule
    assert loaded.actions == tuple(ACTIONS.values())  # order kept


def test_json_shape() -> None:
    rule = _rule(
        ConcreteSwap.of({B_BLUE: 1, A_RED: 2}, {A_WHITE: 1}),
        TagSwap(cut_tag="slow", add_tag="anti-aggro", count=2),
        AddCut(key=A_RED, delta=-1),
        ZoneChange(zone=EquipZone.CHEST, item=HELM),
        ZoneChange(zone=EquipZone.HEAD, item=None),
        HandsChange(items=(QUIVER, BOW)),
        ModularChange(item=PLATING, wear=True, count=1),
        condition=Condition(
            opponent_tags=frozenset({"z-tag", "aggro"}),
            classes_talents=frozenset({"wizard"}),
        ),
        priority=2,
        name="Arcane plan",
    )

    assert _data(rule) == {
        "version": 1,
        "id": RULE_ID,
        "name": "Arcane plan",
        "scope": {"kind": "general"},
        "condition": {
            "opponent_tags": ["aggro", "z-tag"],
            "classes_talents": ["wizard"],
        },
        "actions": [
            {
                "kind": "concrete_swap",
                "outs": [
                    {"key": {"name": "Alpha", "pitch": 1}, "count": 2},
                    {"key": {"name": "Bravo", "pitch": 3}, "count": 1},
                ],
                "ins": [{"key": {"name": "Alpha", "pitch": 0}, "count": 1}],
            },
            {
                "kind": "tag_swap",
                "cut_tag": "slow",
                "add_tag": "anti-aggro",
                "count": 2,
                "concentrate": False,
            },
            {"kind": "add_cut", "key": {"name": "Alpha", "pitch": 1}, "delta": -1},
            {
                "kind": "zone_change",
                "zone": "chest",
                "item": {"name": "Helm of Isen's Peak", "pitch": 0},
            },
            {"kind": "zone_change", "zone": "head", "item": None},
            {
                "kind": "hands_change",
                "items": [
                    {"name": "Death Dealer", "pitch": 0},
                    {"name": "Quiver of Abyssal Depths", "pitch": 0},
                ],
            },
            {
                "kind": "modular_change",
                "item": {"name": "Adaptive Plating", "pitch": 0},
                "wear": True,
                "count": 1,
            },
        ],
        "priority": 2,
    }
    assert list(_data(rule)) == [
        "version",
        "id",
        "name",
        "scope",
        "condition",
        "actions",
        "priority",
    ]


def test_hero_rule_json_shape() -> None:
    data = _data(_rule(scope=HeroScope(hero=KANO), condition=None))

    assert data["scope"] == {"kind": "hero", "hero": {"name": "Kano", "pitch": 0}}
    assert data["condition"] is None
    assert data["name"] is None


def test_version_constant() -> None:
    assert RULE_JSON_VERSION == 1
    assert _rule().version == RULE_JSON_VERSION


# --- Condition ---------------------------------------------------------------


def test_empty_condition_refused() -> None:
    with pytest.raises(ValidationError, match="opponent tag or a class/talent"):
        Condition()


def test_general_rule_needs_condition() -> None:
    with pytest.raises(ValidationError, match="general rule needs a condition"):
        _rule(condition=None)


def test_hero_rule_has_no_condition() -> None:
    with pytest.raises(ValidationError, match="hero-specific rule has no condition"):
        _rule(scope=HeroScope(hero=KANO), condition=AGGRO)


def test_condition_classes_talents_are_supertype_slugs() -> None:
    assert Condition(classes_talents=frozenset({"ice", "wizard"})).classes_talents
    for bad in ("Wizard", "class:wizard", "generic", "pit-fighter"):
        with pytest.raises(ValidationError, match="not a class or talent slug"):
            Condition(classes_talents=frozenset({bad}))


@pytest.mark.parametrize("bad", ["", "  ", " aggro", "aggro "])
def test_condition_opponent_tags_trimmed_and_non_blank(bad: str) -> None:
    with pytest.raises(ValidationError, match="tag must"):
        Condition(opponent_tags=frozenset({bad}))


def test_condition_needs_frozensets() -> None:
    with pytest.raises(ValidationError, match="frozenset of str"):
        Condition(opponent_tags=cast("Any", {"aggro"}))
    with pytest.raises(ValidationError, match="frozenset of str"):
        Condition(opponent_tags=cast("Any", frozenset({1})))


@pytest.mark.parametrize(
    ("hero_tags", "supertypes", "essence", "expected"),
    [
        ({"aggro"}, set(), set(), True),
        (set(), {"ice"}, set(), True),
        (set(), set(), {"lightning"}, True),  # Essence counts (owner decision)
        ({"aggro", "x"}, {"ice"}, set(), True),
        ({"x"}, {"wizard"}, {"earth"}, False),
        ({"Aggro"}, set(), set(), False),  # exact match, no case folding
        (set(), set(), set(), False),
    ],
)
def test_condition_matches_any_of_everything(
    hero_tags: set[str], supertypes: set[str], essence: set[str], *, expected: bool
) -> None:
    condition = Condition(
        opponent_tags=frozenset({"aggro", "go-wide"}),
        classes_talents=frozenset({"ice", "lightning"}),
    )

    matched = condition.matches(
        opponent_tags=frozenset(hero_tags),
        supertypes=frozenset(supertypes),
        essence=frozenset(essence),
    )

    assert matched is expected


# --- Scope -------------------------------------------------------------------


def test_scopes() -> None:
    assert GeneralScope() == GENERAL
    assert _rule().hero is None
    assert _rule(scope=HeroScope(hero=KANO), condition=None).hero == KANO


def test_hero_key_is_pitchless() -> None:
    with pytest.raises(ValidationError, match="pitchless"):
        HeroScope(hero=CardKey("Kano", Pitch.RED))


# --- Concrete swap -----------------------------------------------------------


def test_concrete_swap_counts() -> None:
    swap = ConcreteSwap.of({B_BLUE: 1, A_RED: 2}, {A_WHITE: 3})

    assert swap.out_counts == {A_RED: 2, B_BLUE: 1}
    assert swap.in_counts == {A_WHITE: 3}
    assert [entry.key for entry in swap.outs] == [A_RED, B_BLUE]  # sorted
    assert swap == ConcreteSwap.of({A_RED: 2, B_BLUE: 1}, {A_WHITE: 3})


def test_concrete_swap_pitch_distinct_keys() -> None:
    swap = ConcreteSwap.of({A_RED: 1}, {A_WHITE: 1})  # same name, other pitch

    assert swap.out_counts == {A_RED: 1}
    assert swap.in_counts == {A_WHITE: 1}
    assert Rule.from_json(_rule(swap).to_json()).actions == (swap,)


def test_concrete_swap_same_card_both_sides_refused() -> None:
    with pytest.raises(ValidationError, match="both cut and added"):
        ConcreteSwap.of({A_RED: 1}, {A_RED: 2})


def test_concrete_swap_both_sides_empty_refused() -> None:
    with pytest.raises(ValidationError, match="at least one card"):
        ConcreteSwap()


def test_concrete_swap_card_twice_on_one_side_refused() -> None:
    twice = (CardCount(key=A_RED, count=1), CardCount(key=A_RED, count=2))
    with pytest.raises(ValidationError, match="listed twice"):
        ConcreteSwap(outs=twice)


@pytest.mark.parametrize("count", [0, -1])
def test_concrete_swap_count_must_be_positive(count: int) -> None:
    with pytest.raises(ValidationError, match="greater than or equal to 1"):
        ConcreteSwap.of({A_RED: count})


def test_count_bounds() -> None:
    assert CardCount(key=A_RED, count=MAX_COUNT).count == MAX_COUNT
    assert TagSwap(cut_tag="a", add_tag="b", count=MAX_COUNT).count == MAX_COUNT
    with pytest.raises(ValidationError, match="less than or equal to 99"):
        CardCount(key=A_RED, count=MAX_COUNT + 1)
    with pytest.raises(ValidationError, match="less than or equal to 99"):
        TagSwap(cut_tag="a", add_tag="b", count=MAX_COUNT + 1)


def test_delta_bounds() -> None:
    assert AddCut(key=A_RED, delta=MAX_COUNT).delta == MAX_COUNT
    assert AddCut(key=A_RED, delta=-MAX_COUNT).delta == -MAX_COUNT


@pytest.mark.parametrize(
    ("delta", "message"),
    [
        (MAX_COUNT + 1, "less than or equal to 99"),
        (-MAX_COUNT - 1, "greater than or equal to -99"),
    ],
)
def test_delta_out_of_bounds_refused(delta: int, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        AddCut(key=A_RED, delta=delta)


@pytest.mark.parametrize(
    "bad_key", [("Alpha", 1), {"name": "Alpha", "pitch": 1}, "Alpha", None]
)
def test_non_card_key_refused(bad_key: object) -> None:
    key = cast("Any", bad_key)
    with pytest.raises(ValidationError, match="expected a CardKey"):
        CardCount(key=key, count=1)
    with pytest.raises(ValidationError, match="expected a CardKey"):
        AddCut(key=key, delta=1)
    with pytest.raises(ValidationError, match="expected a CardKey"):
        ModularChange(item=key, wear=True, count=1)
    with pytest.raises(ValidationError, match="expected a CardKey"):
        HandsChange(items=(key,))
    with pytest.raises(ValidationError, match="expected a CardKey"):
        HeroScope(hero=key)


def test_lists_refused_for_tuples() -> None:
    with pytest.raises(ValidationError, match="valid tuple"):
        ConcreteSwap(outs=cast("Any", [CardCount(key=A_RED, count=1)]))
    with pytest.raises(ValidationError, match="valid tuple"):
        HandsChange(items=cast("Any", [BOW]))
    with pytest.raises(ValidationError, match="valid tuple"):
        Rule(
            id=RULE_ID,
            scope=GENERAL,
            condition=AGGRO,
            actions=cast("Any", [ACTIONS["add"]]),
            priority=0,
        )


# --- Tag swap ----------------------------------------------------------------


@pytest.mark.parametrize("core", [CORE, "Core", "CORE", "cOrE"])
def test_core_cut_refused_in_any_case(core: str) -> None:
    with pytest.raises(ValidationError, match="can't be a cut tag"):
        TagSwap(cut_tag=core, add_tag="slow", count=1)


def test_core_add_allowed() -> None:
    assert TagSwap(cut_tag="slow", add_tag=CORE, count=1).add_tag == CORE


@pytest.mark.parametrize("count", [0, -2])
def test_tag_swap_count_below_one_refused(count: int) -> None:
    with pytest.raises(ValidationError, match="greater than or equal to 1"):
        TagSwap(cut_tag="slow", add_tag="fast", count=count)


def test_tag_swap_same_tag_allowed() -> None:
    # Owner: the cut picks from the match deck, the add from the sideboard.
    swap = TagSwap(cut_tag="slow", add_tag="slow", count=2)

    assert swap.cut_tag == swap.add_tag == "slow"


def test_tag_swap_tags_differ_by_case() -> None:
    swap = TagSwap(cut_tag="slow", add_tag="Slow", count=1)  # exact: two tags

    assert swap.cut_tag != swap.add_tag


@pytest.mark.parametrize("bad", ["", "   ", " slow", "slow\n"])
@pytest.mark.parametrize("side", ["cut_tag", "add_tag"])
def test_tag_swap_blank_or_untrimmed_tags_refused(side: str, bad: str) -> None:
    tags = {"cut_tag": "slow", "add_tag": "fast", side: bad}
    with pytest.raises(ValidationError, match="tag must"):
        TagSwap(cut_tag=tags["cut_tag"], add_tag=tags["add_tag"], count=1)


def test_tag_swap_strict_types() -> None:
    with pytest.raises(ValidationError, match="valid integer"):
        TagSwap(cut_tag="slow", add_tag="fast", count=TRUE)
    with pytest.raises(ValidationError, match="valid boolean"):
        TagSwap(cut_tag="slow", add_tag="fast", count=1, concentrate=cast("Any", 1))


# --- Add/cut -----------------------------------------------------------------


def test_zero_delta_refused() -> None:
    with pytest.raises(ValidationError, match="must not be 0"):
        AddCut(key=A_RED, delta=0)


def test_add_cut_pitch_distinct_keys() -> None:
    assert AddCut(key=A_RED, delta=1) != AddCut(key=A_WHITE, delta=1)


# --- Loadout changes ---------------------------------------------------------


def test_zone_change_every_zone_and_empty() -> None:
    for zone in EquipZone:
        assert ZoneChange(zone=zone, item=HELM).zone is zone
        assert ZoneChange(zone=zone, item=None).item is None


def test_zone_change_needs_an_equip_zone() -> None:
    for bad in ("head", "hands", "modular"):
        with pytest.raises(ValidationError, match="instance of EquipZone"):
            ZoneChange(zone=cast("Any", bad), item=HELM)


def test_zone_change_item_is_required() -> None:
    data = _data(_rule(ACTIONS["zone_empty"]))
    del data["actions"][0]["item"]
    with pytest.raises(ValidationError, match="Field required"):
        _load(data)


def test_hands_change_is_sorted_and_keeps_copies() -> None:
    assert HandsChange(items=(QUIVER, BOW)).items == (BOW, QUIVER)
    assert HandsChange(items=(QUIVER, BOW)) == HandsChange(items=(BOW, QUIVER))
    assert HandsChange(items=(DAGGER, DAGGER)).items == (DAGGER, DAGGER)
    assert HandsChange(items=()).items == ()


def test_hands_change_at_most_two_items() -> None:
    with pytest.raises(ValidationError, match="at most 2 items"):
        HandsChange(items=(BOW, QUIVER, DAGGER))


def test_hands_change_items_required() -> None:
    data = _data(_rule(ACTIONS["hands_none"]))
    assert data["actions"][0] == {"kind": "hands_change", "items": []}
    del data["actions"][0]["items"]
    with pytest.raises(ValidationError, match="Field required"):
        _load(data)


def test_modular_change_wear_and_remove() -> None:
    assert ModularChange(item=PLATING, wear=True, count=2).count == 2
    assert ModularChange(item=PLATING, wear=True, count=1).wear
    assert not ModularChange(item=PLATING, wear=False, count=1).wear
    with pytest.raises(ValidationError, match="valid boolean"):
        ModularChange(item=PLATING, wear=cast("Any", 1), count=1)
    for field in ("wear", "count"):
        data = _data(_rule(ACTIONS["modular_wear"]))
        del data["actions"][0][field]
        with pytest.raises(ValidationError, match="Field required"):
            _load(data)


@pytest.mark.parametrize("count", [0, -1, MAX_COUNT + 1, True])
def test_modular_change_count_bounds(count: int) -> None:
    with pytest.raises(ValidationError):
        ModularChange(item=PLATING, wear=False, count=count)
    assert ModularChange(item=PLATING, wear=False, count=MAX_COUNT).count == MAX_COUNT


# --- Rule --------------------------------------------------------------------


def test_actions_must_not_be_empty() -> None:
    with pytest.raises(ValidationError, match="at least 1 item"):
        Rule(id=RULE_ID, scope=GENERAL, condition=AGGRO, actions=(), priority=0)


def test_priority_is_a_strict_int() -> None:
    with pytest.raises(ValidationError, match="valid integer"):
        _rule(priority=cast("Any", 1.0))
    with pytest.raises(ValidationError, match="valid integer"):
        _rule(priority=TRUE)


def test_priority_bounds() -> None:
    assert MIN_PRIORITY == -(2**63)
    assert MAX_PRIORITY == 2**63 - 1
    for priority in (MIN_PRIORITY, MAX_PRIORITY):
        rule = _rule(priority=priority)
        assert Rule.from_json(rule.to_json()).priority == priority
    with pytest.raises(ValidationError, match="less than or equal to"):
        _rule(priority=MAX_PRIORITY + 1)
    with pytest.raises(ValidationError, match="greater than or equal to"):
        _rule(priority=MIN_PRIORITY - 1)


def test_name_optional_and_kept() -> None:
    assert _rule().name is None
    longest = "x" * MAX_NAME_LENGTH
    assert _rule(name=longest).name == longest
    assert _rule(name="Vs. arcane").name == "Vs. arcane"


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        ("", "blank"),
        ("   ", "blank"),
        (" plan", "trimmed"),
        ("plan\t", "trimmed"),
        ("x" * (MAX_NAME_LENGTH + 1), "at most 60 characters"),
    ],
)
def test_bad_name_refused(bad: str, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        _rule(name=bad)


@pytest.mark.parametrize("control", ["\n", "\r", "\t", "\x00", "\x1b", "\x7f", "\x85"])
def test_name_control_characters_refused(control: str) -> None:
    with pytest.raises(ValidationError, match="control characters"):
        _rule(name=f"Vs.{control}arcane")


def test_name_other_unicode_allowed() -> None:
    assert _rule(name="Gegen Ü-Helden, 2. Zug").name == "Gegen Ü-Helden, 2. Zug"


def test_max_hand_items_is_the_hand_slot_count() -> None:
    assert MAX_HAND_ITEMS == HAND_SLOTS == 2


def test_new_rule_id() -> None:
    first, second = new_rule_id(), new_rule_id()

    assert first != second
    assert uuid.UUID(first).version == 7
    assert str(uuid.UUID(first)) == first
    assert _rule().replace(id=first).id == first


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "not-a-uuid",
        RULE_ID.upper(),
        RULE_ID.replace("-", ""),
        "{" + RULE_ID + "}",
        "01ARZ3NDEKTSV4RRFFQ69G5FAV",
    ],
)
def test_rule_id_must_be_canonical_uuid(bad: str) -> None:
    with pytest.raises(ValidationError, match="lowercase hyphenated UUID"):
        Rule(
            id=bad,
            scope=GENERAL,
            condition=AGGRO,
            actions=(ACTIONS["add"],),
            priority=0,
        )


def test_rule_is_immutable() -> None:
    rule = _rule()
    field = "priority"
    with pytest.raises(ValidationError, match="frozen"):
        setattr(rule, field, 1)


def test_replace_returns_a_validated_copy() -> None:
    rule = _rule(name="Plan")

    renamed = rule.replace(name="Other", priority=5)

    assert (renamed.name, renamed.priority) == ("Other", 5)
    assert renamed.actions == rule.actions
    assert rule.name == "Plan"  # unchanged
    assert rule.replace() == rule


@pytest.mark.parametrize(
    "changes",
    [
        {"condition": None},  # a general rule needs one
        {"scope": HeroScope(hero=KANO)},  # a hero rule has none
        {"name": " padded"},
        {"actions": ()},
        {"priority": MAX_PRIORITY + 1},
        {"note": "x"},  # unknown field
    ],
)
def test_replace_validates(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _rule().replace(**changes)


def test_nested_instances_are_revalidated() -> None:
    # model_copy(update=...) skips validation; the rule re-checks the copy.
    zero = TagSwap(cut_tag="slow", add_tag="fast", count=1).model_copy(
        update={"count": 0}
    )
    core_cut = TagSwap(cut_tag="slow", add_tag="fast", count=1).model_copy(
        update={"cut_tag": CORE}
    )
    red_hero = HeroScope(hero=KANO).model_copy(
        update={"hero": CardKey("Kano", Pitch.RED)}
    )

    with pytest.raises(ValidationError, match="greater than or equal to 1"):
        _rule(zero)
    with pytest.raises(ValidationError, match="can't be a cut tag"):
        _rule().replace(actions=(core_cut,))
    with pytest.raises(ValidationError, match="pitchless"):
        _rule(scope=red_hero, condition=None)
    with pytest.raises(ValidationError, match="at most 2 items"):
        _rule(HandsChange(items=()).model_copy(update={"items": (BOW, BOW, BOW)}))


def test_revalidated_rule_equals_original() -> None:
    rule = _rule(*ACTIONS.values(), name="Plan")

    assert rule.replace() == rule
    assert Rule(**{name: getattr(rule, name) for name in Rule.model_fields}) == rule


# --- Loading malformed JSON --------------------------------------------------


def _hero_data() -> dict[str, Any]:
    return _data(_rule(scope=HeroScope(hero=KANO), condition=None))


def _add_note(data: dict[str, Any]) -> None:
    data["note"] = "x"


def _add_action_field(data: dict[str, Any]) -> None:
    data["actions"][0]["extra"] = 1


def _add_card_key_field(data: dict[str, Any]) -> None:
    data["scope"]["hero"]["set"] = "WTR"


def _unknown_action_kind(data: dict[str, Any]) -> None:
    data["actions"][0]["kind"] = "loadout_change"


def _missing_action_kind(data: dict[str, Any]) -> None:
    del data["actions"][0]["kind"]


def _unknown_scope_kind(data: dict[str, Any]) -> None:
    data["scope"]["kind"] = "class"


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        pytest.param(_add_note, "Extra inputs", id="unknown-top-level-field"),
        pytest.param(_add_action_field, "Extra inputs", id="unknown-action-field"),
        pytest.param(_add_card_key_field, "Extra inputs", id="unknown-card-key-field"),
        pytest.param(
            _unknown_action_kind,
            "does not match any of the expected",
            id="unknown-action-kind",
        ),
        pytest.param(
            _missing_action_kind, "Unable to extract tag", id="missing-action-kind"
        ),
        pytest.param(
            _unknown_scope_kind,
            "does not match any of the expected",
            id="unknown-scope-kind",
        ),
    ],
)
def test_malformed_structure_fails(
    mutate: Callable[[dict[str, Any]], None], message: str
) -> None:
    data = _hero_data()
    mutate(data)
    with pytest.raises(ValidationError, match=message):
        _load(data)


def test_missing_version_fails() -> None:
    data = _hero_data()
    del data["version"]
    with pytest.raises(ValidationError, match="no 'version'"):
        _load(data)


@pytest.mark.parametrize("version", [0, 2, True, "1"])
def test_other_version_fails(version: object) -> None:
    with pytest.raises(ValidationError, match="version"):
        _load(_hero_data() | {"version": version})


@pytest.mark.parametrize("field", ["id", "scope", "actions", "priority"])
def test_missing_required_field_fails(field: str) -> None:
    data = _hero_data()
    del data[field]
    with pytest.raises(ValidationError, match="Field required"):
        _load(data)


def test_fields_with_defaults_may_be_left_out() -> None:
    rule = _rule(ACTIONS["tag_swap"], scope=HeroScope(hero=KANO), condition=None)
    data = _data(rule)
    del data["name"], data["condition"], data["actions"][0]["concentrate"]

    assert _load(data) == rule


def test_missing_pitch_fails() -> None:
    data = _hero_data()
    del data["actions"][0]["key"]["pitch"]
    with pytest.raises(ValidationError, match="Field required"):
        _load(data)


@pytest.mark.parametrize("pitch", [True, 1.0, "1", 5, -1, None])
def test_bad_pitch_fails(pitch: object) -> None:
    data = _hero_data()
    data["actions"][0]["key"]["pitch"] = pitch
    with pytest.raises(ValidationError, match="pitch"):
        _load(data)


@pytest.mark.parametrize("delta", [True, 1.0, "1", 0, None, 100])
def test_bad_delta_fails(delta: object) -> None:
    data = _hero_data()
    data["actions"][0]["delta"] = delta
    with pytest.raises(ValidationError, match="delta"):
        _load(data)


def test_card_key_not_an_object_fails() -> None:
    data = _hero_data()
    data["actions"][0]["key"] = ["Alpha", 1]
    with pytest.raises(ValidationError, match="key"):
        _load(data)


def test_duplicate_set_entry_fails() -> None:
    data = _data(_rule())
    data["condition"]["opponent_tags"] = ["aggro", "aggro"]
    with pytest.raises(ValidationError, match="duplicate entries"):
        _load(data)


def test_set_not_a_list_fails() -> None:
    data = _data(_rule())
    data["condition"]["opponent_tags"] = "aggro"
    with pytest.raises(ValidationError, match="list of strings"):
        _load(data)


def test_general_rule_without_condition_fails_to_load() -> None:
    data = _data(_rule()) | {"condition": None}
    with pytest.raises(ValidationError, match="needs a condition"):
        _load(data)


def test_core_cut_fails_to_load() -> None:
    data = _data(_rule(ACTIONS["tag_swap"]))
    data["actions"][0]["cut_tag"] = "Core"
    with pytest.raises(ValidationError, match="can't be a cut tag"):
        _load(data)


def test_order_does_not_matter_on_load() -> None:
    rule = _rule(
        ConcreteSwap.of({A_RED: 1, B_BLUE: 1}, {A_WHITE: 1}),
        HandsChange(items=(BOW, QUIVER)),
        condition=Condition(opponent_tags=frozenset({"a", "b"})),
    )
    data = _data(rule)
    data["condition"]["opponent_tags"].reverse()
    data["actions"][0]["outs"].reverse()
    data["actions"][1]["items"].reverse()

    assert _load(data) == rule


# --- Property ----------------------------------------------------------------

_names = st.sampled_from(["Alpha", "Bravo", "Snatch", "Sink Below", "Ira's Ü"])
_keys = st.builds(CardKey, _names, st.sampled_from(list(Pitch)))
_tags = st.text(min_size=1, max_size=12).map(str.strip).filter(bool)
_counts = st.integers(min_value=1, max_value=MAX_COUNT)
_rule_names = (
    st.text(
        # Cs too: lone surrogates can't be typed in the UI or encoded as UTF-8.
        st.characters(exclude_categories=("Cc", "Cs")),
        min_size=1,
        max_size=MAX_NAME_LENGTH,
    )
    .map(str.strip)
    .filter(bool)
)


@st.composite
def _swaps(draw: st.DrawFn) -> ConcreteSwap:
    keys = draw(st.lists(_keys, min_size=1, max_size=6, unique=True))
    split = draw(st.integers(min_value=0, max_value=len(keys)))
    outs = {key: draw(_counts) for key in keys[:split]}
    ins = {key: draw(_counts) for key in keys[split:]}
    return ConcreteSwap.of(outs, ins)


_actions: st.SearchStrategy[Action] = st.one_of(
    _swaps(),
    st.builds(
        TagSwap,
        cut_tag=_tags.filter(lambda t: t.casefold() != CORE),
        add_tag=_tags,
        count=_counts,
        concentrate=st.booleans(),
    ),
    st.builds(
        AddCut,
        key=_keys,
        delta=st.integers(min_value=-MAX_COUNT, max_value=MAX_COUNT).filter(bool),
    ),
    st.builds(ZoneChange, zone=st.sampled_from(EquipZone), item=st.none() | _keys),
    st.builds(HandsChange, items=st.lists(_keys, max_size=2).map(tuple)),
    st.builds(ModularChange, item=_keys, wear=st.booleans(), count=_counts),
)


@st.composite
def _rules(draw: st.DrawFn) -> Rule:
    hero = draw(st.booleans())
    tags = draw(st.frozensets(_tags, max_size=3))
    supertypes = draw(st.frozensets(st.sampled_from(sorted(SUPERTYPES)), max_size=3))
    if not hero and not tags and not supertypes:
        tags = frozenset({"aggro"})
    return Rule(
        id=str(uuid.UUID(int=draw(st.integers(min_value=0, max_value=2**128 - 1)))),
        name=draw(st.none() | _rule_names),
        scope=HeroScope(hero=CardKey(draw(_names))) if hero else GENERAL,
        condition=None
        if hero
        else Condition(opponent_tags=tags, classes_talents=supertypes),
        actions=tuple(draw(st.lists(_actions, min_size=1, max_size=4))),
        priority=draw(st.integers(min_value=MIN_PRIORITY, max_value=MAX_PRIORITY)),
    )


@given(_rules())
def test_rule_json_roundtrip_property(rule: Rule) -> None:
    text = rule.to_json()
    loaded = Rule.from_json(text)

    assert loaded == rule
    assert loaded.to_json() == text
