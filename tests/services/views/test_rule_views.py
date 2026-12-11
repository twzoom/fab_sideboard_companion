"""Tests for the Rules tab pure builders (``services/views/rule_views.py``)."""

import dataclasses
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Pitch, PlanKind
from fab_sideboard_companion.domain.matchup import PlanKey
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    Condition,
    HeroScope,
    Line,
    Rule,
    Side,
    TagTarget,
)
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine.tags import inferred_tags
from fab_sideboard_companion.services.views import rule_views as rv
from fab_sideboard_companion.services.views import tag_views
from tests.factories import cut, put, swap_lines, tag_swap

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase

HERO = CardKey("Dorinthea Ironsong")
KAYO = CardKey("Kayo, Armed and Dangerous")
GRAVY = CardKey("Gravy Bones, Shipwrecked Looter")
SINK = CardKey("Sink Below", Pitch.RED)
STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)
BLOOD = CardKey("Blood on Her Hands", Pitch.YELLOW)
TALISHAR = CardKey("Talishar, the Lost Prince")
PARRY = CardKey("Parry Blade")
ANOTHOS = CardKey("Anothos")
HEAD = CardKey("Teklo Base Head")
CHEST = CardKey("Alluvion Constellas")
PLATING = CardKey("Adaptive Plating")
GONE = CardKey("Gone Card", Pitch.BLUE)
ID_A = "01968a2e-4c1d-7a3b-9f00-0123456789aa"
ID_B = "01968a2e-4c1d-7a3b-9f00-0123456789ab"


def make_rule(*lines: Line, rule_id: str = ID_A, name: str | None = None) -> Rule:
    return Rule(
        id=rule_id,
        name=name,
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"aggro"})),
        lines=lines,
        priority=3,
    )


def decklist(db: CardDatabase) -> DeckList:
    return DeckList(
        HERO,
        db,
        main={SINK: 2, STEELBLADE: 2},
        default_loadout={TALISHAR: 1, HEAD: 1},
        side_cards={BLOOD: 2},
        side_equipment={PARRY: 1, ANOTHOS: 1, CHEST: 1, PLATING: 1},
    )


def synced(db: CardDatabase, dl: DeckList) -> DeckTags:
    inferred = {k: inferred_tags(db.get(k)) for k in dl.card_keys}
    return DeckTags().add_role_tag(SINK, "slow").lock(HEAD).sync_rankings(inferred)


def test_rule_rows_title_caption_condition_matches(db: CardDatabase) -> None:
    named = make_rule(*tag_swap("slow", "fast", 2), name="Anti-aggro plan")
    unnamed = Rule(
        id=ID_B,
        scope=GENERAL,
        condition=Condition(
            opponent_tags=frozenset({"arcane"}), classes_talents=frozenset({"warrior"})
        ),
        lines=(put(SINK),),
        priority=1,
    )
    hero_rule = Rule(
        id="01968a2e-4c1d-7a3b-9f00-0123456789ac",
        scope=HeroScope(hero=KAYO),
        lines=(put(SINK),),
        priority=0,
    )
    tags = DeckTags().add_opponent_tag(KAYO, "aggro").add_opponent_tag(GRAVY, "aggro")
    heroes = [db.get(k) for k in (HERO, KAYO, GRAVY)]
    rows = rv.rule_rows([unnamed, hero_rule, named], tags, heroes, {KAYO})
    assert [r.rule_id for r in rows] == [ID_B, ID_A]  # priority order, no hero rule
    by_id = {r.rule_id: r for r in rows}
    first = by_id[ID_A]
    assert first.title == "Anti-aggro plan"
    assert first.caption == "-2 tagged slow, +2 tagged fast"
    assert first.condition == "vs. aggro"
    assert first.matches == "matches 2 heroes, 1 with a matchup"
    second = by_id[ID_B]
    assert second.title == "+1 Sink Below (red)"
    assert second.caption is None
    assert second.condition == "vs. arcane or Warrior"
    assert second.matches == "matches 1 hero, 0 with a matchup"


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
    empty = rv.build_rule(rv.new_draft(), rule_id=ID_A, priority=0, cards=db)
    assert empty == (
        "Add an opponent tag or a class or talent.",
        "Add at least one line.",
    )
    draft = rv.RuleDraft(opponent_tags=("aggro",), name="x" * 61)
    draft = rv.add_line(draft, Side.REMOVE)
    draft = rv.add_line(draft, Side.ADD, tag_line=True)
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


def test_editor_options_sides_and_missing_cards(db: CardDatabase) -> None:
    dl = decklist(db)
    options = rv.editor_options(dl, db, synced(db, dl), None)
    assert {o.key for o in options.remove_cards} == {
        SINK,
        STEELBLADE,
        TALISHAR,
        HEAD,
    }
    assert {o.key for o in options.add_cards} == {
        BLOOD,
        TALISHAR,
        HEAD,
        PARRY,
        ANOTHOS,
        CHEST,
        PLATING,
    }
    assert options.loadout == {TALISHAR, HEAD, PARRY, ANOTHOS, CHEST, PLATING}
    assert options.opponent_tags == ("Go first", "Go second")
    assert "wizard" in options.classes_talents
    # A stored rule naming cards the lists lack keeps them selectable.
    stored = make_rule(
        cut(GONE),
        put(SINK),
        *tag_swap("old-tag", "slow", 1),
    )
    kept = rv.editor_options(dl, db, synced(db, dl), stored)
    removed = {o.key: o.label for o in kept.remove_cards}
    assert removed[GONE] == f"{GONE} (not in the decklist)"
    assert removed[SINK] == str(SINK)
    adds = {o.key: o.label for o in kept.add_cards}
    assert adds[SINK] == str(SINK)  # in the decklist, just not in the sideboard
    assert "old-tag" in kept.tags
    assert kept.opponent_tags == ("aggro", "Go first", "Go second")


def test_cut_tag_options_exclude_core(db: CardDatabase) -> None:
    dl = decklist(db)
    options = rv.editor_options(dl, db, synced(db, dl), None)
    assert "core" in options.tags
    assert "core" not in options.remove_tags
    assert "slow" in options.remove_tags
    assert set(options.remove_tags) == set(options.tags) - {"core"}


def test_line_uids_stable_on_remove() -> None:
    draft = rv.RuleDraft(opponent_tags=("a",))
    draft = rv.add_line(draft, Side.REMOVE)
    draft = rv.add_line(draft, Side.ADD, tag_line=True)
    draft = rv.add_line(draft, Side.ADD)
    uids = [line.uid for line in draft.lines]
    removed = rv.remove_line(draft, uids[0])
    assert [line.uid for line in removed.lines] == uids[1:]
    new = rv.add_line(removed, Side.REMOVE)
    assert new.lines[-1].uid not in uids  # uids are never reused
    with pytest.raises(ValueError, match="no line"):
        rv.remove_line(draft, 999)


def test_removing_a_line_drops_the_replaces_pointing_at_it() -> None:
    draft = rv.draft_from_lines(swap_lines(TALISHAR, PARRY))
    cutting = draft.lines[0]
    assert draft.lines[1].replaces == TALISHAR
    removed = rv.remove_line(draft, cutting.uid)
    assert [line.replaces for line in removed.lines] == [None]


def test_matched_heroes(db: CardDatabase) -> None:
    tags = DeckTags().add_opponent_tag(KAYO, "aggro")
    heroes = [db.get(k) for k in (HERO, KAYO, GRAVY)]
    assert rv.matched_heroes(rv.new_draft(), tags, heroes) == ()
    by_tag = rv.RuleDraft(opponent_tags=("aggro",))
    assert rv.matched_heroes(by_tag, tags, heroes) == (KAYO.name,)
    by_class = rv.RuleDraft(classes_talents=("warrior",))
    assert rv.matched_heroes(by_class, tags, heroes) == (HERO.name,)
    both = rv.RuleDraft(opponent_tags=("aggro",), classes_talents=("warrior",))
    assert rv.matched_heroes(both, tags, heroes) == (HERO.name, KAYO.name)
    bad = rv.RuleDraft(classes_talents=("not-a-class",))
    assert rv.matched_heroes(bad, tags, heroes) == ()


def test_editor_tags_follow_ranking_order(db: CardDatabase) -> None:
    dl = decklist(db)
    tags = synced(db, dl).add_role_tag(SINK, "Zed").add_role_tag(BLOOD, "alpha")
    tags = tags.sync_rankings({k: inferred_tags(db.get(k)) for k in dl.card_keys})
    stored = make_rule(*tag_swap("old-tag", "slow", 1))
    options = rv.editor_options(dl, db, tags, stored)
    ranking_order = [o.tag for o in tag_views.ranking_options(tags)]
    assert list(options.tags) == [*ranking_order, "old-tag"]
    assert options.tags[0] == "core"
    assert options.tags.index("Zed") < options.tags.index("pitch:1")


def test_opponent_tag_options_sorted_case_insensitively(db: CardDatabase) -> None:
    dl = decklist(db)
    tags = synced(db, dl).add_opponent_tag(HERO, "beta").add_opponent_tag(HERO, "Alpha")
    tags = tags.add_opponent_tag(HERO, "gamma")
    stored = make_rule(put(SINK))  # condition: aggro
    options = rv.editor_options(dl, db, tags, stored)
    assert options.opponent_tags == (
        "aggro",
        "Alpha",
        "beta",
        "gamma",
        "Go first",
        "Go second",
    )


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


def sink_draft(base: rv.RuleDraft | None = None) -> rv.RuleDraft:
    draft = rv.add_line(base or rv.new_draft(), Side.REMOVE)
    return rv.replace_line(draft, dataclasses.replace(draft.lines[0], key=SINK))


def test_build_hero_rule_has_no_condition(db: CardDatabase) -> None:
    draft = sink_draft()
    # No condition fields and no "Add an opponent tag..." message.
    rule = rv.build_rule(draft, rule_id=ID_A, priority=2, cards=db, hero=KAYO)
    assert isinstance(rule, Rule)
    assert rule.scope == HeroScope(hero=KAYO)
    assert rule.condition is None
    assert rule.priority == 2
    # The general path still demands a condition.
    general = rv.build_rule(draft, rule_id=ID_A, priority=2, cards=db)
    assert general == ("Add an opponent tag or a class or talent.",)
    # A hero rule still needs a line.
    empty = rv.build_rule(rv.new_draft(), rule_id=ID_A, priority=0, cards=db, hero=KAYO)
    assert empty == ("Add at least one line.",)


def test_build_hero_rule_ignores_condition_fields(db: CardDatabase) -> None:
    base = rv.RuleDraft(opponent_tags=("aggro",), classes_talents=("not-a-class",))
    rule = rv.build_rule(
        sink_draft(base), rule_id=ID_A, priority=0, cards=db, hero=KAYO
    )
    assert isinstance(rule, Rule)
    assert rule.condition is None


def test_draft_from_hero_rule_round_trip(db: CardDatabase) -> None:
    rule = Rule(
        id=ID_A,
        name="Plan",
        scope=HeroScope(hero=KAYO),
        lines=(cut(SINK, 2), put(BLOOD)),
        priority=4,
    )
    draft = rv.draft_from_rule(rule)
    assert (draft.opponent_tags, draft.classes_talents) == ((), ())
    built = rv.build_rule(draft, rule_id=ID_A, priority=4, cards=db, hero=KAYO)
    assert built == rule


def test_hero_impact_text() -> None:
    assert (
        rv.hero_impact_text(0)
        == "It is removed from this matchup. This can't be undone."
    )
    assert "1 acknowledged stacking warning goes with it" in rv.hero_impact_text(1)
    assert "2 acknowledged stacking warnings go with it" in rv.hero_impact_text(2)


def test_rule_rows_count_class_and_tag_matchups(db: CardDatabase) -> None:
    rule = Rule(
        id=ID_A,
        scope=GENERAL,
        condition=Condition(
            opponent_tags=frozenset({"aggro"}), classes_talents=frozenset({"warrior"})
        ),
        lines=(put(SINK),),
        priority=0,
    )
    opponents = {
        CardKey("@tag:aggro"),
        CardKey("@class:warrior"),
        CardKey("@class:brute"),
    }
    (row,) = rv.rule_rows([rule], DeckTags(), [db.get(HERO)], opponents)
    assert row.matches == "matches 1 hero, 0 with a matchup · 2 class/tag matchups"
    assert rv.target_count_text(["aggro"], [], opponents) == " · 1 class/tag matchup"
    assert rv.target_count_text(["slow"], [], opponents) == ""


def test_targeted_tags_stay_selectable(db: CardDatabase) -> None:
    dl = decklist(db)
    options = rv.editor_options(dl, db, synced(db, dl), None, frozenset({"Rush"}))
    assert "Rush" in options.opponent_tags
    section = tag_views.opponent_section(DeckTags(), [], [], frozenset({"Rush"}))
    (rush,) = (t for t in section.tags if t.tag == "Rush")
    assert (rush.heroes, rush.targeted, rush.builtin) == ((), True, False)


def test_hero_impact_text_names_the_opponent() -> None:
    assert "against this target" in rv.hero_impact_text(0, (), "this target")


def test_tag_names_show_labels() -> None:
    names = rv.tag_names(["core", "red", "pitch:1", "kw-conditional:go-again"])
    assert names == {
        "core": "core",
        "red": "red",
        "pitch:1": "red (pitch:1)",
        "kw-conditional:go-again": "go again (conditional)",
    }


def test_condition_text_heroes(db: CardDatabase) -> None:
    condition = Condition(
        opponent_tags=frozenset({"aggro"}),
        classes_talents=frozenset({"ice"}),
        heroes=frozenset({KAYO, CardKey("@class:warrior")}),
    )
    assert rv.condition_text(condition) == (
        f"vs. aggro or Ice or {KAYO.name} or Warrior (class)"
    )
    rule = make_rule(put(SINK)).replace(condition=condition)
    opponents = {KAYO, CardKey("@class:warrior"), CardKey("@class:brute")}
    (row,) = rv.rule_rows([rule], DeckTags(), [db.get(HERO), db.get(KAYO)], opponents)
    assert row.condition == rv.condition_text(condition)
    assert row.matches == "matches 1 hero, 1 with a matchup · 1 class/tag matchup"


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


def test_tag_usage_counts_a_listed_tag_matchup() -> None:
    rule = make_rule(put(SINK)).replace(
        condition=Condition(heroes=frozenset({CardKey("@tag:slow")}))
    )
    section = tag_views.opponent_section(DeckTags(), [], [rule], frozenset({"slow"}))
    (slow,) = [tag for tag in section.tags if tag.tag == "slow"]
    assert slow.rules == 1


def test_hero_impact_text_is_plain() -> None:
    plans = (PlanKey(KAYO, PlanKind.CUSTOM, "fast_one"),)
    assert "(on in: fast_one)" in rv.hero_impact_text(0, plans)
