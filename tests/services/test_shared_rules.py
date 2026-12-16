"""Tests of the shared rules page service and the suggestion previews by key."""

from typing import TYPE_CHECKING

from fab_sideboard_companion import services
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.services.matchups import set_rule_enabled
from fab_sideboard_companion.services.rules import save_rule
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.db import get_session
from tests.services.services_helpers import (
    BRAVO_NAME,
    DORI_NAME,
    KAYO_NAME,
    general_rules,
    import_new,
    swap_deck,
    tag_rule_draft,
)

if TYPE_CHECKING:
    from collections.abc import Callable

NEW_RULE = "00000000-0000-4000-8000-00000000ffff"


def _deck_with_rules(
    library: services.core.Library, text_export: Callable[..., str]
) -> tuple[int, list[str]]:
    deck_id = import_new(text_export())
    services.add_opponent_tag(deck_id, "aggro", [KAYO_NAME])
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, deck_id)
        for hero in (KAYO_NAME, BRAVO_NAME):
            plans.create_matchup(session, deck, Matchup(hero=CardKey(hero)))
        session.commit()
    for name in ("A", "B"):
        assert save_rule(deck_id, tag_rule_draft(name), None) == ()
    return deck_id, [r.id for r in general_rules(deck_id)]


def test_page_lists_rules_in_order_with_their_reach(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id, (first, second) = _deck_with_rules(library, text_export)
    page = services.shared_rules_view(deck_id)
    assert [r.rule_id for r in page.rules] == [first, second]
    assert [(r.plan.hero.name, r.on) for r in page.rules[0].reach] == [
        (KAYO_NAME, True)
    ]
    assert page.groups == (("aggro", (KAYO_NAME,)),)
    assert KAYO_NAME in page.hero_options
    services.move_rule(deck_id, second, -1)
    moved = services.shared_rules_view(deck_id)
    assert [r.rule_id for r in moved.rules] == [second, first]


def test_switching_a_rule_off_shows_in_the_reach(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id, (first, _) = _deck_with_rules(library, text_export)
    plan = services.shared_rules_view(deck_id).rules[0].reach[0].plan
    set_rule_enabled(deck_id, plan, first, enabled=False)
    assert not services.shared_rules_view(deck_id).rules[0].reach[0].on


def test_edit_changes_who_and_counts(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id, (first, _) = _deck_with_rules(library, text_export)
    who = services.Who(heroes=frozenset({BRAVO_NAME}))
    assert services.edit_shared_rule(deck_id, first, who, {0: 2}) == ()
    rule = services.shared_rules_view(deck_id).rules[0]
    assert rule.heroes == (BRAVO_NAME,)
    assert rule.opponent_tags == ()
    assert [line.count for line in rule.lines] == [2]
    assert [r.plan.hero.name for r in rule.reach] == [BRAVO_NAME]


def test_edit_without_anyone_is_refused_and_writes_nothing(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id, (first, _) = _deck_with_rules(library, text_export)
    messages = services.edit_shared_rule(deck_id, first, services.Who(), {0: 3})
    assert messages == ("Add an opponent tag or a class or talent.",)
    rule = services.shared_rules_view(deck_id).rules[0]
    assert (rule.opponent_tags, [line.count for line in rule.lines]) == (
        ("aggro",),
        [1],
    )


def test_reach_of_an_unsaved_condition(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id, _ = _deck_with_rules(library, text_export)
    legal = services.shared_rules_view(deck_id).group_hero_options[0]
    found = services.reach_of(deck_id, services.Who(heroes=frozenset({legal})))
    assert found == (legal,)
    assert services.reach_of(deck_id, services.Who()) == ()


def test_preview_by_key_of_a_missing_suggestion_is_none(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id, _ = _deck_with_rules(library, text_export)
    assert services.preview_by_key(deck_id, "nope", "x", None) is None


def test_repeated_swap_is_previewed_and_applied_by_key(
    clean_library: services.core.Library,
) -> None:
    deck_id = swap_deck(clean_library)
    offered = [o.row for e in services.suggestion_entries(deck_id) for o in e.offers]
    # "You take out" before "You bring in".
    rows = sorted(
        (r for r in offered if "matchups" in r.text[-1].text),
        key=lambda r: r.text[0].text,
        reverse=True,
    )
    assert [r.text[0].text for r in rows] == ["You take out 1 ", "You bring in 1 "]
    found = services.preview_by_key(deck_id, rows[1].key, NEW_RULE, None)
    assert found is not None
    shown, view = found
    assert view.title == "Make it one rule: +1 Side Filler 0 (red)"
    services.apply_suggestion(deck_id, shown, frozenset())
    after = services.shared_rules_view(deck_id)
    (rule,) = (r for r in after.rules if r.rule_id == NEW_RULE)
    assert rule.is_swap
    assert sorted(rule.heroes) == sorted((BRAVO_NAME, DORI_NAME, KAYO_NAME))
