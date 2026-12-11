"""Tests of matchup variants, archived matchups and class or tag matchups."""

import dataclasses

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.changes.card_update import CardUpdateSummary, MovedDeck
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import MatchupStatus, NoticeKind, PlanKind
from fab_sideboard_companion.domain.matchup import PlanKey
from fab_sideboard_companion.domain.rules import Side
from fab_sideboard_companion.services.views import rule_views
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.db import get_session
from tests.factories import FILLERS, SOON_HERO
from tests.services.services_helpers import (
    BEFORE_RELEASES,
    BRAVO_NAME,
    DORI_NAME,
    _clean_deck_in,
    _hero_draft,
    _hero_ids,
    _on,
    _tab,
    pk,
)

# --- Archived and variant matchups ---------------------------------------------------


def test_archived_rows_not_counted(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    services.create_matchup(clean_deck, DORI_NAME)
    key = CardKey(BRAVO_NAME)
    with get_session(clean_library.engine) as session:
        deck = repo.get_deck(session, clean_deck)
        plans.set_archived(session, deck, key, archived=True)
        plans.add_notices(session, deck, NoticeKind.ARCHIVED, [key])
        plans.add_notices(session, deck, NoticeKind.SUGGESTED, [CardKey("Nobody")])
        session.commit()
    view = services.matchups_tab(clean_deck)
    assert view is not None
    assert [row.plan.hero.name for row in view.rows] == [DORI_NAME]
    assert sum(view.counts.values()) == 1
    assert [row.plan.hero.name for row in view.archived] == [BRAVO_NAME]
    assert view.archived[0].reason == "archived"  # no live reason: legal here
    assert view.suggested == ()  # a suggestion for a hero that isn't open drops
    services.dismiss_matchup_notices(clean_deck)
    after = services.matchups_tab(clean_deck)
    assert after is not None
    assert after.archive_notices == ()


def test_archived_page_names_why_and_needs_no_attention(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    with get_session(clean_library.engine) as session:
        deck = repo.get_deck(session, clean_deck)
        plans.set_archived(session, deck, CardKey(BRAVO_NAME), archived=True)
        session.commit()
    page = services.matchup_page(clean_deck, pk(BRAVO_NAME))
    assert page is not None
    assert page.status is MatchupStatus.ARCHIVED
    assert page.archived_reason == "archived"
    assert page.reasons == ()
    services.create_matchup(clean_deck, DORI_NAME)
    live = services.matchup_page(clean_deck, pk(DORI_NAME))
    assert live is not None
    assert live.archived_reason is None


def test_archive_notice_keeps_the_summary_from_fading(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    summary = CardUpdateSummary(
        from_version="v1",
        to_version="v2",
        cards=None,
        moved=(clean_deck,),
        unflagged_decks=(MovedDeck(deck_id=clean_deck, name="D", archived=("X",)),),
    )
    with get_session(clean_library.engine) as session:
        repo.set_card_update_summary(session, summary.model_dump_json())
        session.commit()
    assert services.take_quiet_card_update() is None
    assert services.pending_card_update() is not None


def test_create_selected_clears_the_suggestion_but_one_create_does_not(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    with get_session(clean_library.engine) as session:
        deck = repo.get_deck(session, clean_deck)
        plans.add_notices(session, deck, NoticeKind.SUGGESTED, [CardKey(DORI_NAME)])
        session.commit()
    services.create_matchup(clean_deck, BRAVO_NAME)  # an unrelated single create
    view = services.matchups_tab(clean_deck)
    assert view is not None
    assert [entry.hero for entry in view.suggested] == [DORI_NAME]
    assert services.create_selected(clean_deck, [BRAVO_NAME]) == []  # has one already
    after = services.matchups_tab(clean_deck)
    assert after is not None
    assert after.suggested == ()  # Create selected clears the whole suggestion


def test_delete_variant_keeps_shared_rules(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    plain, first = pk(BRAVO_NAME), PlanKey(CardKey(BRAVO_NAME), PlanKind.FIRST)
    assert services.save_rule(clean_deck, _hero_draft("Shared"), None, plan=plain) == ()
    (shared,) = _hero_ids(clean_deck, plain)
    services.create_variant(clean_deck, first, [shared])
    assert services.save_rule(clean_deck, _hero_draft("Own"), None, plan=first) == ()
    rows = services.matchup_rules(clean_deck, first).hero_rules
    assert [(r.title, r.enabled, r.shared) for r in rows] == [
        ("Shared", True, "Also on in: Matchup"),
        ("Own", True, ""),
    ]
    off = services.matchup_rules(clean_deck, plain).hero_rules[1]
    assert (off.enabled, off.shared) == (False, "On in: Going first")
    assert services.rule_delete_impact(clean_deck, shared).on_in == (plain, first)
    impact = services.matchup_delete_impact(clean_deck, first)
    assert (impact.hero_rules, impact.last) == (1, False)
    services.delete_matchup(clean_deck, first)
    assert _hero_ids(clean_deck, plain) == [shared]


# --- Class and tag matchups -----------------------------------------------------


def test_target_matchup_tab_dialog_and_page(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    services.add_opponent_tag(clean_deck, "Wall", [BRAVO_NAME])
    services.create_matchup(clean_deck, DORI_NAME)
    options = {o.name: o for o in services.target_options(clean_deck)}
    guardian = options["@class:guardian"]
    assert guardian.label == "Guardian (class)"
    assert guardian.heroes
    assert options["@tag:Wall"].covers.startswith("Covers 1 hero: ")
    services.create_target(clean_deck, "@tag:Wall")
    services.create_target(clean_deck, "@class:guardian")
    with pytest.raises(ValueError, match="already"):
        services.create_target(clean_deck, "@tag:Wall")
    assert "@tag:Wall" not in {o.name for o in services.target_options(clean_deck)}

    view = services.matchups_tab(clean_deck)
    assert view is not None
    assert [(r.label, r.marker) for r in view.rows] == [
        (view.rows[0].label, ""),
        ("Guardian", "class"),
        ("Wall", "tag"),
    ]
    assert view.rows[0].plan.hero.name == DORI_NAME
    assert view.rows[2].covers == "covers 1 hero"
    covered = {row.hero: row.by for row in view.covered}
    assert covered[BRAVO_NAME] == "Guardian, Wall"
    assert BRAVO_NAME not in [e.hero for e in view.not_started]

    page = services.matchup_page(clean_deck, PlanKey(CardKey("@tag:Wall")))
    assert page is not None
    assert page.title.endswith("vs. Wall")
    assert page.full_name is None
    assert page.target is not None
    assert (page.target.marker, page.target.heading) == ("tag", "Covers 1 hero")
    (line,) = page.target.heroes
    assert not line.own
    tags = services.tags_view(clean_deck)
    assert tags is not None

    # Without a hero the tag stays, because the matchup uses it.
    services.set_opponent_heroes(clean_deck, "Wall", [])
    tags = services.tags_view(clean_deck)
    assert tags is not None
    (wall,) = (t for t in tags.opponent.tags if t.tag == "Wall")
    assert wall.targeted
    page = services.matchup_page(clean_deck, PlanKey(CardKey("@tag:Wall")))
    assert page is not None
    assert page.target is not None
    assert page.target.empty_text == "Covers no hero yet. Tag heroes on the Tags tab."


def test_target_rule_delete_impact(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    services.create_target(clean_deck, "@class:guardian")
    plan = PlanKey(CardKey("@class:guardian"))
    draft = rule_views.add_line(rule_views.new_draft(), Side.REMOVE)
    draft = rule_views.replace_line(
        draft, dataclasses.replace(draft.lines[0], key=FILLERS[0])
    )
    assert services.save_rule(clean_deck, draft, None, plan=plan) == ()
    (row,) = services.matchup_rules(clean_deck, plan).hero_rules
    assert services.rule_delete_impact(clean_deck, row.rule_id).opponent == (
        "this target"
    )


def test_target_variant(clean_library: services.core.Library, clean_deck: int) -> None:
    services.create_target(clean_deck, "@class:guardian")
    key = CardKey("@class:guardian")
    options = services.variant_options(clean_deck, key.name)
    assert options.label == "Guardian (class)"
    first = PlanKey(key, PlanKind.FIRST)
    services.create_variant(clean_deck, first, [])
    page = services.matchup_page(clean_deck, first)
    assert page is not None
    assert page.plans == (PlanKey(key), first)
    assert page.shown == "Guardian — Going first"


def test_covered_is_empty_without_a_covering_target(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    view = _tab(clean_deck)
    assert view.covered == ()
    assert view.all_started_text == "Every released hero has a matchup."
    services.add_opponent_tag(clean_deck, "Aaa", [DORI_NAME])
    services.create_target(clean_deck, "@tag:Aaa")
    view = _tab(clean_deck)
    assert view.all_started_text.endswith("or is covered by one.")
    # Targets sort among the heroes by their name, not after them.
    assert next(row.label for row in view.rows) == "Aaa"


def test_new_target_drops_its_heroes_from_the_banner(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    with get_session(clean_library.engine) as session:
        deck = repo.get_deck(session, clean_deck)
        plans.add_notices(session, deck, NoticeKind.SUGGESTED, [CardKey(BRAVO_NAME)])
        session.commit()
    assert [entry.hero for entry in _tab(clean_deck).suggested] == [BRAVO_NAME]
    services.create_target(clean_deck, "@class:guardian")
    assert _tab(clean_deck).suggested == ()


def test_unreleased_covered_hero_stays_listed(
    monkeypatch: pytest.MonkeyPatch, unreleased_library: services.core.Library
) -> None:
    _on(monkeypatch, BEFORE_RELEASES)
    deck_id = _clean_deck_in(unreleased_library)
    services.add_opponent_tag(deck_id, "Wall", [SOON_HERO.name])
    services.create_target(deck_id, "@tag:Wall")
    for show in (True, False):
        services.set_show_unreleased(on=show)
        view = _tab(deck_id)
        assert [row.hero for row in view.covered] == [SOON_HERO.name]
        assert SOON_HERO.name not in {row.hero for row in view.unreleased}
