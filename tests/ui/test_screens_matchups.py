"""``AppTest`` tests of the Matchups tab."""

from datetime import date
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.domain.enums import Format, TurnOrder
from fab_sideboard_companion.domain.hero_names import HeroNicknames
from fab_sideboard_companion.store import repo
from fab_sideboard_companion.store.db import get_engine, get_session
from fab_sideboard_companion.ui import markup, state
from tests.factories import FUTURE_HERO
from tests.ui.app_helpers import (
    BRAVO_NAME,
    DORI_NAME,
    GRAVY_NAME,
    KANO_NAME,
    SCURV_NAME,
    click_key,
    markdown_values,
    open_deck,
    open_page,
    pk,
    saved_clean_deck,
    use_cards,
    warn,
)

if TYPE_CHECKING:
    from streamlit.testing.v1 import AppTest

    from fab_sideboard_companion.cards.database import CardDatabase


# --- Matchups tab and matchup page -----------------------------------------------------


def test_matchups_tab_lists_matchups_and_not_started(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    services.create_matchup(deck_id, GRAVY_NAME)
    services.set_note(deck_id, pk(BRAVO_NAME), "Keep the blades")
    warn(deck_id, GRAVY_NAME)
    app = open_deck(deck_id)
    assert len(app.tabs) == 4
    assert app.tabs[3].label == "Matchups"
    assert "Matchups (2)" in [s.value for s in app.tabs[3].subheader]
    captions = [c.value for c in app.tabs[3].caption]
    assert "1 ready · 1 need attention" in captions
    assert "1 unacknowledged warning" in captions
    assert "Notes" in captions
    assert captions.count("Deck size") == 2
    rows = [m.value for m in app.tabs[3].markdown]
    assert "**Bravo** :green-badge[Ready]" in rows
    assert "**Gravy Bones** :orange-badge[Needs attention]" in rows
    assert f"mlist_open_{BRAVO_NAME}" in {b.key for b in app.main.button}
    not_started = services.matchups_tab(deck_id)
    assert not_started is not None
    expander = next(e for e in app.tabs[3].expander if "Not started" in e.label)
    assert expander.label == f"Not started ({len(not_started.not_started)})"
    keys = {b.key for b in app.main.button}
    assert f"mlist_create_{DORI_NAME}" in keys
    assert f"mlist_create_{BRAVO_NAME}" not in keys
    app.text_input(key="mlist_filter").set_value("DORIN").run()
    created = [
        b.key for b in app.main.button if (b.key or "").startswith("mlist_create_")
    ]
    assert created == [f"mlist_create_{DORI_NAME}"]


@pytest.fixture
def unreleased_app(
    monkeypatch: pytest.MonkeyPatch, unreleased_db: CardDatabase
) -> None:
    """Run the app with ``unreleased_db`` before any of its heroes is released."""
    use_cards(monkeypatch, unreleased_db)
    monkeypatch.setattr(services.core, "today", lambda: date(2026, 12, 1))


def expander_labels(app: AppTest) -> list[str]:
    return [e.label for e in app.tabs[3].expander]


def test_unreleased_list_shown(
    unreleased_app: None, unreleased_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(unreleased_db)
    app = open_deck(deck_id)
    tab = services.matchups_tab(deck_id)
    assert tab is not None
    labels = expander_labels(app)
    assert labels == [
        f"Not started ({len(tab.not_started)})",
        "Unreleased (3)",
        "Archived (0)",
    ]
    unreleased = app.tabs[3].expander[1]
    assert unreleased.proto.expanded is False
    assert [c.value for c in unreleased.caption] == [
        "Releases 2026-12-15",
        "Releases 2027-01-01",
        "Release date unknown",
    ]
    click_key(app, f"mlist_create_{FUTURE_HERO.name}")
    assert app.session_state[state.PAGE] == state.Page.MATCHUP
    assert app.session_state[state.OPEN_MATCHUP] == pk(FUTURE_HERO.name)


def test_unreleased_toggle_hides_list(
    unreleased_app: None, unreleased_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(unreleased_db)
    services.create_matchup(deck_id, FUTURE_HERO.name)
    app = open_deck(deck_id)
    not_started = expander_labels(app)[0]
    toggle = app.sidebar.toggle(key="unreleased_toggle")
    assert toggle.label == "Show unreleased heroes"
    assert toggle.value is True
    assert "Unreleased (2)" in expander_labels(app)
    toggle.set_value(False).run()
    assert not app.exception, app.exception
    assert expander_labels(app) == [not_started, "Archived (0)"]
    again = open_deck(deck_id)
    assert again.sidebar.toggle(key="unreleased_toggle").value is False
    assert expander_labels(again) == [not_started, "Archived (0)"]
    assert f"mlist_open_{FUTURE_HERO.name}" in {b.key for b in again.main.button}


def test_no_empty_unreleased_list(clean_app: None, clean_db: CardDatabase) -> None:
    app = open_deck(saved_clean_deck(clean_db))
    assert not [x for x in expander_labels(app) if x.startswith("Unreleased")]


@pytest.mark.parametrize(
    ("hero", "target"),
    [(FUTURE_HERO.name, "Unreleased"), (BRAVO_NAME, "Not started")],
)
def test_delete_unreleased_matchup_dialog_text(
    unreleased_app: None, unreleased_db: CardDatabase, hero: str, target: str
) -> None:
    deck_id = saved_clean_deck(unreleased_db)
    services.create_matchup(deck_id, hero)
    app = click_key(open_deck(deck_id), f"mlist_open_{hero}")
    click_key(app, "mu_delete")
    assert any(f"goes back to {target}." in m.value for m in app.markdown)


def save_nickname(hero: str, nickname: str) -> None:
    """Store one nickname as the only one in the app's database."""
    with get_session(get_engine(services.db_path())) as session:
        repo.set_hero_nicknames(session, HeroNicknames({hero: nickname}))
        session.commit()


def test_matchups_tab_shows_nickname(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    nickname = "**Show** :fire:"
    save_nickname(BRAVO_NAME, nickname)
    shown = markup.label(nickname)
    app = open_deck(deck_id)
    assert f"**{shown}** :green-badge[Ready]" in markdown_values(app)
    click_key(app, f"mlist_open_{BRAVO_NAME}")
    assert app.session_state[state.OPEN_MATCHUP] == pk(BRAVO_NAME)
    assert [t.value for t in app.title] == [markup.label(f"Gravy vs. {nickname}")]
    assert markup.label(BRAVO_NAME) in [c.value for c in app.caption]
    headings = [s.value for s in app.subheader]
    assert f"{shown} rules (0)" in headings
    assert f"General rules for {shown} (0 of 0)" in headings


def test_not_started_filter_by_full_name(
    clean_app: None, clean_db: CardDatabase
) -> None:
    app = open_deck(saved_clean_deck(clean_db))
    app.text_input(key="mlist_filter").set_value("ironsong").run()
    assert not app.exception, app.exception
    created = [
        b.key for b in app.main.button if (b.key or "").startswith("mlist_create_")
    ]
    assert created == [f"mlist_create_{DORI_NAME}"]
    assert "Dorinthea" in [m.value for m in app.tabs[3].markdown]


def test_not_started_nickname_is_no_list(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    save_nickname(BRAVO_NAME, "- Tank")
    app = open_deck(deck_id)
    assert markup.line_label("- Tank") in [m.value for m in app.tabs[3].markdown]


def test_delete_dialog_and_toast_use_label(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    save_nickname(BRAVO_NAME, "Showman")
    app = click_key(open_page(deck_id), "mu_delete")
    assert any(
        "Showman goes back to Not started." in value for value in markdown_values(app)
    )
    next(b for b in app.button if b.key == "mu_del_confirm").click().run()
    assert not app.exception, app.exception
    assert [t.value for t in app.toast] == ["Deleted the matchup against Showman."]
    tab = services.matchups_tab(deck_id)
    assert tab is not None
    assert BRAVO_NAME in [e.hero for e in tab.not_started]


def test_sage_matchups_tab_lists_matchups_and_not_started(
    sage_app: None, sage_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(sage_db, "Young", Format.SAGE)
    services.create_matchup(deck_id, KANO_NAME)
    app = open_deck(deck_id)
    assert "Matchups (1)" in [s.value for s in app.tabs[3].subheader]
    assert not app.tabs[3].info
    keys = {b.key for b in app.main.button}
    assert f"mlist_open_{KANO_NAME}" in keys
    assert f"mlist_create_{SCURV_NAME}" in keys
    assert f"mlist_create_{KANO_NAME}" not in keys
    # The Deck tab shows the Silver Age checks.
    assert any("maximum of 55" in w.value for w in app.warning)


def test_sage_matchup_page_has_no_fat_checkbox(
    sage_app: None, sage_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(sage_db, "Young", Format.SAGE)
    services.create_matchup(deck_id, KANO_NAME)
    app = open_deck(deck_id)
    click_key(app, f"mlist_open_{KANO_NAME}")
    assert app.session_state[state.PAGE] == state.Page.MATCHUP
    assert app.radio(key="mu_turn").value == "default"
    assert "mu_fat" not in {c.key for c in app.checkbox}


def test_create_matchup_opens_its_page(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = saved_clean_deck(clean_db)
    app = open_deck(deck_id)
    click_key(app, f"mlist_create_{DORI_NAME}")
    assert app.session_state[state.PAGE] == state.Page.MATCHUP
    assert app.session_state[state.OPEN_MATCHUP] == pk(DORI_NAME)
    assert [t.value for t in app.title] == ["Gravy vs. Dorinthea"]
    view = services.matchups_tab(deck_id)
    assert view is not None
    assert [row.plan.hero.name for row in view.rows] == [DORI_NAME]
    click_key(app, "mu_back")
    assert f"mlist_open_{DORI_NAME}" in {b.key for b in app.main.button}
    assert f"mlist_create_{DORI_NAME}" not in {b.key for b in app.main.button}


def test_open_matchup_and_back(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    app = open_deck(deck_id)
    click_key(app, f"mlist_open_{BRAVO_NAME}")
    assert [t.value for t in app.title] == ["Gravy vs. Bravo"]
    assert ":green-badge[Ready]" in [m.value for m in app.markdown]
    click_key(app, "mu_back")
    assert state.OPEN_MATCHUP not in app.session_state
    assert [t.value for t in app.title] == ["Gravy"]


def test_matchup_page_gone_returns_to_deck(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    app = open_deck(deck_id)
    click_key(app, f"mlist_open_{BRAVO_NAME}")
    services.delete_matchup(deck_id, pk(BRAVO_NAME))
    app.run()
    assert not app.exception, app.exception
    assert [t.value for t in app.title] == ["Gravy"]
    assert state.OPEN_MATCHUP not in app.session_state


def test_turn_order_default_radio_saves(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    app = open_deck(deck_id)
    radio = app.radio(key=f"turn_default_{deck_id}")
    assert radio.options == ["Go first", "Go second", "No preference"]
    assert radio.value is TurnOrder.SECOND
    radio.set_value(TurnOrder.FIRST).run()
    assert not app.exception, app.exception
    assert services.deck_view(deck_id).turn_order == "first"
    assert any("turn order default: first" in c.value for c in app.caption)
    assert any("First (default)" in w.value for w in app.tabs[3].markdown)
    app.radio(key=f"turn_default_{deck_id}").set_value(TurnOrder.NO_PREFERENCE).run()
    assert not app.exception, app.exception
    assert services.deck_view(deck_id).turn_order == "no_preference"
    assert any("turn order default: no preference" in c.value for c in app.caption)
    assert any("No preference (default)" in w.value for w in app.tabs[3].markdown)


def test_matchup_page_state_dropped_on_switch(
    clean_app: None, clean_db: CardDatabase
) -> None:
    first = saved_clean_deck(clean_db)
    second = saved_clean_deck(clean_db, "Other")
    services.create_matchup(first, BRAVO_NAME)
    services.create_matchup(second, GRAVY_NAME)
    app = open_deck(first)
    app.text_input(key=state.MATCHUP_FILTER).set_value("bravo").run()
    click_key(app, f"mlist_open_{BRAVO_NAME}")
    app.session_state["mu_probe"] = 1
    app.sidebar.radio(key=state.DECK_RADIO).set_value(second).run()
    assert not app.exception, app.exception
    assert app.text_input(key=state.MATCHUP_FILTER).value == ""
    assert state.OPEN_MATCHUP not in app.session_state
    assert "mu_probe" not in app.session_state
    click_key(app, f"mlist_open_{GRAVY_NAME}")
    app.session_state["mu_probe"] = 2
    app.sidebar.radio(key=state.DECK_RADIO).set_value(first).run()
    click_key(app, f"mlist_open_{BRAVO_NAME}")
    assert app.session_state[state.OPEN_MATCHUP] == pk(BRAVO_NAME)
