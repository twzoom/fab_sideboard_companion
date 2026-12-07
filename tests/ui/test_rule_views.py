"""Tests for the Rules tab pure builders (``ui/rule_views.py``)."""

import dataclasses
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import EquipZone, Pitch
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    AddCut,
    ConcreteSwap,
    Condition,
    HandsChange,
    HeroScope,
    ModularChange,
    Rule,
    TagSwap,
    ZoneChange,
)
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine.tags import inferred_tags
from fab_sideboard_companion.ui import rule_views as rv
from fab_sideboard_companion.ui import tag_views

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.rules import Action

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


def make_rule(*actions: Action, rule_id: str = ID_A, name: str | None = None) -> Rule:
    return Rule(
        id=rule_id,
        name=name,
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"aggro"})),
        actions=actions,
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
    named = make_rule(
        TagSwap(cut_tag="slow", add_tag="fast", count=2), name="Anti-aggro plan"
    )
    unnamed = Rule(
        id=ID_B,
        scope=GENERAL,
        condition=Condition(
            opponent_tags=frozenset({"arcane"}), classes_talents=frozenset({"warrior"})
        ),
        actions=(AddCut(key=SINK, delta=1),),
        priority=1,
    )
    hero_rule = Rule(
        id="01968a2e-4c1d-7a3b-9f00-0123456789ac",
        scope=HeroScope(hero=KAYO),
        actions=(AddCut(key=SINK, delta=1),),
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
        ConcreteSwap.of({SINK: 2}, {BLOOD: 1}),
        TagSwap(cut_tag="slow", add_tag="fast", count=2, concentrate=True),
        AddCut(key=SINK, delta=-1),
        ZoneChange(zone=EquipZone.HEAD, item=HEAD),
        HandsChange(items=(TALISHAR, PARRY)),
        ModularChange(item=PLATING, wear=True, count=1),
        name="All kinds",
    )


def test_draft_round_trip_every_action_kind() -> None:
    rule = every_kind_rule()
    draft = rv.draft_from_rule(rule)
    assert [a.kind for a in draft.actions] == [
        "concrete_swap",
        "tag_swap",
        "add_cut",
        "zone_change",
        "hands_change",
        "modular_change",
    ]
    assert rv.build_rule(draft, rule_id=rule.id, priority=rule.priority) == rule


def test_build_rule_messages() -> None:
    empty = rv.build_rule(rv.new_draft(), rule_id=ID_A, priority=0)
    assert empty == (
        "Add an opponent tag or a class or talent.",
        "Add at least one action.",
    )
    draft = rv.RuleDraft(opponent_tags=("aggro",), name="x" * 61)
    for kind in ("concrete_swap", "tag_swap", "add_cut", "modular_change"):
        draft = rv.add_action(draft, kind)
    result = rv.build_rule(draft, rule_id=ID_A, priority=0)
    assert isinstance(result, tuple)
    assert "The name has at most 60 characters." in result
    assert (
        "Action 1 (Concrete swap): add at least one card to cut or bring in." in result
    )
    assert "Action 2 (Tag swap): pick the cut tag and the add tag." in result
    assert "Action 3 (Add or cut): pick a card." in result
    assert "Action 4 (Modular equipment): pick an item." in result
    assert not any("validation" in m.lower() for m in result)

    swap = rv.add_action(rv.RuleDraft(opponent_tags=("a",)), "concrete_swap")
    swap = rv.add_swap_row(swap, swap.actions[0].uid, outs=True)
    row_problem = rv.build_rule(swap, rule_id=ID_A, priority=0)
    assert row_problem == ("Action 1 (Concrete swap): pick a card for every row.",)

    core = rv.RuleDraft(
        opponent_tags=("a",),
        actions=(rv.TagSwapDraft(1, cut_tag="Core", add_tag="fast"),),
    )
    core_problem = rv.build_rule(core, rule_id=ID_A, priority=0)
    assert isinstance(core_problem, tuple)
    assert core_problem[0].startswith("Action 1 (Tag swap):")
    assert "core" in core_problem[0].lower()

    count = rv.RuleDraft(
        opponent_tags=("a",), actions=(rv.TagSwapDraft(1, "slow", "fast", count=500),)
    )
    big = rv.build_rule(count, rule_id=ID_A, priority=0)
    assert isinstance(big, tuple)
    assert big[0].startswith("Action 1 (Tag swap): count")

    blank = rv.RuleDraft(
        name="   ",
        opponent_tags=("a",),
        actions=(rv.AddCutDraft(1, SINK, add=False, copies=2),),
    )
    built = rv.build_rule(blank, rule_id=ID_A, priority=7)
    assert isinstance(built, Rule)
    assert built.name is None
    assert built.actions == (AddCut(key=SINK, delta=-2),)


def test_hands_two_copies_of_one_weapon() -> None:
    draft = rv.RuleDraft(
        opponent_tags=("a",), actions=(rv.HandsDraft(1, PARRY, PARRY),)
    )
    rule = rv.build_rule(draft, rule_id=ID_A, priority=0)
    assert isinstance(rule, Rule)
    assert rule.actions == (HandsChange(items=(PARRY, PARRY)),)
    assert rv.draft_from_rule(rule).actions[0] == rv.HandsDraft(1, PARRY, PARRY)


def test_zone_leave_empty() -> None:
    draft = rv.RuleDraft(
        opponent_tags=("a",), actions=(rv.ZoneDraft(1, EquipZone.CHEST, None),)
    )
    rule = rv.build_rule(draft, rule_id=ID_A, priority=0)
    assert isinstance(rule, Rule)
    assert rule.actions == (ZoneChange(zone=EquipZone.CHEST, item=None),)
    none_hands = rv.RuleDraft(opponent_tags=("a",), actions=(rv.HandsDraft(1),))
    built = rv.build_rule(none_hands, rule_id=ID_A, priority=0)
    assert isinstance(built, Rule)
    assert built.actions == (HandsChange(items=()),)


def test_editor_options_sides_and_missing_cards(db: CardDatabase) -> None:
    dl = decklist(db)
    options = rv.editor_options(dl, db, synced(db, dl), None)
    assert [o.key for o in options.cut_cards] == [STEELBLADE, SINK]
    assert [o.key for o in options.add_cards] == [BLOOD]
    assert {o.key for o in options.deck_cards} == {SINK, STEELBLADE, BLOOD}
    assert [o.key for o in options.zone_items[EquipZone.HEAD]] == [HEAD]
    assert [o.key for o in options.zone_items[EquipZone.CHEST]] == [CHEST]
    assert {o.key for o in options.hands_items} == {TALISHAR, PARRY, ANOTHOS}
    assert [o.key for o in options.modular_items] == [PLATING]
    assert options.opponent_tags == ("Go first", "Go second")
    assert "wizard" in options.classes_talents
    # A stored rule naming cards the lists lack keeps them selectable.
    stored = make_rule(
        ConcreteSwap.of({GONE: 1}, {SINK: 1}),
        AddCut(key=GONE, delta=1),
        ZoneChange(zone=EquipZone.HEAD, item=CHEST),
        TagSwap(cut_tag="old-tag", add_tag="slow", count=1),
    )
    kept = rv.editor_options(dl, db, synced(db, dl), stored)
    cut = {o.key: o.label for o in kept.cut_cards}
    assert cut[GONE] == f"{GONE} (not in the decklist)"
    assert cut[SINK] == str(SINK)
    adds = {o.key: o.label for o in kept.add_cards}
    assert adds[SINK] == str(SINK)  # in the decklist, just not in the sideboard
    head = {o.key: o.label for o in kept.zone_items[EquipZone.HEAD]}
    assert head[CHEST] == str(CHEST)
    assert "old-tag" in kept.tags
    assert kept.opponent_tags == ("aggro", "Go first", "Go second")


def test_cut_tag_options_exclude_core(db: CardDatabase) -> None:
    dl = decklist(db)
    options = rv.editor_options(dl, db, synced(db, dl), None)
    assert "core" in options.tags
    assert "core" not in options.cut_tags
    assert "slow" in options.cut_tags
    assert set(options.cut_tags) == set(options.tags) - {"core"}


def test_action_uids_stable_on_move_and_remove() -> None:
    draft = rv.RuleDraft(opponent_tags=("a",))
    for kind in ("tag_swap", "concrete_swap", "add_cut"):
        draft = rv.add_action(draft, kind)
    swap_uid = draft.actions[1].uid
    draft = rv.add_swap_row(draft, swap_uid, outs=True)
    draft = rv.add_swap_row(draft, swap_uid, outs=True)
    swap = draft.actions[1]
    assert isinstance(swap, rv.ConcreteSwapDraft)
    row_uids = [r.uid for r in swap.outs]
    uids = [a.uid for a in draft.actions]
    moved = rv.move_action(draft, uids[2], -1)
    assert [a.uid for a in moved.actions] == [uids[0], uids[2], uids[1]]
    assert rv.move_action(moved, uids[0], -1) == moved  # past the end: unchanged
    removed = rv.remove_action(moved, uids[0])
    assert [a.uid for a in removed.actions] == [uids[2], uids[1]]
    new = rv.add_action(removed, "zone_change")
    assert new.actions[-1].uid not in uids + row_uids  # uids are never reused
    trimmed = rv.remove_swap_row(draft, swap_uid, row_uids[0])
    trimmed_swap = trimmed.actions[1]
    assert isinstance(trimmed_swap, rv.ConcreteSwapDraft)
    assert [r.uid for r in trimmed_swap.outs] == [row_uids[1]]
    with pytest.raises(ValueError, match="no action"):
        rv.remove_action(draft, 999)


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
    stored = make_rule(TagSwap(cut_tag="old-tag", add_tag="slow", count=1))
    options = rv.editor_options(dl, db, tags, stored)
    ranking_order = [o.tag for o in tag_views.ranking_options(tags)]
    assert list(options.tags) == [*ranking_order, "old-tag"]
    assert options.tags[0] == "core"
    assert options.tags.index("Zed") < options.tags.index("pitch:1")


def test_opponent_tag_options_sorted_case_insensitively(db: CardDatabase) -> None:
    dl = decklist(db)
    tags = synced(db, dl).add_opponent_tag(HERO, "beta").add_opponent_tag(HERO, "Alpha")
    tags = tags.add_opponent_tag(HERO, "gamma")
    stored = make_rule(AddCut(key=SINK, delta=1))  # condition: aggro
    options = rv.editor_options(dl, db, tags, stored)
    assert options.opponent_tags == (
        "aggro",
        "Alpha",
        "beta",
        "gamma",
        "Go first",
        "Go second",
    )


def test_pydantic_errors_become_readable_lines() -> None:
    draft = rv.RuleDraft(
        opponent_tags=("a",),
        actions=(
            rv.TagSwapDraft(1, "slow", "fast", count=100),
            rv.AddCutDraft(2, SINK, add=True, copies=0),
            rv.ConcreteSwapDraft(3, outs=(rv.SwapRow(4, SINK, 0),)),
            rv.ModularDraft(5, PLATING, count=-1),
        ),
    )
    result = rv.build_rule(draft, rule_id=ID_A, priority=0)
    assert result == (
        "Action 1 (Tag swap): count must be between 1 and 99.",
        "Action 2 (Add or cut): copies must be between 1 and 99.",
        "Action 3 (Concrete swap): count must be between 1 and 99.",
        "Action 4 (Modular equipment): count must be between 1 and 99.",
    )
    assert isinstance(result, tuple)
    text = " ".join(result).lower()
    assert "input should" not in text
    assert "pydantic" not in text


def test_build_hero_rule_has_no_condition() -> None:
    draft = rv.add_action(rv.new_draft(), "add_cut")
    action = draft.actions[0]
    assert isinstance(action, rv.AddCutDraft)
    draft = rv.replace_action(draft, dataclasses.replace(action, key=SINK))
    # No condition fields and no "Add an opponent tag..." message.
    rule = rv.build_rule(draft, rule_id=ID_A, priority=2, hero=KAYO)
    assert isinstance(rule, Rule)
    assert rule.scope == HeroScope(hero=KAYO)
    assert rule.condition is None
    assert rule.priority == 2
    # The general path still demands a condition.
    general = rv.build_rule(draft, rule_id=ID_A, priority=2)
    assert general == ("Add an opponent tag or a class or talent.",)
    # A hero rule still needs an action.
    assert rv.build_rule(rv.new_draft(), rule_id=ID_A, priority=0, hero=KAYO) == (
        "Add at least one action.",
    )


def test_build_hero_rule_ignores_condition_fields() -> None:
    draft = rv.RuleDraft(opponent_tags=("aggro",), classes_talents=("not-a-class",))
    draft = rv.add_action(draft, "add_cut")
    action = draft.actions[0]
    assert isinstance(action, rv.AddCutDraft)
    draft = rv.replace_action(draft, dataclasses.replace(action, key=SINK))
    rule = rv.build_rule(draft, rule_id=ID_A, priority=0, hero=KAYO)
    assert isinstance(rule, Rule)
    assert rule.condition is None


def test_draft_from_hero_rule_round_trip() -> None:
    rule = Rule(
        id=ID_A,
        name="Plan",
        scope=HeroScope(hero=KAYO),
        actions=(ConcreteSwap.of({SINK: 2}, {BLOOD: 1}), AddCut(key=SINK, delta=-1)),
        priority=4,
    )
    draft = rv.draft_from_rule(rule)
    assert (draft.opponent_tags, draft.classes_talents) == ((), ())
    assert rv.build_rule(draft, rule_id=ID_A, priority=4, hero=KAYO) == rule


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
        actions=(AddCut(key=SINK, delta=1),),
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
