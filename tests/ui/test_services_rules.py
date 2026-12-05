"""Tests of the rule services: general rules and the hero rules of a matchup."""

import dataclasses
import datetime as dt
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch, PlanKind
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    AddCut,
    Condition,
    HeroScope,
    Rule,
    RulePair,
)
from fab_sideboard_companion.domain.targets import parse_target
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.db import get_session
from fab_sideboard_companion.store.resolution import resolve_all
from fab_sideboard_companion.ui import rule_views, services
from tests.factories import FILLERS, SIDE_FILLERS, make_card
from tests.ui.services_helpers import (
    BRAVO_NAME,
    KAYO_NAME,
    OWN_HERO_RULE,
    SINK,
    _general_ids,
    _hero_draft,
    _hero_ids,
    _hero_rule,
    _store,
    import_new,
    lose_cards,
    pk,
    tag_rule_draft,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy import Engine
    from sqlmodel import Session


# --- General rules (#19) ------------------------------------------------------------


def test_save_new_rule_goes_last(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    assert services.save_rule(deck_id, tag_rule_draft("First"), None) == ()
    assert services.save_rule(deck_id, tag_rule_draft("Second"), None) == ()
    rows = services.rules_tab(deck_id)
    assert [r.title for r in rows] == ["First", "Second"]
    assert services.save_rule(deck_id, rule_views.new_draft(), None) == (
        "Add an opponent tag or a class or talent.",
        "Add at least one action.",
    )
    assert len(services.rules_tab(deck_id)) == 2  # nothing written


def test_save_edit_keeps_priority_and_id(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    services.save_rule(deck_id, tag_rule_draft("A"), None)
    services.save_rule(deck_id, tag_rule_draft("B"), None)
    first, second = services.rules_tab(deck_id)
    stored = services.get_rule(deck_id, first.rule_id)
    edited = dataclasses.replace(rule_views.draft_from_rule(stored), name="A renamed")
    assert services.save_rule(deck_id, edited, first.rule_id) == ()
    after = services.get_rule(deck_id, first.rule_id)
    assert (after.id, after.priority, after.name) == (
        stored.id,
        stored.priority,
        "A renamed",
    )
    order = [r.rule_id for r in services.rules_tab(deck_id)]
    assert order == [first.rule_id, second.rule_id]
    # An invalid edit returns messages and keeps the stored rule.
    broken = dataclasses.replace(edited, opponent_tags=())
    assert services.save_rule(deck_id, broken, first.rule_id) == (
        "Add an opponent tag or a class or talent.",
    )
    assert services.get_rule(deck_id, first.rule_id) == after
    with pytest.raises(plans.RuleNotFoundError):
        services.save_rule(deck_id, edited, "01968a2e-4c1d-7a3b-9f00-0123456789ff")


def test_hero_rule_is_not_edited_here(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    hero_rule = Rule(
        id="01968a2e-4c1d-7a3b-9f00-0123456789aa",
        scope=HeroScope(hero=CardKey(KAYO_NAME)),
        actions=(AddCut(key=SINK, delta=1),),
        priority=0,
    )
    with get_session(library.engine) as session:
        plans.save_rule(session, repo.get_deck(session, deck_id), hero_rule)
        session.commit()
    draft = tag_rule_draft("x")
    assert services.save_rule(deck_id, draft, hero_rule.id) == (
        "Hero-specific rules are edited on the matchup page.",
    )
    assert services.rules_tab(deck_id) == []
    assert services.get_rule(deck_id, hero_rule.id) == hero_rule


def test_move_rule_up_and_down(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    for name in ("A", "B", "C"):
        services.save_rule(deck_id, tag_rule_draft(name), None)
    a, b, c = (r.rule_id for r in services.rules_tab(deck_id))

    def order() -> list[str]:
        return [r.rule_id for r in services.rules_tab(deck_id)]

    services.move_rule(deck_id, c, -1)
    assert order() == [a, c, b]
    services.move_rule(deck_id, a, 1)
    assert order() == [c, a, b]
    services.move_rule(deck_id, c, -1)  # already first: unchanged
    services.move_rule(deck_id, b, 1)  # already last: unchanged
    assert order() == [c, a, b]
    with get_session(library.engine) as session:
        rules = plans.list_rules(session, repo.get_deck(session, deck_id))
    assert [r.priority for r in rules] == [0, 1, 2]
    with pytest.raises(plans.RuleNotFoundError):
        services.move_rule(deck_id, "01968a2e-4c1d-7a3b-9f00-0123456789ff", 1)


def test_delete_rule_impact_and_delete(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    services.save_rule(deck_id, tag_rule_draft("A"), None)
    services.save_rule(deck_id, tag_rule_draft("B"), None)
    a, b = (r.rule_id for r in services.rules_tab(deck_id))
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, deck_id)
        matchup = Matchup(hero=CardKey(KAYO_NAME), disabled_rule_ids=frozenset({a}))
        plans.create_matchup(session, deck, matchup)
        plans.acknowledge_pair(session, deck, RulePair.of(a, b))
        session.commit()
    assert services.rule_delete_impact(deck_id, a) == services.rules.DeleteImpact(
        (KAYO_NAME,), 1
    )
    assert services.rule_delete_impact(deck_id, b) == services.rules.DeleteImpact((), 1)
    services.delete_rule(deck_id, a)
    assert [r.rule_id for r in services.rules_tab(deck_id)] == [b]
    assert services.rule_delete_impact(deck_id, b) == services.rules.DeleteImpact((), 0)
    with pytest.raises(plans.RuleNotFoundError):
        services.delete_rule(deck_id, a)


def test_editor_options_service(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    services.add_opponent_tag(deck_id, "aggro", [KAYO_NAME])
    services.save_rule(deck_id, tag_rule_draft("A"), None)
    (row,) = services.rules_tab(deck_id)
    options = services.editor_options(deck_id, row.rule_id)
    assert options.opponent_tags == ("aggro", "Go first", "Go second")
    assert SINK in {o.key for o in options.cut_cards}
    assert "core" not in options.cut_tags
    assert row.matches.endswith("with a matchup")


def test_new_tag_rule_then_resolve_all_does_not_raise(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    services.add_opponent_tag(deck_id, "aggro", [KAYO_NAME])
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, deck_id)
        plans.create_matchup(session, deck, Matchup(hero=CardKey(KAYO_NAME)))
        session.commit()
    draft = rule_views.RuleDraft(opponent_tags=("aggro",))
    draft = rule_views.add_action(draft, "tag_swap")
    swap = draft.actions[0]
    assert isinstance(swap, rule_views.TagSwapDraft)
    for cut_tag in ("pitch:1", "no-card-has-this"):
        filled = dataclasses.replace(swap, cut_tag=cut_tag, add_tag="pitch:2")
        saved = rule_views.replace_action(draft, filled)
        assert services.save_rule(deck_id, saved, None) == ()
        with get_session(library.engine) as session:
            results = resolve_all(
                session, deck_id, library.cards, today=dt.date(2026, 11, 22)
            )
        assert [r.matchup.hero.name for r in results] == [KAYO_NAME]


# --- Hero rules on the matchup page (#20) -----------------------------------------


def _priorities(library: services.core.Library, deck_id: int) -> dict[str, int]:
    with get_session(library.engine) as session:
        rules = plans.list_rules(session, repo.get_deck(session, deck_id))
    return {r.id: r.priority for r in rules}


def _hero_rule_ids(deck_id: int, hero: str) -> list[str]:
    return [r.rule_id for r in services.matchup_rules(deck_id, pk(hero)).hero_rules]


def test_matchup_rules(library: services.core.Library, matchup_deck: int) -> None:
    services.create_matchup(matchup_deck, BRAVO_NAME)
    general = _general_ids(matchup_deck, 2)
    services.add_opponent_tag(matchup_deck, "aggro", [BRAVO_NAME])
    services.save_rule(matchup_deck, _hero_draft("Mine"), None, plan=pk(BRAVO_NAME))
    services.set_rule_enabled(matchup_deck, pk(BRAVO_NAME), general[0], enabled=False)
    view = services.matchup_rules(matchup_deck, pk(BRAVO_NAME))
    assert [r.title for r in view.hero_rules] == ["Mine"]
    assert [(r.rule_id, r.number, r.enabled) for r in view.general] == [
        (general[0], 1, False),
        (general[1], 2, True),
    ]
    assert view.general_total == 2
    with pytest.raises(plans.MatchupNotFoundError):
        services.matchup_rules(matchup_deck, pk(KAYO_NAME))


def test_save_hero_rule_new_goes_last(
    library: services.core.Library, matchup_deck: int
) -> None:
    services.create_matchup(matchup_deck, BRAVO_NAME)
    assert (
        services.save_rule(matchup_deck, _hero_draft("One"), None, plan=pk(BRAVO_NAME))
        == ()
    )
    assert (
        services.save_rule(matchup_deck, _hero_draft("Two"), None, plan=pk(BRAVO_NAME))
        == ()
    )
    view = services.matchup_rules(matchup_deck, pk(BRAVO_NAME))
    assert [r.title for r in view.hero_rules] == ["One", "Two"]
    stored = services.get_rule(matchup_deck, view.hero_rules[1].rule_id)
    assert stored.hero == CardKey(BRAVO_NAME)
    assert stored.condition is None
    assert stored.priority == 1
    assert services.save_rule(
        matchup_deck, rule_views.new_draft(), None, plan=pk(BRAVO_NAME)
    ) == ("Add at least one action.",)
    assert len(view.hero_rules) == 2


def test_save_hero_rule_edit_keeps_priority(
    library: services.core.Library, matchup_deck: int
) -> None:
    services.create_matchup(matchup_deck, BRAVO_NAME)
    services.save_rule(matchup_deck, _hero_draft("A"), None, plan=pk(BRAVO_NAME))
    services.save_rule(matchup_deck, _hero_draft("B"), None, plan=pk(BRAVO_NAME))
    first, second = _hero_rule_ids(matchup_deck, BRAVO_NAME)
    stored = services.get_rule(matchup_deck, first)
    edited = dataclasses.replace(rule_views.draft_from_rule(stored), name="A2")
    assert services.save_rule(matchup_deck, edited, first, plan=pk(BRAVO_NAME)) == ()
    after = services.get_rule(matchup_deck, first)
    assert (after.id, after.priority, after.name, after.hero) == (
        stored.id,
        stored.priority,
        "A2",
        CardKey(BRAVO_NAME),
    )
    assert _hero_rule_ids(matchup_deck, BRAVO_NAME) == [first, second]


def test_save_rule_refuses_other_scope(
    library: services.core.Library, matchup_deck: int
) -> None:
    services.create_matchup(matchup_deck, BRAVO_NAME)
    services.save_rule(matchup_deck, _hero_draft("Mine"), None, plan=pk(BRAVO_NAME))
    (mine,) = _hero_rule_ids(matchup_deck, BRAVO_NAME)
    (general,) = _general_ids(matchup_deck, 1)
    draft = tag_rule_draft("x")
    other = "This rule belongs to another scope."
    assert services.save_rule(matchup_deck, draft, mine, plan=pk(KAYO_NAME)) == (other,)
    assert services.save_rule(matchup_deck, draft, general, plan=pk(BRAVO_NAME)) == (
        other,
    )
    assert services.save_rule(matchup_deck, draft, mine) == (
        "Hero-specific rules are edited on the matchup page.",
    )
    assert services.get_rule(matchup_deck, mine).name == "Mine"


def test_move_hero_rule_reorders_only_its_scope(
    library: services.core.Library, matchup_deck: int
) -> None:
    services.create_matchup(matchup_deck, BRAVO_NAME)
    general = _general_ids(matchup_deck, 2)
    for name in ("A", "B", "C"):
        services.save_rule(matchup_deck, _hero_draft(name), None, plan=pk(BRAVO_NAME))
    _store(library, matchup_deck, _hero_rule(OWN_HERO_RULE, KAYO_NAME, priority=7))
    a, b, c = _hero_rule_ids(matchup_deck, BRAVO_NAME)
    before = _priorities(library, matchup_deck)
    services.move_rule(matchup_deck, c, -1, hero=BRAVO_NAME)
    assert _hero_rule_ids(matchup_deck, BRAVO_NAME) == [a, c, b]
    services.move_rule(matchup_deck, a, -1, hero=BRAVO_NAME)  # first: unchanged
    assert _hero_rule_ids(matchup_deck, BRAVO_NAME) == [a, c, b]
    after = _priorities(library, matchup_deck)
    for rule_id in (*general, OWN_HERO_RULE):
        assert after[rule_id] == before[rule_id]
    with pytest.raises(plans.RuleNotFoundError):
        services.move_rule(matchup_deck, general[0], 1, hero=BRAVO_NAME)
    with pytest.raises(plans.RuleNotFoundError):
        services.move_rule(matchup_deck, a, 1)


def test_hero_rule_changes_resolved_matchup(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    page = services.matchup_page(clean_deck, pk(BRAVO_NAME))
    assert page is not None
    assert page.result is not None
    assert (page.result.outs, page.result.ins) == ((), ())
    draft = rule_views.add_action(rule_views.new_draft(), "concrete_swap")
    swap = draft.actions[0]
    assert isinstance(swap, rule_views.ConcreteSwapDraft)
    out_key, in_key = FILLERS[0], SIDE_FILLERS[0]
    filled = dataclasses.replace(
        swap,
        outs=(rule_views.SwapRow(90, out_key, 1),),
        ins=(rule_views.SwapRow(91, in_key, 1),),
    )
    draft = rule_views.replace_action(draft, filled)
    assert services.save_rule(clean_deck, draft, None, plan=pk(BRAVO_NAME)) == ()
    page = services.matchup_page(clean_deck, pk(BRAVO_NAME))
    assert page is not None
    assert page.result is not None
    assert page.result.outs == ((1, out_key),)
    assert page.result.ins == ((1, in_key),)


# --- A hero rule saved after its matchup is gone (#110) ----------------------------

LIGHTNING_HERO = CardKey("Test Hero, Lightning")


WALL, GUARDIAN = CardKey("@tag:Wall"), CardKey("@class:guardian")


LIGHTNING = CardKey("@talent:lightning")


GONE_PLANS = (
    PlanKey(CardKey(BRAVO_NAME)),
    PlanKey(CardKey(BRAVO_NAME), PlanKind.FIRST),
    PlanKey(CardKey(BRAVO_NAME), PlanKind.SECOND),
    PlanKey(CardKey(BRAVO_NAME), PlanKind.CUSTOM, "Grind"),
    PlanKey(GUARDIAN),
    PlanKey(LIGHTNING),
    PlanKey(WALL),
    PlanKey(GUARDIAN, PlanKind.FIRST),
)


@pytest.fixture
def talent_library(
    monkeypatch: pytest.MonkeyPatch, engine: Engine, clean_db: CardDatabase
) -> services.core.Library:
    """Point the services at ``clean_db`` plus a hero with a talent."""
    hero = make_card(
        LIGHTNING_HERO.name,
        Pitch.WHITE,
        types=frozenset({"hero"}),
        talents=frozenset({"lightning"}),
    )
    cards = {card.key: card for card in clean_db} | {LIGHTNING_HERO: hero}
    found = services.core.Library(engine, CardDatabase(cards, version=clean_db.version))
    monkeypatch.setattr(services.core, "library", lambda: found)
    return found


def _make_plan(deck_id: int, plan: PlanKey) -> None:
    """Create the plan, after the plain matchup of its hero or target."""
    if plan.hero == WALL:
        services.add_opponent_tag(deck_id, "Wall", [BRAVO_NAME])
    if parse_target(plan.hero.name) is None:
        services.create_matchup(deck_id, plan.hero.name)
    else:
        services.create_target(deck_id, plan.hero.name)
    if plan.kind is not PlanKind.PLAIN:
        services.create_variant(deck_id, plan, [])


def _stored_rules(library: services.core.Library, deck_id: int) -> tuple[Rule, ...]:
    with get_session(library.engine) as session:
        return plans.list_rules(session, repo.get_deck(session, deck_id))


@pytest.mark.parametrize("plan", GONE_PLANS, ids=str)
def test_new_rule_of_a_deleted_matchup_is_not_saved(
    talent_library: services.core.Library, clean_deck: int, plan: PlanKey
) -> None:
    """Every kind of matchup, with or without a sibling plan left (#110)."""
    _make_plan(clean_deck, plan)
    services.delete_matchup(clean_deck, plan)
    with pytest.raises(plans.MatchupNotFoundError):
        services.save_rule(clean_deck, _hero_draft("Late"), None, plan=plan)
    assert _stored_rules(talent_library, clean_deck) == ()


def test_new_rule_of_a_renamed_variant_is_not_saved(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    plan = PlanKey(CardKey(BRAVO_NAME), PlanKind.CUSTOM, "Grind")
    _make_plan(clean_deck, plan)
    services.rename_variant(clean_deck, plan, "Slow")
    with pytest.raises(plans.MatchupNotFoundError):
        services.save_rule(clean_deck, _hero_draft("Late"), None, plan=plan)
    assert _stored_rules(clean_library, clean_deck) == ()


@pytest.mark.parametrize(
    ("gone", "kept"),
    [(CardKey(BRAVO_NAME), GUARDIAN), (GUARDIAN, CardKey(BRAVO_NAME))],
    ids=["hero under a class", "class over a hero"],
)
def test_covering_matchup_does_not_take_a_deleted_ones_rule(
    clean_library: services.core.Library, clean_deck: int, gone: CardKey, kept: CardKey
) -> None:
    for key in (gone, kept):
        _make_plan(clean_deck, PlanKey(key))
    services.delete_matchup(clean_deck, PlanKey(gone))
    with pytest.raises(plans.MatchupNotFoundError):
        services.save_rule(clean_deck, _hero_draft("Late"), None, plan=PlanKey(gone))
    assert _stored_rules(clean_library, clean_deck) == ()


def test_shared_rule_edit_survives_the_open_plans_delete(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    """Owner decision (#110): the rule still has a plan, so the edit is kept."""
    plain, first = pk(BRAVO_NAME), PlanKey(CardKey(BRAVO_NAME), PlanKind.FIRST)
    services.create_matchup(clean_deck, BRAVO_NAME)
    services.save_rule(clean_deck, _hero_draft("Shared"), None, plan=plain)
    (shared,) = _hero_ids(clean_deck, plain)
    services.create_variant(clean_deck, first, [shared])
    services.delete_matchup(clean_deck, first)
    assert services.save_rule(clean_deck, _hero_draft("New"), shared, plan=first) == ()
    (rule,) = _stored_rules(clean_library, clean_deck)
    assert (rule.id, rule.name) == (shared, "New")


def test_new_rule_of_a_renamed_tag_matchup_is_not_saved(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    _make_plan(clean_deck, PlanKey(WALL))
    services.rename_opponent_tag(clean_deck, "Wall", "Fort")
    with pytest.raises(plans.MatchupNotFoundError):
        services.save_rule(clean_deck, _hero_draft("Late"), None, plan=PlanKey(WALL))
    assert _stored_rules(clean_library, clean_deck) == ()


def test_matchup_rules_of_a_hero_gone_from_the_card_data(
    monkeypatch: pytest.MonkeyPatch,
    session: Session,
    clean_library: services.core.Library,
    clean_deck: int,
) -> None:
    bravo = CardKey(BRAVO_NAME)
    services.create_matchup(clean_deck, BRAVO_NAME)
    services.add_opponent_tag(clean_deck, "aggro", [BRAVO_NAME])
    action = AddCut(key=FILLERS[0], delta=-1)
    ids = [f"00000000-0000-4000-8000-0000000000c{n}" for n in range(3)]
    rules = (
        Rule(id=ids[0], scope=HeroScope(hero=bravo), actions=(action,), priority=0),
        Rule(
            id=ids[1],
            scope=GENERAL,
            condition=Condition(opponent_tags=frozenset({"aggro"})),
            actions=(action,),
            priority=0,
        ),
        Rule(
            id=ids[2],
            scope=GENERAL,
            condition=Condition(classes_talents=frozenset({"guardian"})),
            actions=(action,),
            priority=1,
        ),
    )
    deck = repo.get_deck(session, clean_deck)
    for rule in rules:
        plans.save_rule(session, deck, rule)
    session.commit()
    lose_cards(monkeypatch, clean_library, bravo)
    view = services.matchup_rules(clean_deck, pk(BRAVO_NAME))
    assert [row.rule_id for row in view.hero_rules] == [ids[0]]
    assert [row.rule_id for row in view.general] == [ids[1]]
    assert view.general_total == 2
