"""``AppTest`` tests of matchup variants."""

import dataclasses
from typing import TYPE_CHECKING

from streamlit.testing.v1 import AppTest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import PlanKind, TurnOrder
from fab_sideboard_companion.domain.matchup import PlanKey
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.db import get_engine, get_session, resolve_db_path
from fab_sideboard_companion.ui import services, state
from tests.changes.review_helpers import submit_moved, three_plans
from tests.factories import SIDE_FILLERS
from tests.ui.app_helpers import (
    APP,
    BRAVO_NAME,
    DORI_NAME,
    FIRST_BRAVO,
    SWAP,
    TIMEOUT,
    by_key,
    click,
    click_dialog,
    click_key,
    fork_page,
    fork_source,
    import_screen,
    matchup_with_swap,
    new_card_deck,
    new_card_keys,
    open_deck,
    open_page,
    pitch_swap,
    pk,
    saved_clean_deck,
    sideboard_deck,
    start_fork,
    suggesting_deck,
    swap_draft,
    tag_row,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup


# --- Matchup variants ----------------------------------------------------------------


def variant_deck(clean_db: CardDatabase) -> int:
    """Save the clean deck: Bravo with one hero rule, on in both of two plans."""
    deck_id = matchup_with_swap(clean_db, *pitch_swap())
    shared = services.matchup_rules(deck_id, pk(BRAVO_NAME)).hero_rules[0]
    services.create_variant(deck_id, FIRST_BRAVO, [shared.rule_id])
    return deck_id


def test_variant_pages_and_list(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = variant_deck(clean_db)
    app = open_deck(deck_id)
    keys = {b.key for b in app.main.button}
    assert {f"mlist_open_{BRAVO_NAME}", f"mlist_open_{FIRST_BRAVO}"} <= keys
    app = click_key(app, f"mlist_open_{FIRST_BRAVO}")
    assert app.session_state[state.OPEN_MATCHUP] == FIRST_BRAVO
    assert [t.value for t in app.title] == ["Gravy vs. Bravo — Going first"]
    assert "mu_turn" not in {r.key for r in app.radio}
    assert any("Use this plan when you go first." in i.value for i in app.info)
    assert "Also on in: Matchup" in [c.value for c in app.caption]
    app = click_key(app, "mu_plan_0")
    assert app.session_state[state.OPEN_MATCHUP] == pk(BRAVO_NAME)
    assert app.radio(key="mu_turn").value == "default"
    assert "Also on in: Going first" in [c.value for c in app.caption]


def test_add_and_rename_a_variant(
    clean_app: None, clean_db: CardDatabase, rerun_spy: list[str]
) -> None:
    deck_id = variant_deck(clean_db)
    app = click_key(open_page(deck_id), "mu_variant")
    app.radio(key="var_kind").set_value(PlanKind.CUSTOM).run()
    app.text_input(key="var_name").set_value("Fatigue").run()
    click_dialog(app, "var_create", rerun_spy)
    custom = PlanKey(CardKey(BRAVO_NAME), PlanKind.CUSTOM, "Fatigue")
    assert app.session_state[state.OPEN_MATCHUP] == custom
    app.text_input(key="mu_variant_name").set_value("Grind").run()
    assert not app.exception, app.exception
    renamed = PlanKey(CardKey(BRAVO_NAME), PlanKind.CUSTOM, "Grind")
    assert app.session_state[state.OPEN_MATCHUP] == renamed
    app.text_input(key="mu_variant_name").set_value("Going first").run()
    assert app.session_state[state.OPEN_MATCHUP] == renamed
    assert app.error
    app = click_key(app, "mu_delete")
    assert not any("used by no other plan" in m.value for m in app.markdown)
    click_dialog(app, "mu_del_confirm", rerun_spy)
    tab = services.matchups_tab(deck_id)
    assert tab is not None
    assert [r.plan for r in tab.rows] == [pk(BRAVO_NAME), FIRST_BRAVO]


def test_variant_from_the_not_started_list(
    clean_app: None, clean_db: CardDatabase, rerun_spy: list[str]
) -> None:
    deck_id = saved_clean_deck(clean_db)
    app = click_key(open_deck(deck_id), f"mlist_variant_{BRAVO_NAME}")
    app.radio(key="var_kind").set_value(PlanKind.SECOND).run()
    click_dialog(app, "var_create", rerun_spy)
    second = PlanKey(CardKey(BRAVO_NAME), PlanKind.SECOND)
    assert app.session_state[state.OPEN_MATCHUP] == second


def test_archived_plans_of_one_hero_are_listed(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = variant_deck(clean_db)
    with get_session(get_engine(services.db_path())) as session:
        deck = repo.get_deck(session, deck_id)
        plans.set_archived(session, deck, CardKey(BRAVO_NAME), archived=True)
        session.commit()
    app = open_deck(deck_id)
    keys = {b.key for b in app.main.button}
    assert {
        f"mlist_archived_open_{BRAVO_NAME}",
        f"mlist_archived_open_{FIRST_BRAVO}",
    } <= keys
    app = click_key(app, f"mlist_archived_open_{BRAVO_NAME}")
    assert by_key(app, "mu_variant").disabled


def test_import_plan_pick_survives_the_nicknames_page(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(
        open_deck(deck_id), monkeypatch, matchup_block("Bravo fatigue", *SWAP)
    )
    (plan_box,) = (s for s in app.selectbox if str(s.key).startswith("mi_plan_"))
    assert plan_box.value is PlanKind.CUSTOM
    (name,) = (t for t in app.text_input if str(t.key).startswith("mi_name_"))
    assert name.value == "fatigue"
    name.set_value("Grind").run()
    app.sidebar.button(key="nickname_open").click().run()
    app = click_key(app, "nick_back")
    (name,) = (t for t in app.text_input if str(t.key).startswith("mi_name_"))
    assert name.value == "Grind"
    app = click(app, "Import 1 matchup")
    tab = services.matchups_tab(deck_id)
    assert tab is not None
    assert [r.plan.name for r in tab.rows] == ["Grind"]


def test_rename_closes_the_rule_editor(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = saved_clean_deck(clean_db)
    custom = PlanKey(CardKey(BRAVO_NAME), PlanKind.CUSTOM, "Grind")
    services.create_variant(deck_id, custom, [])
    app = click_key(open_deck(deck_id), f"mlist_open_{custom}")
    app = click_key(app, "mu_rule_new")
    assert state.RULE_EDITOR in app.session_state
    app.text_input(key="mu_variant_name").set_value("Slow").run()
    assert not app.exception, app.exception
    assert state.RULE_EDITOR not in app.session_state


def test_add_variant_without_a_settled_loadout(
    clean_app: None, clean_db: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    deck_id = variant_deck(clean_db)
    page = services.matchup_page

    def unsettled(deck: int, plan: PlanKey) -> object:
        view = page(deck, plan)
        assert view is not None
        return dataclasses.replace(view, message="Choose a loadout first.")

    monkeypatch.setattr(services, "matchup_page", unsettled)
    app = click_key(open_page(deck_id), "mu_variant")
    assert "var_create" in {b.key for b in app.button}


def test_two_plans_in_new_card_box_and_suggestion_preview(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = new_card_deck(clean_db)
    shared = services.matchup_rules(deck_id, pk(BRAVO_NAME)).hero_rules[0]
    services.create_variant(deck_id, FIRST_BRAVO, [shared.rule_id])
    services.add_opponent_tag(deck_id, "aggro", [BRAVO_NAME, DORI_NAME])
    app = open_deck(deck_id)
    new = SIDE_FILLERS[0]
    assert {f"nc_add_{new}_{BRAVO_NAME}", f"nc_add_{new}_{FIRST_BRAVO}"} <= (
        new_card_keys(app)
    )
    app = click_key(app, f"sg_preview_{tag_row(deck_id)}")
    assert app.session_state[state.PAGE] == state.Page.SUGGESTION
    shown = [str(m.value) for m in (*app.markdown, *app.caption)]
    shown += [e.label for e in app.expander]
    assert any("Going first" in text for text in shown), shown
    app = click_key(app, "sg_apply")
    assert app.session_state[state.PAGE] == state.Page.HOME
    plain = services.matchup_page(deck_id, pk(BRAVO_NAME))
    first = services.matchup_page(deck_id, FIRST_BRAVO)
    assert plain is not None
    assert first is not None
    assert plain.result is not None
    assert first.result is not None
    assert plain.result.match_deck_count == first.result.match_deck_count


def test_sync_review_draws_two_plans_of_one_hero(
    sample_app: None, db: CardDatabase
) -> None:
    services.open_library()
    with get_session(get_engine(services.db_path())) as session:
        deck_id = three_plans(session, db)
        submit_moved(session, db, deck_id)
    app = AppTest.from_file(str(APP), default_timeout=TIMEOUT)
    app.session_state[state.OPEN_DECK] = deck_id
    app.session_state[state.PAGE] = state.Page.CHANGE_REVIEW
    app.run()
    assert not app.exception, app.exception
    shown = " ".join(str(m.value) for m in app.markdown)
    assert "Going first" in shown
    assert "Third" in shown
    app = click_key(app, "cr_apply")
    assert app.session_state[state.PAGE] == state.Page.HOME


def test_delete_dialog_counts_the_plans_own_rules(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = variant_deck(clean_db)
    draft = swap_draft(*pitch_swap())
    assert services.save_rule(deck_id, draft, None, plan=FIRST_BRAVO) == ()
    app = click_key(open_deck(deck_id), f"mlist_open_{FIRST_BRAVO}")
    app = click_key(app, "mu_delete")
    expected = "1 hero rule used by no other plan is deleted too."
    assert any(expected in m.value for m in app.markdown), [
        m.value for m in app.markdown
    ]


def test_sibling_plan_caption_in_suggestion_preview(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id, _ = suggesting_deck(clean_db)
    services.create_variant(deck_id, FIRST_BRAVO, [])
    app = click_key(open_deck(deck_id), f"sg_preview_{tag_row(deck_id)}")
    captions = [c.value for c in app.caption]
    assert "This plan doesn't have the whole swap, so it starts on keep." in captions
    assert app.radio(key=f"sg_keep_{FIRST_BRAVO}").value == "keep"


def test_variant_pages_word_no_preference(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = variant_deck(clean_db)
    services.set_turn_order_default(deck_id, TurnOrder.NO_PREFERENCE)
    app = open_deck(deck_id)
    assert any(
        "Preferred: no preference" in m.value for m in [*app.markdown, *app.caption]
    )
    app = click_key(app, f"mlist_open_{FIRST_BRAVO}")
    assert any(
        "against Bravo: no preference (deck default)" in i.value for i in app.info
    )
    assert any(
        "When going first · preferred: no preference" in c.value for c in app.caption
    )


def test_fork_keeps_a_copied_no_preference(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    source = fork_source(text_export)
    services.set_turn_order_default(source, TurnOrder.NO_PREFERENCE)
    start_fork(fork_page(text_export), source)
    with get_session(get_engine(resolve_db_path())) as session:
        deck = next(d for d in repo.list_decks(session) if d.name == "Fork")
        assert deck.turn_order_default is TurnOrder.NO_PREFERENCE
