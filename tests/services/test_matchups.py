"""Tests of the matchup services: writes and read views."""

import datetime as dt
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import event
from sqlmodel import delete

from fab_sideboard_companion import services
from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import (
    FlagLevel,
    Format,
    MatchupStatus,
    Pitch,
    TurnOrder,
)
from fab_sideboard_companion.domain.hero_names import HeroAliases
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.rules import HeroScope, Rule, RulePair
from fab_sideboard_companion.engine.stacking import STACKING
from fab_sideboard_companion.engine.validate import (
    MATCH_DECK_OVER,
    MATCH_DECK_TOO_SMALL,
)
from fab_sideboard_companion.services.matchups import (
    matchup_delete_impact,
    set_rule_enabled,
)
from fab_sideboard_companion.services.views import matchup_views
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.db import get_session
from fab_sideboard_companion.store.models import DeckVersion
from tests.factories import (
    FILLERS,
    FUTURE_DATE,
    FUTURE_HERO,
    SAMPLE_HERO,
    SIDE_FILLERS,
    SOON_DATE,
    SOON_HERO,
    SPARE_HEAD,
    UNDATED_HERO,
    cc_legal_heroes,
    clean_decklist,
    cut,
    make_card,
    put,
)
from tests.services.services_helpers import (
    BEFORE_RELEASES,
    BRAVO_NAME,
    DORI_NAME,
    HERO,
    HERO_RULE_A,
    KANO_NAME,
    OWN_HERO_RULE,
    SCURV_NAME,
    _banned,
    _clean_deck_in,
    _general_ids,
    _hero_rule,
    _living_legend_deck,
    _on,
    _sage_deck,
    _store,
    _tab,
    _warn,
    create_matchup,
    lose_cards,
    pk,
)

if TYPE_CHECKING:
    from sqlalchemy import Engine


# --- Matchup writes ---------------------------------------------------------------

HERO_RULE_B = "01968a2e-4c1d-7a3b-9f00-0123456789bb"


MISSING_RULE = "01968a2e-4c1d-7a3b-9f00-0123456789ff"


def _matchup(library: services.core.Library, deck_id: int, hero: str) -> Matchup:
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, deck_id)
        found = plans.get_matchup(session, deck, pk(hero))
    assert found is not None
    return found


def test_set_turn_order_default(
    library: services.core.Library, matchup_deck: int
) -> None:
    services.set_turn_order_default(matchup_deck, TurnOrder.SECOND)
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, matchup_deck)
        assert deck.turn_order_default is TurnOrder.SECOND


def test_create_matchup_adds_empty_matchup(
    library: services.core.Library, matchup_deck: int
) -> None:
    create_matchup(matchup_deck, BRAVO_NAME)
    expected = Matchup(hero=CardKey(BRAVO_NAME))
    assert _matchup(library, matchup_deck, BRAVO_NAME) == expected


def test_create_matchup_refuses_existing_or_illegal_hero(
    library: services.core.Library, matchup_deck: int
) -> None:
    create_matchup(matchup_deck, BRAVO_NAME)
    with pytest.raises(ValueError, match="not a hero"):
        create_matchup(matchup_deck, BRAVO_NAME)
    with pytest.raises(ValueError, match="not a hero"):
        create_matchup(matchup_deck, "Sink Below")


def test_sage_matchup_created_and_resolved(sage_library: services.core.Library) -> None:
    deck_id = _sage_deck(sage_library)
    create_matchup(deck_id, KANO_NAME)
    services.set_note(deck_id, pk(KANO_NAME), "Block early.")
    tab = services.matchups_tab(deck_id)
    assert tab is not None
    assert tab.message is None
    assert [row.plan.hero.name for row in tab.rows] == [KANO_NAME]
    assert SCURV_NAME in [e.hero for e in tab.not_started]
    assert KANO_NAME not in [e.hero for e in tab.not_started]
    page = services.matchup_page(deck_id, pk(KANO_NAME))
    assert page is not None
    assert page.message is None
    assert page.status is MatchupStatus.READY
    assert page.result is not None
    assert page.flags is not None
    assert page.flags.open == ()


def test_the_queries_do_not_grow_with_the_matchups(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    ran: list[object] = []
    event.listen(
        clean_library.engine, "before_cursor_execute", lambda *args: ran.append(args[2])
    )

    def queries() -> tuple[int, int]:
        ran.clear()
        assert services.matchup_page(clean_deck, pk(DORI_NAME)) is not None
        page = len(ran)
        assert services.matchups_tab(clean_deck) is not None
        return page, len(ran) - page

    create_matchup(clean_deck, DORI_NAME)
    one = queries()
    others = [
        card.key.name
        for card in clean_library.cards.heroes(Format.CC)
        if card.key.name != DORI_NAME
    ]
    assert len(others) > 1
    services.create_matchups(clean_deck, others)
    assert queries() == one


def test_matchup_page_unknown_hero_on_sage_deck_raises(
    sage_library: services.core.Library,
) -> None:
    deck_id = _sage_deck(sage_library)
    with pytest.raises(plans.MatchupNotFoundError):
        services.matchup_page(deck_id, pk(KANO_NAME))


def test_matchup_page_sage_has_no_fat_deck_option(
    sage_library: services.core.Library,
) -> None:
    deck_id = _sage_deck(sage_library)
    create_matchup(deck_id, KANO_NAME)
    page = services.matchup_page(deck_id, pk(KANO_NAME))
    assert page is not None
    assert not page.fat_deck_option


def test_matchup_page_cc_has_fat_deck_option(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    create_matchup(clean_deck, BRAVO_NAME)
    page = services.matchup_page(clean_deck, pk(BRAVO_NAME))
    assert page is not None
    assert page.fat_deck_option


def test_living_legend_matchup_can_be_a_fat_deck(
    clean_library: services.core.Library,
) -> None:
    with get_session(clean_library.engine) as session:
        deck = repo.create_deck(
            session,
            name="Legends",
            deck_format=Format.LL,
            decklist=clean_decklist(clean_library.cards),
            card_db_version="sample-1",
        )
        session.commit()
        deck_id = deck.id
    assert deck_id is not None
    create_matchup(deck_id, BRAVO_NAME)
    page = services.matchup_page(deck_id, pk(BRAVO_NAME))
    assert page is not None
    assert page.fat_deck_option
    services.set_fat_deck(deck_id, pk(BRAVO_NAME), fat=True)
    assert _matchup(clean_library, deck_id, BRAVO_NAME).fat_deck


def test_set_fat_deck_refused_for_sage(sage_library: services.core.Library) -> None:
    deck_id = _sage_deck(sage_library)
    create_matchup(deck_id, KANO_NAME)
    with pytest.raises(ValueError, match="Silver Age has no fat-deck matchups"):
        services.set_fat_deck(deck_id, pk(KANO_NAME), fat=True)
    assert not _matchup(sage_library, deck_id, KANO_NAME).fat_deck
    services.set_fat_deck(deck_id, pk(KANO_NAME), fat=False)


def test_matchup_page_shows_illegal_hero_error(
    monkeypatch: pytest.MonkeyPatch,
    clean_library: services.core.Library,
    clean_deck: int,
) -> None:
    create_matchup(clean_deck, DORI_NAME)
    services.set_note(clean_deck, pk(DORI_NAME), "Block early.")
    _banned(monkeypatch, clean_library, DORI_NAME, Format.CC)
    page = services.matchup_page(clean_deck, pk(DORI_NAME))
    assert page is not None
    assert page.status is MatchupStatus.NEEDS_ATTENTION
    assert page.flags is not None
    (error,) = page.flags.open
    assert (error.level, error.kind) == (FlagLevel.ERROR, matchup_views.KIND_ERROR)
    assert error.message == f"Opponent hero {DORI_NAME} is banned in CC"
    tab = services.matchups_tab(clean_deck)
    assert tab is not None
    assert [row.status for row in tab.rows] == [MatchupStatus.NEEDS_ATTENTION]


def test_matchup_settings_round_trip(
    library: services.core.Library, matchup_deck: int
) -> None:
    create_matchup(matchup_deck, BRAVO_NAME)
    services.set_matchup_turn_order(matchup_deck, pk(BRAVO_NAME), TurnOrder.FIRST)
    services.set_note(matchup_deck, pk(BRAVO_NAME), "note")
    services.set_fat_deck(matchup_deck, pk(BRAVO_NAME), fat=True)
    found = _matchup(library, matchup_deck, BRAVO_NAME)
    assert (found.turn_order, found.note, found.fat_deck) == (
        TurnOrder.FIRST,
        "note",
        True,
    )
    services.set_matchup_turn_order(matchup_deck, pk(BRAVO_NAME), None)
    services.set_fat_deck(matchup_deck, pk(BRAVO_NAME), fat=False)
    found = _matchup(library, matchup_deck, BRAVO_NAME)
    assert (found.turn_order, found.fat_deck) == (None, False)
    with pytest.raises(plans.MatchupNotFoundError):
        services.set_note(matchup_deck, pk("Nobody"), "x")


def test_set_note_saves_as_typed(
    library: services.core.Library, matchup_deck: int
) -> None:
    create_matchup(matchup_deck, BRAVO_NAME)
    text = "  line one\n\nline two \n"
    services.set_note(matchup_deck, pk(BRAVO_NAME), text)
    assert _matchup(library, matchup_deck, BRAVO_NAME).note == text


def test_set_rule_enabled_toggles_disabled_set(
    library: services.core.Library, matchup_deck: int
) -> None:
    (rule_id,) = _general_ids(matchup_deck, 1)
    create_matchup(matchup_deck, BRAVO_NAME)
    set_rule_enabled(matchup_deck, pk(BRAVO_NAME), rule_id, enabled=False)
    disabled = _matchup(library, matchup_deck, BRAVO_NAME).disabled_rule_ids
    assert disabled == {rule_id}
    set_rule_enabled(matchup_deck, pk(BRAVO_NAME), rule_id, enabled=True)
    disabled = _matchup(library, matchup_deck, BRAVO_NAME).disabled_rule_ids
    assert disabled == frozenset()


def test_set_rule_enabled_unknown_rule(
    library: services.core.Library, matchup_deck: int
) -> None:
    create_matchup(matchup_deck, BRAVO_NAME)
    with pytest.raises(plans.RuleNotFoundError):
        set_rule_enabled(matchup_deck, pk(BRAVO_NAME), MISSING_RULE, enabled=False)


def test_acknowledge_and_withdraw_fingerprint(
    library: services.core.Library, matchup_deck: int
) -> None:
    create_matchup(matchup_deck, BRAVO_NAME)
    fingerprint = "a" * 64
    services.acknowledge(matchup_deck, pk(BRAVO_NAME), fingerprint)
    services.acknowledge(matchup_deck, pk(BRAVO_NAME), fingerprint)
    found = _matchup(library, matchup_deck, BRAVO_NAME)
    assert found.acknowledged_fingerprints == {fingerprint}
    services.withdraw_acknowledgment(matchup_deck, pk(BRAVO_NAME), fingerprint)
    services.withdraw_acknowledgment(matchup_deck, pk(BRAVO_NAME), fingerprint)
    found = _matchup(library, matchup_deck, BRAVO_NAME)
    assert found.acknowledged_fingerprints == frozenset()
    with pytest.raises(ValueError, match="ingerprint"):
        services.acknowledge(matchup_deck, pk(BRAVO_NAME), "nope")


def test_acknowledge_and_withdraw_pair(
    library: services.core.Library, matchup_deck: int
) -> None:
    first, second = _general_ids(matchup_deck, 2)
    services.acknowledge_pair(matchup_deck, second, first)
    pair = RulePair.of(first, second)
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, matchup_deck)
        assert plans.load_pair_acks(session, deck) == {pair}
    services.withdraw_pair(matchup_deck, first, second)
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, matchup_deck)
        assert plans.load_pair_acks(session, deck) == frozenset()


def test_delete_matchup_removes_hero_rules(
    library: services.core.Library, matchup_deck: int
) -> None:
    (general,) = _general_ids(matchup_deck, 1)
    _store(
        library,
        matchup_deck,
        _hero_rule(HERO_RULE_A, BRAVO_NAME),
        _hero_rule(OWN_HERO_RULE, HERO.name),
    )
    create_matchup(matchup_deck, BRAVO_NAME)
    services.delete_matchup(matchup_deck, pk(BRAVO_NAME))
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, matchup_deck)
        assert {r.id for r in plans.list_rules(session, deck)} == {
            general,
            OWN_HERO_RULE,
        }
        assert plans.get_matchup(session, deck, pk(BRAVO_NAME)) is None
    create_matchup(matchup_deck, BRAVO_NAME)
    with pytest.raises(plans.MatchupNotFoundError):
        services.delete_matchup(matchup_deck, pk("Nobody"))


def test_matchup_delete_impact_counts_hero_rules_and_pairs(
    library: services.core.Library, matchup_deck: int
) -> None:
    (general,) = _general_ids(matchup_deck, 1)
    _store(
        library,
        matchup_deck,
        _hero_rule(HERO_RULE_A, BRAVO_NAME),
        _hero_rule(HERO_RULE_B, BRAVO_NAME, 1),
        _hero_rule(OWN_HERO_RULE, HERO.name),
    )
    create_matchup(matchup_deck, BRAVO_NAME)
    services.acknowledge_pair(matchup_deck, general, HERO_RULE_A)
    services.acknowledge_pair(matchup_deck, HERO_RULE_A, HERO_RULE_B)
    services.acknowledge_pair(matchup_deck, general, OWN_HERO_RULE)
    assert matchup_delete_impact(matchup_deck, pk(BRAVO_NAME)) == (
        services.matchups.MatchupDeleteImpact(hero_rules=2, pairs=2)
    )
    with pytest.raises(plans.MatchupNotFoundError):
        matchup_delete_impact(matchup_deck, pk("Nobody"))


def test_matchup_writers_touch_deck(
    library: services.core.Library,
    matchup_deck: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    create_matchup(matchup_deck, BRAVO_NAME)
    later = dt.datetime(2030, 1, 1, tzinfo=dt.UTC)
    monkeypatch.setattr(repo, "_now", lambda: later)
    services.set_note(matchup_deck, pk(BRAVO_NAME), "x")
    with get_session(library.engine) as session:
        assert repo.get_deck(session, matchup_deck).modified_at == later


# --- Matchup read views ---------------------------------------------------------


def test_matchups_tab_lists_matchups_and_not_started(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    create_matchup(clean_deck, BRAVO_NAME)
    create_matchup(clean_deck, DORI_NAME)
    _warn(clean_library, clean_deck, DORI_NAME)
    services.set_turn_order_default(clean_deck, TurnOrder.SECOND)
    view = services.matchups_tab(clean_deck)
    assert view is not None
    assert view.message is None
    assert [row.plan.hero.name for row in view.rows] == [BRAVO_NAME, DORI_NAME]
    by_hero = {row.plan.hero.name: row for row in view.rows}
    assert by_hero[BRAVO_NAME].status is MatchupStatus.READY
    assert by_hero[DORI_NAME].status is MatchupStatus.NEEDS_ATTENTION
    assert by_hero[DORI_NAME].reasons == ("1 unacknowledged warning",)
    assert by_hero[BRAVO_NAME].turn_order == "Second (default)"
    assert dict(view.counts) == {
        MatchupStatus.READY: 1,
        MatchupStatus.NEEDS_ATTENTION: 1,
    }
    assert BRAVO_NAME not in [e.hero for e in view.not_started]
    assert DORI_NAME not in [e.hero for e in view.not_started]
    labels = [entry.label for entry in view.not_started]
    assert labels == sorted(labels, key=str.casefold)
    assert len(view.not_started) >= 1


def test_matchups_tab_shows_labels(
    monkeypatch: pytest.MonkeyPatch, engine: Engine, clean_db: CardDatabase
) -> None:
    shared = [CardKey("Dash, Inventor"), CardKey("Dash, Database")]
    extra = {
        key: make_card(
            key.name,
            Pitch.WHITE,
            types=frozenset({"hero"}),
            legality={Format.CC: True},
        )
        for key in shared
    }
    cards = {card.key: card for card in clean_db} | extra
    library = services.core.Library(
        engine, CardDatabase(cards, version=clean_db.version)
    )
    monkeypatch.setattr(services.core, "library", lambda: library)
    deck_id = _clean_deck_in(library)
    with get_session(engine) as session:
        repo.set_hero_aliases(session, HeroAliases.selecting({BRAVO_NAME: "Showman"}))
        session.commit()

    before = _tab(deck_id)
    assert [(e.hero, e.label) for e in before.not_started] == [
        ("Dash, Database", "Dash, Database"),
        ("Dash, Inventor", "Dash, Inventor"),
        (DORI_NAME, "Dorinthea"),
        (SAMPLE_HERO.name, "Gravy Bones"),
        (BRAVO_NAME, "Showman"),
    ]
    for hero in (BRAVO_NAME, DORI_NAME, "Dash, Inventor"):
        create_matchup(deck_id, hero)
    assert [(row.plan.hero.name, row.label) for row in _tab(deck_id).rows] == [
        ("Dash, Inventor", "Dash, Inventor"),
        (DORI_NAME, "Dorinthea"),
        (BRAVO_NAME, "Showman"),
    ]


def test_matchup_page_title_uses_label(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    create_matchup(clean_deck, BRAVO_NAME)
    with get_session(clean_library.engine) as session:
        repo.set_hero_aliases(session, HeroAliases.selecting({BRAVO_NAME: "Showman"}))
        session.commit()
    page = services.matchup_page(clean_deck, pk(BRAVO_NAME))
    assert page is not None
    assert (page.title, page.plan.hero.name) == ("Gravy vs. Showman", BRAVO_NAME)
    assert (page.label, page.full_name) == ("Showman", BRAVO_NAME)
    with get_session(clean_library.engine) as session:
        repo.set_hero_aliases(session, HeroAliases.selecting({BRAVO_NAME: BRAVO_NAME}))
        session.commit()
    same = services.matchup_page(clean_deck, pk(BRAVO_NAME))
    assert same is not None
    assert (same.label, same.full_name) == (BRAVO_NAME, None)


def test_show_unreleased_round_trip(library: services.core.Library) -> None:
    assert services.show_unreleased() is True
    services.set_show_unreleased(on=False)
    assert services.show_unreleased() is False


def test_matchups_tab_splits_unreleased(
    monkeypatch: pytest.MonkeyPatch, unreleased_library: services.core.Library
) -> None:
    _on(monkeypatch, BEFORE_RELEASES)
    view = _tab(_clean_deck_in(unreleased_library))
    assert view.unreleased == (
        matchup_views.UnreleasedHero(SOON_HERO.name, "Soon", SOON_DATE),
        matchup_views.UnreleasedHero(FUTURE_HERO.name, "Future", FUTURE_DATE),
        matchup_views.UnreleasedHero(UNDATED_HERO.name, "Undated", None),
    )
    legal = {card.key.name for card in unreleased_library.cards.heroes(Format.CC)}
    new = {SOON_HERO.name, FUTURE_HERO.name, UNDATED_HERO.name}
    assert [e.hero for e in view.not_started] == sorted(legal - new)


def test_hero_moves_to_not_started_on_release_day(
    monkeypatch: pytest.MonkeyPatch, unreleased_library: services.core.Library
) -> None:
    deck_id = _clean_deck_in(unreleased_library)
    _on(monkeypatch, SOON_DATE - dt.timedelta(days=1))
    before = _tab(deck_id)
    assert SOON_HERO.name not in [e.hero for e in before.not_started]
    assert SOON_HERO.name in {row.hero for row in before.unreleased}
    _on(monkeypatch, SOON_DATE)
    released = _tab(deck_id)
    assert SOON_HERO.name in [e.hero for e in released.not_started]
    assert SOON_HERO.name not in {row.hero for row in released.unreleased}


def test_matchups_tab_hides_unreleased(
    monkeypatch: pytest.MonkeyPatch, unreleased_library: services.core.Library
) -> None:
    _on(monkeypatch, BEFORE_RELEASES)
    deck_id = _clean_deck_in(unreleased_library)
    shown = _tab(deck_id)
    services.set_show_unreleased(on=False)
    hidden = _tab(deck_id)
    assert hidden.unreleased == ()
    assert hidden.not_started == shown.not_started


def test_create_matchup_for_unreleased_hero(
    monkeypatch: pytest.MonkeyPatch, unreleased_library: services.core.Library
) -> None:
    _on(monkeypatch, BEFORE_RELEASES)
    deck_id = _clean_deck_in(unreleased_library)
    create_matchup(deck_id, FUTURE_HERO.name)
    services.set_show_unreleased(on=False)
    create_matchup(deck_id, UNDATED_HERO.name)
    hidden = _tab(deck_id)
    services.set_show_unreleased(on=True)
    shown = _tab(deck_id)
    created = [FUTURE_HERO.name, UNDATED_HERO.name]
    assert [row.plan.hero.name for row in shown.rows] == created
    assert hidden.rows == shown.rows
    listed = {
        *[e.hero for e in shown.not_started],
        *(row.hero for row in shown.unreleased),
    }
    assert not listed & set(created)
    assert not {e.hero for e in hidden.not_started} & set(created)


def test_no_unreleased_list_without_unreleased_heroes(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    assert _tab(clean_deck).unreleased == ()


def test_matchup_delete_impact_unreleased(
    monkeypatch: pytest.MonkeyPatch, unreleased_library: services.core.Library
) -> None:
    _on(monkeypatch, BEFORE_RELEASES)
    deck_id = _clean_deck_in(unreleased_library)
    create_matchup(deck_id, FUTURE_HERO.name)
    create_matchup(deck_id, BRAVO_NAME)
    assert matchup_delete_impact(deck_id, pk(FUTURE_HERO.name)).unreleased is True
    assert matchup_delete_impact(deck_id, pk(BRAVO_NAME)).unreleased is False


def test_matchups_tab_loadout_choice_needed(
    clean_library: services.core.Library, clean_db: CardDatabase
) -> None:
    # Two heads and one head slot: the default loadout needs a choice.
    with get_session(clean_library.engine) as session:
        base = clean_decklist(clean_db)
        crowded = DeckList(
            base.hero,
            clean_db,
            main=base.main,
            default_loadout={**base.default_loadout, SPARE_HEAD: 1},
        )
        deck = repo.create_deck(
            session,
            name="Crowded",
            deck_format=Format.CC,
            decklist=crowded,
            card_db_version="sample-1",
        )
        session.commit()
        deck_id = deck.id
    assert deck_id is not None
    view = services.matchups_tab(deck_id)
    assert view is not None
    assert view.message == "Pick the default loadout on the Deck tab first."
    assert view.rows == ()
    assert view.not_started == ()


def test_matchups_tab_no_deck_version(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    with get_session(clean_library.engine) as session:
        session.exec(delete(DeckVersion))
        session.commit()
    assert services.matchups_tab(clean_deck) is None


def test_matchup_page_view(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    create_matchup(clean_deck, BRAVO_NAME)
    services.set_note(clean_deck, pk(BRAVO_NAME), "Keep the blades")
    services.set_matchup_turn_order(clean_deck, pk(BRAVO_NAME), TurnOrder.FIRST)
    services.set_turn_order_default(clean_deck, TurnOrder.SECOND)
    page = services.matchup_page(clean_deck, pk(BRAVO_NAME))
    assert page is not None
    assert page.title == "Gravy vs. Bravo"
    assert page.status is MatchupStatus.READY
    assert page.reasons == ()
    assert page.turn_order is TurnOrder.FIRST
    assert page.deck_turn_default is TurnOrder.SECOND
    assert page.note == "Keep the blades"
    assert page.result is not None
    assert page.result.match_deck_count == 60
    assert page.flags is not None
    assert page.flags.open == ()


def test_matchup_page_missing_matchup(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    with pytest.raises(plans.MatchupNotFoundError):
        services.matchup_page(clean_deck, pk(BRAVO_NAME))


def test_tags_and_matchups_tabs_work_with_a_missing_card(
    monkeypatch: pytest.MonkeyPatch,
    clean_library: services.core.Library,
    clean_deck: int,
) -> None:
    gone = FILLERS[0]
    services.set_role_tags(clean_deck, gone, ["slow"])
    services.set_core(clean_deck, gone, locked=True)
    create_matchup(clean_deck, BRAVO_NAME)
    lose_cards(monkeypatch, clean_library, gone)
    tags = services.tags_view(clean_deck)
    assert tags is not None
    assert gone not in {row.key for row in tags.rows}
    services.set_role_tags(clean_deck, FILLERS[1], ["fast"])
    assert services.stats_view(clean_deck) is not None
    tab = services.matchups_tab(clean_deck)
    assert tab is not None
    (row,) = tab.rows
    assert row.status is MatchupStatus.NEEDS_ATTENTION
    page = services.matchup_page(clean_deck, pk(BRAVO_NAME))
    assert page is not None
    assert page.flags is not None
    assert any(str(gone) in flag.message for flag in page.flags.open)
    export = services.export_view(clean_deck)
    assert export is not None
    assert export.matchups == 1
    monkeypatch.setattr(services.core, "library", lambda: clean_library)
    back = services.tags_view(clean_deck)
    assert back is not None
    returned = next(row for row in back.rows if row.key == gone)
    assert returned.roles == ("slow",)
    assert returned.core


def test_matchups_tab_with_a_hero_gone_from_the_card_data(
    monkeypatch: pytest.MonkeyPatch,
    clean_library: services.core.Library,
    clean_deck: int,
) -> None:
    create_matchup(clean_deck, BRAVO_NAME)
    create_matchup(clean_deck, DORI_NAME)
    lose_cards(monkeypatch, clean_library, CardKey(BRAVO_NAME))
    tab = services.matchups_tab(clean_deck)
    assert tab is not None
    bravo, dori = tab.rows
    assert dori.status is MatchupStatus.READY
    assert bravo.status is MatchupStatus.NEEDS_ATTENTION
    assert bravo.reasons == ("1 error",)
    page = services.matchup_page(clean_deck, pk(BRAVO_NAME))
    assert page is not None
    assert page.flags is not None
    (flag,) = page.flags.open
    assert flag.message == f"{BRAVO_NAME} is not in the card data sample-1"


def test_create_living_legend_matchups(
    monkeypatch: pytest.MonkeyPatch, clean_library: services.core.Library
) -> None:
    deck_id = _living_legend_deck(
        monkeypatch, clean_library, BRAVO_NAME, DORI_NAME, KANO_NAME
    )
    create_matchup(deck_id, KANO_NAME)
    services.set_note(deck_id, pk(KANO_NAME), "Keep")
    assert _tab(deck_id).living_legend_missing == 2
    made = services.create_living_legend_matchups(deck_id)
    assert sorted(made) == sorted([BRAVO_NAME, DORI_NAME])
    tab = _tab(deck_id)
    assert tab.living_legend_missing == 0
    assert {row.plan.hero.name for row in tab.rows} >= {BRAVO_NAME, DORI_NAME}
    assert _matchup(clean_library, deck_id, KANO_NAME).note == "Keep"
    assert services.create_living_legend_matchups(deck_id) == []


def test_living_legend_missing_is_none_outside_living_legend(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    assert _tab(clean_deck).living_legend_missing is None
    assert services.create_living_legend_matchups(clean_deck) == []


# --- Acknowledge everywhere and traits ----------------------------------------------


def _over_deck(
    monkeypatch: pytest.MonkeyPatch, library: services.core.Library, deck_id: int
) -> None:
    """Matchups against Bravo, Dorinthea and Kano with 61, 62 and 59 cards."""
    cards = cc_legal_heroes(library.cards, KANO_NAME)
    found = services.core.Library(library.engine, cards)
    monkeypatch.setattr(services.core, "library", lambda: found)
    for rule_id, name, lines in (
        (HERO_RULE_A, BRAVO_NAME, (put(SIDE_FILLERS[0]),)),
        (HERO_RULE_B, DORI_NAME, (put(SIDE_FILLERS[0], 2),)),
        (OWN_HERO_RULE, KANO_NAME, (cut(FILLERS[0]),)),
    ):
        create_matchup(deck_id, name)
        scope = HeroScope(hero=CardKey(name))
        _store(library, deck_id, Rule(id=rule_id, scope=scope, lines=lines, priority=0))


def _statuses(deck_id: int) -> dict[str, MatchupStatus]:
    return {row.plan.hero.name: row.status for row in _tab(deck_id).rows}


def test_acknowledge_everywhere_acks_the_code_in_every_live_matchup(
    monkeypatch: pytest.MonkeyPatch,
    clean_library: services.core.Library,
    clean_deck: int,
) -> None:
    _over_deck(monkeypatch, clean_library, clean_deck)
    changed = services.acknowledge_everywhere(clean_deck, MATCH_DECK_OVER)
    assert {plan.hero.name for plan in changed} == {BRAVO_NAME, DORI_NAME}
    assert _statuses(clean_deck) == {
        BRAVO_NAME: MatchupStatus.READY,
        DORI_NAME: MatchupStatus.READY,
        KANO_NAME: MatchupStatus.NEEDS_ATTENTION,
    }
    assert services.acknowledge_everywhere(clean_deck, MATCH_DECK_OVER) == []


def test_acknowledge_everywhere_leaves_archived_matchups(
    monkeypatch: pytest.MonkeyPatch,
    clean_library: services.core.Library,
    clean_deck: int,
) -> None:
    _over_deck(monkeypatch, clean_library, clean_deck)
    with get_session(clean_library.engine) as session:
        deck = repo.get_deck(session, clean_deck)
        found = plans.get_matchup(session, deck, pk(BRAVO_NAME))
        assert found is not None
        plans.save_matchup(session, deck, found.replace(archived=True))
        session.commit()
    changed = services.acknowledge_everywhere(clean_deck, MATCH_DECK_OVER)
    assert [plan.hero.name for plan in changed] == [DORI_NAME]
    bravo = _matchup(clean_library, clean_deck, BRAVO_NAME)
    assert bravo.acknowledged_fingerprints == frozenset()


def test_acknowledge_everywhere_never_acks_errors(
    monkeypatch: pytest.MonkeyPatch,
    clean_library: services.core.Library,
    clean_deck: int,
) -> None:
    _over_deck(monkeypatch, clean_library, clean_deck)
    flags = {row.plan.hero.name: row.flags for row in _tab(clean_deck).rows}
    assert [(f.level, f.code) for f in flags[KANO_NAME]] == [
        (FlagLevel.ERROR, MATCH_DECK_TOO_SMALL)
    ]
    assert services.acknowledge_everywhere(clean_deck, MATCH_DECK_TOO_SMALL) == []
    kano = _matchup(clean_library, clean_deck, KANO_NAME)
    assert kano.acknowledged_fingerprints == frozenset()


def test_acknowledge_everywhere_refuses_stacking(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    with pytest.raises(ValueError, match="per pair"):
        services.acknowledge_everywhere(clean_deck, STACKING)


def test_matchups_tab_rows_and_sections_carry_traits(
    monkeypatch: pytest.MonkeyPatch,
    clean_library: services.core.Library,
    clean_deck: int,
) -> None:
    create_matchup(clean_deck, BRAVO_NAME)
    create_matchup(clean_deck, DORI_NAME)
    target = services.target_options(clean_deck)[0].name
    services.create_target(clean_deck, target)
    cards = clean_library.cards
    dori = matchup_views.hero_traits(cards.get(CardKey(DORI_NAME)))
    assert dori
    lose_cards(monkeypatch, clean_library, CardKey(BRAVO_NAME))
    tab = _tab(clean_deck)
    traits = {row.plan.hero.name: row.traits for row in tab.rows}
    assert traits == {BRAVO_NAME: (), DORI_NAME: dori, target: ()}
    others = (*tab.not_started, *tab.covered)
    assert others
    for entry in others:
        card = cards.get(CardKey(entry.hero))
        assert entry.traits == matchup_views.hero_traits(card)
    with get_session(clean_library.engine) as session:
        deck = repo.get_deck(session, clean_deck)
        found = plans.get_matchup(session, deck, pk(DORI_NAME))
        assert found is not None
        plans.save_matchup(session, deck, found.replace(archived=True))
        session.commit()
    (archived,) = _tab(clean_deck).archived
    assert archived.traits == dori
