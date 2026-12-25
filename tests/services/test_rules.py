"""Tests of the rule services: general rules and the hero rules of a matchup."""

import datetime as dt
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.rules import (
    RulePair,
    Side,
)
from fab_sideboard_companion.services.matchups import set_rule_enabled
from fab_sideboard_companion.services.rules import delete_rule
from fab_sideboard_companion.services.views import rule_views
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.db import get_session
from fab_sideboard_companion.store.resolution import resolve_all
from tests.factories import FILLERS, SIDE_FILLERS
from tests.services.services_helpers import (
    BRAVO_NAME,
    KAYO_NAME,
    _general_ids,
    _hero_draft,
    create_matchup,
    general_rules,
    hero_rules,
    import_new,
    pk,
    save_rule,
    tag_rule_draft,
)

if TYPE_CHECKING:
    from collections.abc import Callable


# --- General rules ------------------------------------------------------------------


def test_move_rule_up_and_down(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    for name in ("A", "B", "C"):
        save_rule(deck_id, tag_rule_draft(name))
    a, b, c = (r.id for r in general_rules(deck_id))

    def order() -> list[str]:
        return [r.id for r in general_rules(deck_id)]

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


def test_delete_rule_goes_with_its_pair(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    save_rule(deck_id, tag_rule_draft("A"))
    save_rule(deck_id, tag_rule_draft("B"))
    a, b = (r.id for r in general_rules(deck_id))
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, deck_id)
        matchup = Matchup(hero=CardKey(KAYO_NAME), disabled_rule_ids=frozenset({a}))
        plans.create_matchup(session, deck, matchup)
        plans.acknowledge_pair(session, deck, RulePair.of(a, b))
        session.commit()
    delete_rule(deck_id, a)
    assert [r.id for r in general_rules(deck_id)] == [b]
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, deck_id)
        assert plans.load_pair_acks(session, deck) == frozenset()
    with pytest.raises(plans.RuleNotFoundError):
        delete_rule(deck_id, a)


def test_new_tag_rule_then_resolve_all_does_not_raise(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    services.add_opponent_tag(deck_id, "aggro", [KAYO_NAME])
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, deck_id)
        plans.create_matchup(session, deck, Matchup(hero=CardKey(KAYO_NAME)))
        session.commit()
    for cut_tag in ("pitch:1", "no-card-has-this"):
        draft = rule_views.RuleDraft(
            opponent_tags=("aggro",),
            lines=(
                rule_views.LineDraft(1, Side.REMOVE, tag_line=True, tag=cut_tag),
                rule_views.LineDraft(2, Side.ADD, tag_line=True, tag="pitch:2"),
            ),
            next_uid=3,
        )
        save_rule(deck_id, draft)
        with get_session(library.engine) as session:
            results = resolve_all(
                session, deck_id, library.cards, today=dt.date(2026, 11, 22)
            )
        assert [r.matchup.hero.name for r in results] == [KAYO_NAME]


# --- Hero rules on the matchup page -----------------------------------------------


def test_hero_rules_of_a_matchup(
    library: services.core.Library, matchup_deck: int
) -> None:
    create_matchup(matchup_deck, BRAVO_NAME)
    general = _general_ids(matchup_deck, 2)
    services.add_opponent_tag(matchup_deck, "aggro", [BRAVO_NAME])
    save_rule(matchup_deck, _hero_draft("Mine"), plan=pk(BRAVO_NAME))
    set_rule_enabled(matchup_deck, pk(BRAVO_NAME), general[0], enabled=False)
    assert [r.name for r in hero_rules(matchup_deck, pk(BRAVO_NAME))] == ["Mine"]
    assert [r.id for r in general_rules(matchup_deck)] == general


def test_hero_rule_changes_resolved_matchup(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    create_matchup(clean_deck, BRAVO_NAME)
    page = services.matchup_page(clean_deck, pk(BRAVO_NAME))
    assert page is not None
    assert page.result is not None
    assert (page.result.outs, page.result.ins) == ((), ())
    out_key, in_key = FILLERS[0], SIDE_FILLERS[0]
    draft = rule_views.RuleDraft(
        lines=(
            rule_views.LineDraft(90, Side.REMOVE, key=out_key),
            rule_views.LineDraft(91, Side.ADD, key=in_key),
        ),
        next_uid=92,
    )
    save_rule(clean_deck, draft, plan=pk(BRAVO_NAME))
    page = services.matchup_page(clean_deck, pk(BRAVO_NAME))
    assert page is not None
    assert page.result is not None
    assert page.result.outs == ((1, out_key),)
    assert page.result.ins == ((1, in_key),)
