"""Tests for the rule model and its stored JSON form."""

import json
import uuid
from typing import TYPE_CHECKING, Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from fab_sideboard_companion.domain import rules as rules_module
from fab_sideboard_companion.domain.cards import SUPERTYPES, CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    MAX_COUNT,
    MAX_NAME_LENGTH,
    MAX_PRIORITY,
    MIN_PRIORITY,
    RULE_JSON_VERSION,
    CardTarget,
    Condition,
    GeneralScope,
    HeroScope,
    Line,
    Rule,
    Scope,
    Side,
    TagTarget,
    new_rule_id,
    shared_swap_line,
)
from fab_sideboard_companion.domain.tags import CORE

if TYPE_CHECKING:
    from collections.abc import Callable

RULE_ID = "01968a2e-4c1d-7a3b-9f00-0123456789ab"
A_RED = CardKey("Alpha", Pitch.RED)
A_WHITE = CardKey("Alpha")
B_BLUE = CardKey("Bravo", Pitch.BLUE)
HELM = CardKey("Helm of Isen's Peak")
BOW = CardKey("Death Dealer")
DAGGER = CardKey("Kunai of Retribution")
PLATING = CardKey("Adaptive Plating")
KANO = CardKey("Kano")
AGGRO = Condition(opponent_tags=frozenset({"aggro"}))
TRUE: Any = json.loads("true")  # a bool where an int belongs

LINES: dict[str, Line] = {
    "remove_card": Line.card(Side.REMOVE, A_RED, 2),
    "add_card": Line.card(Side.ADD, B_BLUE, 2),
    "add_same_name": Line.card(Side.ADD, A_WHITE, 1),
    "remove_tag": Line.tag(Side.REMOVE, "slow", 2),
    "remove_tag_concentrate": Line.tag(Side.REMOVE, "kw:go-again", 1, concentrate=True),
    "add_tag": Line.tag(Side.ADD, "anti-aggro", 2),
    "add_core": Line.tag(Side.ADD, CORE, 1),
    "remove_weapon": Line.card(Side.REMOVE, BOW, 1),
    "add_weapon": Line.card(Side.ADD, DAGGER, 1, replaces=BOW),
    "remove_head": Line.card(Side.REMOVE, HELM, 1),
    "add_modular": Line.card(Side.ADD, PLATING, 1, replaces=HELM),
}

SCOPES: dict[str, tuple[Scope, Condition | None]] = {
    "general": (GENERAL, AGGRO),
    "hero": (HeroScope(hero=KANO), None),
}


def _rule(
    *lines: Line,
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
        lines=lines or (LINES["add_card"],),
        priority=priority,
    )


def _data(rule: Rule) -> dict[str, Any]:
    return json.loads(rule.to_json())


def _load(data: object) -> Rule:
    return Rule.from_json(json.dumps(data))


@pytest.mark.parametrize("scope_name", SCOPES)
@pytest.mark.parametrize("line_name", LINES)
def test_rule_json_roundtrip(line_name: str, scope_name: str) -> None:
    scope, condition = SCOPES[scope_name]
    line = LINES[line_name]
    lines = (line,)
    if line.replaces is not None:
        lines = (Line.card(Side.REMOVE, line.replaces, 1), line)
    rule = _rule(*lines, scope=scope, condition=condition, priority=-3)

    text = rule.to_json()
    loaded = Rule.from_json(text)

    assert loaded == rule
    assert hash(loaded) == hash(rule)
    assert loaded.to_json() == text  # stable


def _mixed_rule() -> Rule:
    condition = Condition(
        opponent_tags=frozenset({"go-wide", "aggro"}),
        classes_talents=frozenset({"wizard", "ice"}),
    )
    return _rule(
        LINES["remove_card"],
        LINES["add_card"],
        LINES["remove_tag"],
        LINES["add_core"],
        LINES["remove_weapon"],
        LINES["add_weapon"],
        LINES["remove_head"],
        LINES["add_modular"],
        condition=condition,
        priority=7,
        name="Big plan",
    )


def test_rule_json_roundtrip_mixed_lines() -> None:
    rule = _mixed_rule()

    loaded = Rule.from_json(rule.to_json().encode())

    assert loaded == rule
    assert loaded.lines == rule.lines


def test_lines_are_held_in_canonical_order() -> None:
    """Removes come first, then adds, each by target (cards, then tags)."""
    rule = _rule(
        LINES["add_tag"],
        LINES["add_card"],
        LINES["remove_tag"],
        LINES["remove_card"],
        LINES["add_same_name"],
    )

    assert rule.lines == (
        LINES["remove_card"],
        LINES["remove_tag"],
        LINES["add_same_name"],
        LINES["add_card"],
        LINES["add_tag"],
    )
    assert rule == _rule(*reversed(rule.lines))


def test_json_shape() -> None:
    rule = _rule(
        Line.card(Side.REMOVE, A_RED, 2),
        Line.tag(Side.REMOVE, "slow", 1, concentrate=True),
        Line.card(Side.ADD, B_BLUE, 1),
        Line.card(Side.REMOVE, BOW, 1),
        Line.card(Side.ADD, DAGGER, 1, replaces=BOW),
        condition=Condition(
            opponent_tags=frozenset({"z-tag", "aggro"}),
            classes_talents=frozenset({"wizard"}),
        ),
        priority=2,
        name="Arcane plan",
    )

    assert _data(rule) == {
        "version": 3,
        "id": RULE_ID,
        "name": "Arcane plan",
        "scope": {"kind": "general"},
        "condition": {
            "opponent_tags": ["aggro", "z-tag"],
            "classes_talents": ["wizard"],
            "heroes": [],
        },
        "lines": [
            {
                "side": "remove",
                "target": {"kind": "card", "key": {"name": "Alpha", "pitch": 1}},
                "count": 2,
                "replaces": None,
            },
            {
                "side": "remove",
                "target": {"kind": "card", "key": {"name": "Death Dealer", "pitch": 0}},
                "count": 1,
                "replaces": None,
            },
            {
                "side": "remove",
                "target": {"kind": "tag", "tag": "slow", "concentrate": True},
                "count": 1,
                "replaces": None,
            },
            {
                "side": "add",
                "target": {"kind": "card", "key": {"name": "Bravo", "pitch": 3}},
                "count": 1,
                "replaces": None,
            },
            {
                "side": "add",
                "target": {
                    "kind": "card",
                    "key": {"name": "Kunai of Retribution", "pitch": 0},
                },
                "count": 1,
                "replaces": {"name": "Death Dealer", "pitch": 0},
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
        "lines",
        "priority",
    ]


def test_hero_rule_json_shape() -> None:
    data = _data(_rule(scope=HeroScope(hero=KANO), condition=None))

    assert data["scope"] == {"kind": "hero", "hero": {"name": "Kano", "pitch": 0}}
    assert data["condition"] is None
    assert data["name"] is None


def test_version_constant() -> None:
    assert RULE_JSON_VERSION == 3
    assert _rule().version == RULE_JSON_VERSION


def test_old_action_types_are_gone() -> None:
    for name in (
        "ConcreteSwap",
        "TagSwap",
        "AddCut",
        "ZoneChange",
        "HandsChange",
        "ModularChange",
        "Action",
    ):
        assert not hasattr(rules_module, name), name


# --- Condition ---------------------------------------------------------------


def test_empty_condition_refused() -> None:
    with pytest.raises(ValidationError, match="opponent tag, a class/talent or a hero"):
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


def test_condition_heroes_alone_or_with_tags() -> None:
    wizard = CardKey("@class:wizard")
    alone = Condition(heroes=frozenset({KANO, wizard}))
    mixed = Condition(opponent_tags=frozenset({"aggro"}), heroes=frozenset({KANO}))

    rule = _rule(condition=alone)

    assert rule.condition == alone
    assert _data(rule)["condition"]["heroes"] == [
        {"name": "@class:wizard", "pitch": 0},
        {"name": "Kano", "pitch": 0},
    ]
    assert Rule.from_json(rule.to_json()) == rule
    assert Rule.from_json(_rule(condition=mixed).to_json()).condition == mixed


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        (CardKey("Kano", Pitch.RED), "pitchless"),
        (CardKey("@name:Fatigue"), "matchup without a hero"),
    ],
)
def test_condition_heroes_refused(bad: CardKey, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        Condition(heroes=frozenset({bad}))


def test_condition_heroes_json_refuses_duplicates_and_sets() -> None:
    data = _data(_rule(condition=Condition(heroes=frozenset({KANO}))))
    data["condition"]["heroes"] *= 2
    with pytest.raises(ValidationError, match="duplicate"):
        _load(data)
    with pytest.raises(ValidationError, match="frozenset of CardKey"):
        Condition(heroes=cast("Any", {KANO}))


def test_shared_swap_line() -> None:
    heroes = Condition(heroes=frozenset({KANO}))
    line = Line.card(Side.ADD, B_BLUE, 2)

    assert shared_swap_line(_rule(line, condition=heroes)) == line
    tag_line = Line.tag(Side.ADD, "x", 1)
    assert shared_swap_line(_rule(tag_line, condition=heroes)) is None
    assert shared_swap_line(_rule(line, LINES["remove_card"], condition=heroes)) is None
    mixed = Condition(opponent_tags=frozenset({"aggro"}), heroes=frozenset({KANO}))
    assert shared_swap_line(_rule(line, condition=mixed)) is None
    assert (
        shared_swap_line(_rule(line, scope=HeroScope(hero=KANO), condition=None))
        is None
    )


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


# --- Lines -------------------------------------------------------------------


def test_card_and_tag_line_builders() -> None:
    card = Line.card(Side.ADD, B_BLUE, 3)
    tag = Line.tag(Side.REMOVE, "slow", 2, concentrate=True)

    assert card.target == CardTarget(key=B_BLUE)
    assert card.key == B_BLUE
    assert tag.target == TagTarget(tag="slow", concentrate=True)
    assert tag.key is None


def test_same_name_other_pitch_are_distinct_cards() -> None:
    rule = _rule(Line.card(Side.REMOVE, A_RED, 1), Line.card(Side.REMOVE, A_WHITE, 1))

    assert len(rule.lines) == 2


@pytest.mark.parametrize("count", [0, -1, MAX_COUNT + 1, True])
def test_line_count_bounds(count: int) -> None:
    with pytest.raises(ValidationError):
        Line.card(Side.ADD, A_RED, cast("Any", count))
    with pytest.raises(ValidationError):
        Line.tag(Side.ADD, "slow", cast("Any", count))
    assert Line.card(Side.ADD, A_RED, MAX_COUNT).count == MAX_COUNT


def test_card_on_one_side_twice_refused() -> None:
    with pytest.raises(ValidationError, match="listed twice on one side"):
        _rule(Line.card(Side.REMOVE, A_RED, 1), Line.card(Side.REMOVE, A_RED, 2))
    with pytest.raises(ValidationError, match="listed twice on one side"):
        _rule(Line.card(Side.ADD, A_RED, 1), Line.card(Side.ADD, A_RED, 2))


def test_card_both_added_and_removed_refused() -> None:
    with pytest.raises(ValidationError, match="both removed and added"):
        _rule(Line.card(Side.REMOVE, A_RED, 1), Line.card(Side.ADD, A_RED, 1))


def test_a_tag_may_be_on_both_sides() -> None:
    rule = _rule(Line.tag(Side.REMOVE, "slow", 1), Line.tag(Side.ADD, "slow", 1))

    assert len(rule.lines) == 2


def test_tag_lines_of_one_side_may_repeat_a_tag_with_other_options() -> None:
    rule = _rule(Line.tag(Side.REMOVE, "slow", 1), Line.tag(Side.REMOVE, "fast", 1))

    assert len(rule.lines) == 2


@pytest.mark.parametrize("bad_key", [("Alpha", 1), {"name": "Alpha"}, "Alpha"])
def test_non_card_key_refused(bad_key: object) -> None:
    key = cast("Any", bad_key)
    with pytest.raises(ValidationError, match="expected a CardKey"):
        CardTarget(key=key)
    with pytest.raises(ValidationError, match="expected a CardKey"):
        Line.card(Side.ADD, B_BLUE, 1, replaces=key)
    with pytest.raises(ValidationError, match="expected a CardKey"):
        HeroScope(hero=key)


def test_lists_refused_for_tuples() -> None:
    with pytest.raises(ValidationError, match="valid tuple"):
        Rule(
            id=RULE_ID,
            scope=GENERAL,
            condition=AGGRO,
            lines=cast("Any", [LINES["add_card"]]),
            priority=0,
        )


@pytest.mark.parametrize("core", [CORE, "Core", "CORE", "cOrE"])
def test_core_cut_refused_in_any_case(core: str) -> None:
    with pytest.raises(ValidationError, match="can't be a removed tag"):
        Line.tag(Side.REMOVE, core, 1)


def test_core_add_allowed() -> None:
    assert Line.tag(Side.ADD, CORE, 1).target == TagTarget(tag=CORE)


def test_concentrate_applies_to_removed_tags_only() -> None:
    with pytest.raises(ValidationError, match="removed tags only"):
        Line.tag(Side.ADD, "slow", 1, concentrate=True)


@pytest.mark.parametrize("bad", ["", "   ", " slow", "slow\n"])
@pytest.mark.parametrize("side", [Side.ADD, Side.REMOVE])
def test_blank_or_untrimmed_tags_refused(side: Side, bad: str) -> None:
    with pytest.raises(ValidationError, match="tag must"):
        Line.tag(side, bad, 1)


def test_tags_differ_by_case() -> None:
    rule = _rule(Line.tag(Side.REMOVE, "Slow", 1), Line.tag(Side.REMOVE, "slow", 1))

    assert len(rule.lines) == 2


def test_replaces_only_on_an_added_card_line() -> None:
    with pytest.raises(ValidationError, match="only an added card line"):
        Line.card(Side.REMOVE, A_RED, 1, replaces=B_BLUE)
    with pytest.raises(ValidationError, match="only an added card line"):
        Line(
            side=Side.ADD,
            target=TagTarget(tag="slow"),
            count=1,
            replaces=B_BLUE,
        )


def test_replaces_must_name_a_removed_line_of_the_rule() -> None:
    with pytest.raises(ValidationError, match="no line removes it"):
        _rule(Line.card(Side.ADD, DAGGER, 1, replaces=BOW))
    with pytest.raises(ValidationError, match="no line removes it"):
        _rule(
            Line.card(Side.REMOVE, HELM, 1),
            Line.card(Side.ADD, DAGGER, 1, replaces=BOW),
        )
    rule = _rule(LINES["remove_weapon"], LINES["add_weapon"])

    assert rule.lines[1].replaces == BOW


# --- Rule --------------------------------------------------------------------


def test_lines_must_not_be_empty() -> None:
    with pytest.raises(ValidationError, match="at least 1 item"):
        Rule(id=RULE_ID, scope=GENERAL, condition=AGGRO, lines=(), priority=0)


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
            lines=(LINES["add_card"],),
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
    assert renamed.lines == rule.lines
    assert rule.name == "Plan"  # unchanged
    assert rule.replace() == rule


@pytest.mark.parametrize(
    "changes",
    [
        {"condition": None},  # a general rule needs one
        {"scope": HeroScope(hero=KANO)},  # a hero rule has none
        {"name": " padded"},
        {"lines": ()},
        {"priority": MAX_PRIORITY + 1},
        {"note": "x"},  # unknown field
    ],
)
def test_replace_validates(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _rule().replace(**changes)


def test_nested_instances_are_revalidated() -> None:
    # model_copy(update=...) skips validation; the rule re-checks the copy.
    zero = Line.card(Side.ADD, A_RED, 1).model_copy(update={"count": 0})
    core_cut = Line.tag(Side.REMOVE, "slow", 1).model_copy(
        update={"target": TagTarget(tag=CORE)}
    )
    red_hero = HeroScope(hero=KANO).model_copy(
        update={"hero": CardKey("Kano", Pitch.RED)}
    )

    with pytest.raises(ValidationError, match="greater than or equal to 1"):
        _rule(zero)
    with pytest.raises(ValidationError, match="can't be a removed tag"):
        _rule().replace(lines=(core_cut,))
    with pytest.raises(ValidationError, match="pitchless"):
        _rule(scope=red_hero, condition=None)


def test_revalidated_rule_equals_original() -> None:
    rule = _mixed_rule()

    assert rule.replace() == rule
    assert Rule(**{name: getattr(rule, name) for name in Rule.model_fields}) == rule


# --- Loading malformed JSON --------------------------------------------------


def _hero_data() -> dict[str, Any]:
    return _data(_rule(scope=HeroScope(hero=KANO), condition=None))


def _add_note(data: dict[str, Any]) -> None:
    data["note"] = "x"


def _add_line_field(data: dict[str, Any]) -> None:
    data["lines"][0]["extra"] = 1


def _add_card_key_field(data: dict[str, Any]) -> None:
    data["scope"]["hero"]["set"] = "WTR"


def _unknown_target_kind(data: dict[str, Any]) -> None:
    data["lines"][0]["target"]["kind"] = "loadout"


def _missing_target_kind(data: dict[str, Any]) -> None:
    del data["lines"][0]["target"]["kind"]


def _unknown_scope_kind(data: dict[str, Any]) -> None:
    data["scope"]["kind"] = "class"


def _old_actions_field(data: dict[str, Any]) -> None:
    data["actions"] = data.pop("lines")


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        pytest.param(_add_note, "Extra inputs", id="unknown-top-level-field"),
        pytest.param(_add_line_field, "Extra inputs", id="unknown-line-field"),
        pytest.param(_add_card_key_field, "Extra inputs", id="unknown-card-key-field"),
        pytest.param(
            _unknown_target_kind,
            "does not match any of the expected",
            id="unknown-target-kind",
        ),
        pytest.param(
            _missing_target_kind, "Unable to extract tag", id="missing-target-kind"
        ),
        pytest.param(
            _unknown_scope_kind,
            "does not match any of the expected",
            id="unknown-scope-kind",
        ),
        pytest.param(_old_actions_field, "Extra inputs", id="old-actions-field"),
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


@pytest.mark.parametrize("version", [0, 1, 2, 4, True, "3"])
def test_other_version_fails(version: object) -> None:
    with pytest.raises(ValidationError, match="version"):
        _load(_hero_data() | {"version": version})


@pytest.mark.parametrize("field", ["id", "scope", "lines", "priority"])
def test_missing_required_field_fails(field: str) -> None:
    data = _hero_data()
    del data[field]
    with pytest.raises(ValidationError, match="Field required"):
        _load(data)


def test_fields_with_defaults_may_be_left_out() -> None:
    rule = _rule(
        LINES["remove_tag_concentrate"], scope=HeroScope(hero=KANO), condition=None
    )
    data = _data(rule)
    del data["name"], data["condition"]
    del data["lines"][0]["replaces"], data["lines"][0]["target"]["concentrate"]

    loaded = _load(data)
    assert loaded.lines[0].target == TagTarget(tag="kw:go-again")
    assert loaded.lines[0].replaces is None


def test_missing_pitch_fails() -> None:
    data = _hero_data()
    del data["lines"][0]["target"]["key"]["pitch"]
    with pytest.raises(ValidationError, match="Field required"):
        _load(data)


@pytest.mark.parametrize("pitch", [True, 1.0, "1", 5, -1, None])
def test_bad_pitch_fails(pitch: object) -> None:
    data = _hero_data()
    data["lines"][0]["target"]["key"]["pitch"] = pitch
    with pytest.raises(ValidationError, match="pitch"):
        _load(data)


@pytest.mark.parametrize("count", [True, 1.0, "1", 0, None, 100])
def test_bad_count_fails(count: object) -> None:
    data = _hero_data()
    data["lines"][0]["count"] = count
    with pytest.raises(ValidationError, match="count"):
        _load(data)


@pytest.mark.parametrize("side", ["ADD", "swap", None, 1])
def test_bad_side_fails(side: object) -> None:
    data = _hero_data()
    data["lines"][0]["side"] = side
    with pytest.raises(ValidationError, match="side"):
        _load(data)


def test_card_key_not_an_object_fails() -> None:
    data = _hero_data()
    data["lines"][0]["target"]["key"] = ["Alpha", 1]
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
    data = _data(_rule(LINES["remove_tag"]))
    data["lines"][0]["target"]["tag"] = "Core"
    with pytest.raises(ValidationError, match="can't be a removed tag"):
        _load(data)


def test_unpaired_replaces_fails_to_load() -> None:
    data = _data(_rule(LINES["remove_weapon"], LINES["add_weapon"]))
    data["lines"][1]["replaces"] = {"name": "Nobody", "pitch": 0}
    with pytest.raises(ValidationError, match="no line removes it"):
        _load(data)


def test_order_does_not_matter_on_load() -> None:
    rule = _rule(
        LINES["remove_card"],
        LINES["add_card"],
        LINES["remove_weapon"],
        LINES["add_weapon"],
        condition=Condition(opponent_tags=frozenset({"a", "b"})),
    )
    data = _data(rule)
    data["condition"]["opponent_tags"].reverse()
    data["lines"].reverse()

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
def _lines(draw: st.DrawFn) -> tuple[Line, ...]:
    """Draw card lines (distinct cards, each on one side) and tag lines."""
    keys = draw(st.lists(_keys, max_size=6, unique=True))
    made = [
        Line.card(draw(st.sampled_from(list(Side))), key, draw(_counts)) for key in keys
    ]
    removed = [line for line in made if line.side is Side.REMOVE]
    # An added card may take the place of a removed one.
    if removed:
        made = [
            Line.card(
                Side.ADD,
                line.key,
                line.count,
                replaces=draw(st.none() | st.sampled_from([r.key for r in removed])),
            )
            if line.side is Side.ADD and line.key is not None
            else line
            for line in made
        ]
    for tag in draw(st.lists(_tags, max_size=3, unique=True)):
        side = draw(st.sampled_from(list(Side)))
        if side is Side.REMOVE and tag.casefold() == CORE:
            continue
        concentrate = side is Side.REMOVE and draw(st.booleans())
        made.append(Line.tag(side, tag, draw(_counts), concentrate=concentrate))
    return tuple(made) or (Line.card(Side.ADD, A_RED, 1),)


@st.composite
def _rules(draw: st.DrawFn) -> Rule:
    hero = draw(st.booleans())
    tags = draw(st.frozensets(_tags, max_size=3))
    supertypes = draw(st.frozensets(st.sampled_from(sorted(SUPERTYPES)), max_size=3))
    heroes = draw(st.frozensets(st.builds(CardKey, _names), max_size=2))
    if not hero and not tags and not supertypes and not heroes:
        tags = frozenset({"aggro"})
    return Rule(
        id=str(uuid.UUID(int=draw(st.integers(min_value=0, max_value=2**128 - 1)))),
        name=draw(st.none() | _rule_names),
        scope=HeroScope(hero=CardKey(draw(_names))) if hero else GENERAL,
        condition=None
        if hero
        else Condition(opponent_tags=tags, classes_talents=supertypes, heroes=heroes),
        lines=draw(_lines()),
        priority=draw(st.integers(min_value=MIN_PRIORITY, max_value=MAX_PRIORITY)),
    )


@given(_rules())
def test_rule_json_roundtrip_property(rule: Rule) -> None:
    text = rule.to_json()
    loaded = Rule.from_json(text)

    assert loaded == rule
    assert loaded.to_json() == text
