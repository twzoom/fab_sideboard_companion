"""Tests for the Rules tab pure builders (``services/views/rule_views.py``)."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    Condition,
    Line,
    Rule,
    Side,
    TagTarget,
)
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.services.views import rule_views as rv
from tests.factories import cut, put, swap_lines, tag_swap

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase

HERO = CardKey("Dorinthea Ironsong")
KAYO = CardKey("Kayo, Armed and Dangerous")
GRAVY = CardKey("Gravy Bones, Shipwrecked Looter")
SINK = CardKey("Sink Below", Pitch.RED)
BLOOD = CardKey("Blood on Her Hands", Pitch.YELLOW)
TALISHAR = CardKey("Talishar, the Lost Prince")
PARRY = CardKey("Parry Blade")
CHEST = CardKey("Alluvion Constellas")
PLATING = CardKey("Adaptive Plating")
ID_A = "01968a2e-4c1d-7a3b-9f00-0123456789aa"


def make_rule(*lines: Line, rule_id: str = ID_A, name: str | None = None) -> Rule:
    return Rule(
        id=rule_id,
        name=name,
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"aggro"})),
        lines=lines,
        priority=3,
    )


def every_kind_rule() -> Rule:
    return make_rule(
        cut(SINK, 2),
        put(BLOOD),
        *tag_swap("slow", "fast", 2, concentrate=True),
        *swap_lines(CHEST, PLATING),
        *swap_lines(TALISHAR, PARRY),
        name="All kinds",
    )


def test_draft_round_trip_every_line_kind(db: CardDatabase) -> None:
    rule = every_kind_rule()
    draft = rv.draft_from_rule(rule)
    assert [(line.side, line.tag_line) for line in draft.lines] == [
        (line.side, isinstance(line.target, TagTarget)) for line in rule.lines
    ]
    assert (
        rv.build_rule(draft, rule_id=rule.id, priority=rule.priority, cards=db) == rule
    )


def test_build_rule_messages(db: CardDatabase) -> None:
    empty = rv.build_rule(rv.RuleDraft(), rule_id=ID_A, priority=0, cards=db)
    assert empty == (
        "Add an opponent tag or a class or talent.",
        "Add at least one line.",
    )
    draft = rv.RuleDraft(
        opponent_tags=("aggro",),
        name="x" * 61,
        lines=(rv.LineDraft(1, Side.REMOVE), rv.LineDraft(2, Side.ADD, tag_line=True)),
    )
    result = rv.build_rule(draft, rule_id=ID_A, priority=0, cards=db)
    assert isinstance(result, tuple)
    assert "The name has at most 60 characters." in result
    assert "Line 1: pick a card." in result
    assert "Line 2: pick a tag." in result
    assert not any("validation" in m.lower() for m in result)

    core = rv.RuleDraft(
        opponent_tags=("a",),
        lines=(rv.LineDraft(1, Side.REMOVE, tag_line=True, tag="Core"),),
    )
    core_problem = rv.build_rule(core, rule_id=ID_A, priority=0, cards=db)
    assert isinstance(core_problem, tuple)
    assert core_problem[0].startswith("Line 1:")
    assert "core" in core_problem[0].lower()

    blank = rv.RuleDraft(
        name="   ",
        opponent_tags=("a",),
        lines=(rv.LineDraft(1, Side.REMOVE, key=SINK, count=2),),
    )
    built = rv.build_rule(blank, rule_id=ID_A, priority=7, cards=db)
    assert isinstance(built, Rule)
    assert built.name is None
    assert built.lines == (cut(SINK, 2),)


def test_equipment_must_pair(db: CardDatabase) -> None:
    """A lone weapon line, or a swap across kinds, gets a readable message."""
    lone = rv.RuleDraft(
        opponent_tags=("a",), lines=(rv.LineDraft(1, Side.ADD, key=PARRY),)
    )
    problem = rv.build_rule(lone, rule_id=ID_A, priority=0, cards=db)
    assert isinstance(problem, tuple)
    assert problem
    assert all("validation" not in m.lower() for m in problem)
    paired = rv.RuleDraft(
        opponent_tags=("a",),
        lines=(
            rv.LineDraft(1, Side.REMOVE, key=TALISHAR),
            rv.LineDraft(2, Side.ADD, key=PARRY, replaces=TALISHAR),
        ),
    )
    rule = rv.build_rule(paired, rule_id=ID_A, priority=0, cards=db)
    assert isinstance(rule, Rule)
    assert rule.lines == swap_lines(TALISHAR, PARRY)
    crossed = rv.RuleDraft(
        opponent_tags=("a",),
        lines=(
            rv.LineDraft(1, Side.REMOVE, key=TALISHAR),
            rv.LineDraft(2, Side.ADD, key=CHEST, replaces=TALISHAR),
        ),
    )
    assert isinstance(rv.build_rule(crossed, rule_id=ID_A, priority=0, cards=db), tuple)


def test_matched_heroes(db: CardDatabase) -> None:
    tags = DeckTags().add_opponent_tag(KAYO, "aggro")
    heroes = [db.get(k) for k in (HERO, KAYO, GRAVY)]
    assert rv.matched_heroes(rv.RuleDraft(), tags, heroes) == ()
    by_tag = rv.RuleDraft(opponent_tags=("aggro",))
    assert rv.matched_heroes(by_tag, tags, heroes) == (KAYO.name,)
    by_class = rv.RuleDraft(classes_talents=("warrior",))
    assert rv.matched_heroes(by_class, tags, heroes) == (HERO.name,)
    both = rv.RuleDraft(opponent_tags=("aggro",), classes_talents=("warrior",))
    assert rv.matched_heroes(both, tags, heroes) == (HERO.name, KAYO.name)
    bad = rv.RuleDraft(classes_talents=("not-a-class",))
    assert rv.matched_heroes(bad, tags, heroes) == ()


def test_pydantic_errors_become_readable_lines(db: CardDatabase) -> None:
    draft = rv.RuleDraft(
        opponent_tags=("a",),
        lines=(
            rv.LineDraft(1, Side.REMOVE, tag_line=True, tag="slow", count=100),
            rv.LineDraft(2, Side.ADD, key=SINK, count=0),
        ),
    )
    result = rv.build_rule(draft, rule_id=ID_A, priority=0, cards=db)
    assert result == (
        "Line 1: count must be between 1 and 99.",
        "Line 2: count must be between 1 and 99.",
    )
    assert isinstance(result, tuple)
    text = " ".join(result).lower()
    assert "input should" not in text
    assert "pydantic" not in text


def test_condition_text_heroes(db: CardDatabase) -> None:
    condition = Condition(
        opponent_tags=frozenset({"aggro"}),
        classes_talents=frozenset({"ice"}),
        heroes=frozenset({KAYO, CardKey("@class:warrior")}),
    )
    assert rv.condition_text(condition) == (
        f"vs. aggro or Ice or {KAYO.name} or Warrior (class)"
    )


def test_draft_keeps_listed_heroes(db: CardDatabase) -> None:
    listed = Condition(heroes=frozenset({KAYO}))
    rule = make_rule(put(SINK)).replace(condition=listed)
    draft = rv.draft_from_rule(rule)
    assert draft.heroes == frozenset({KAYO})
    assert (
        rv.build_rule(draft, rule_id=rule.id, priority=rule.priority, cards=db) == rule
    )
    heroes = [db.get(k) for k in (HERO, KAYO, GRAVY)]
    assert rv.matched_heroes(draft, DeckTags(), heroes) == (KAYO.name,)
