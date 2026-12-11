"""``AppTest`` tests of card data updates."""

import subprocess
from typing import TYPE_CHECKING

import pytest
from streamlit.testing.v1 import AppTest

from fab_sideboard_companion import services
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import NoticeKind, Pitch
from fab_sideboard_companion.services.views.card_update_views import (
    FetchOutcome,
    FetchStatus,
)
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.db import get_engine, get_session, resolve_db_path
from fab_sideboard_companion.ui import markup, state
from fab_sideboard_companion.ui.screens import card_update
from tests.ui.app_helpers import (
    APP,
    BRAVO_NAME,
    DORI_NAME,
    GRAVY_NAME,
    SINK_RED,
    TIMEOUT,
    click_key,
    open_deck,
    paste,
    saved_clean_deck,
    saved_deck,
    start,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import NoReturn

    from fab_sideboard_companion.cards.database import CardDatabase


# --- Card data updates --------------------------------------------------------


def versions_of(deck_id: int) -> str:
    """Return the card data version the saved deck is on."""
    with get_session(get_engine(resolve_db_path())) as session:
        return repo.get_deck(session, deck_id).card_db_version


def captions(app: AppTest) -> list[str]:
    return [c.value for c in app.caption]


def update_button(app: AppTest) -> AppTest:
    """Click the sidebar's "Update card data" and let the app finish."""
    app.sidebar.button(key=state.CARD_UPDATE).click().run()
    assert not app.exception, app.exception
    return app


def fake_fetch(
    monkeypatch: pytest.MonkeyPatch,
    code: int,
    stderr: str = "",
    install: Callable[[], object] | None = None,
) -> list[list[str]]:
    """Replace the fetch script: ``install`` the new data, exit with ``code``."""
    calls: list[list[str]] = []

    def run(command: list[str]) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        if install is not None:
            install()
        return subprocess.CompletedProcess(command, code, "", stderr)

    monkeypatch.setattr(services.core, "run_fetch", run)
    return calls


def box_shown(app: AppTest) -> bool:
    return "Card data updated" in [s.value for s in app.subheader]


def card_data_infos(app: AppTest) -> list[str]:
    """Return the info alerts about the card data (the home page has its own)."""
    return [i.value for i in app.info if "card data" in i.value]


def toasts(app: AppTest) -> list[tuple[str, int]]:
    """Return each toast's body and duration in seconds."""
    return [(t.value, t.proto.duration) for t in app.toast]


QUIET_TOAST = "**Card data updated**  \nnow sample-2  \nNo deck newly flagged."
"""The toast of an update to the unchanged "sample-2" cards."""


def locked() -> NoReturn:
    msg = "database is locked"
    raise OSError(msg)


def test_startup_applies_new_card_data(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    assert not box_shown(start())
    card_versions("sample-2", banned=(SINK_RED,))
    app = start()
    assert versions_of(deck_id) == "sample-2"
    assert box_shown(app)
    assert "Card data sample-2" in captions(app)
    assert any(c.startswith("sample-1 → sample-2") for c in captions(app))
    assert "#### Newly flagged decks" in [m.value for m in app.markdown]


def test_startup_apply_failure_shows_an_error(
    card_versions: Callable[..., CardDatabase],
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deck_id = saved_deck(text_export())
    card_versions("sample-2")
    monkeypatch.setattr(services, "apply_card_data", locked)
    app = start()
    assert app.error[0].value.startswith(
        "**Your decks can't be updated to the new card data.**"
    )
    assert "database is locked" in app.error[0].value
    assert len(app.sidebar.button) == 0
    assert versions_of(deck_id) == "sample-1"


def test_summary_box_dismiss(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    saved_deck(text_export())
    card_versions("sample-2", banned=(SINK_RED,))
    app = start()
    assert box_shown(app)
    app.main.button(key=state.CARD_UPDATE_DISMISS).click().run()
    assert not app.exception, app.exception
    assert not box_shown(app)
    assert not box_shown(start())  # every session


def test_card_update_without_flags_toasts_and_is_gone(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    assert not start().toast
    card_versions("sample-2")
    app = start()
    assert versions_of(deck_id) == "sample-2"
    assert toasts(app) == [(QUIET_TOAST, 10)]
    assert not box_shown(app)
    again = start()
    assert not again.toast
    assert not box_shown(again)


def test_card_update_with_flags_keeps_the_box_until_dismissed(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    saved_deck(text_export())
    start()
    card_versions("sample-2", banned=(SINK_RED,))
    app = start()
    assert box_shown(app)
    assert not app.toast
    app = start()
    assert box_shown(app)  # still there after a restart
    assert not app.toast
    app.main.button(key=state.CARD_UPDATE_DISMISS).click().run()
    assert not app.exception, app.exception
    assert not box_shown(app)
    assert not app.toast


def test_earlier_flagged_update_keeps_the_merged_box(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    saved_deck(text_export())
    card_versions("sample-2", banned=(SINK_RED,))
    assert box_shown(start())
    card_versions("sample-3", banned=(SINK_RED,))
    app = start()
    assert box_shown(app)
    assert not app.toast
    assert any(c.startswith("sample-1 → sample-3") for c in captions(app))
    assert "#### Newly flagged decks" in [m.value for m in app.markdown]


def test_summary_box_opens_a_flagged_deck(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export(name="Flagged"))
    card_versions("sample-2", banned=(SINK_RED,))
    app = start()
    assert "Flagged" not in [t.value for t in app.title]
    app.main.button(key=f"card_update_open_{deck_id}").click().run()
    assert not app.exception, app.exception
    assert [t.value for t in app.title] == ["Flagged"]
    assert box_shown(app)  # until dismissed


def test_summary_box_opens_a_deck_from_a_review_page(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export(name="Flagged"))
    card_versions("sample-2", banned=(SINK_RED,))
    app = start()
    app.sidebar.button[0].click().run()
    app = paste(app, text_export(name="Other"))
    assert state.PARSED in app.session_state
    assert app.session_state[state.PAGE] != state.Page.HOME
    app.main.button(key=f"card_update_open_{deck_id}").click().run()
    assert not app.exception, app.exception
    assert [t.value for t in app.title] == ["Flagged"]
    assert state.PARSED not in app.session_state


def test_update_button_success(
    card_versions: Callable[..., CardDatabase],
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deck_id = saved_deck(text_export())
    calls = fake_fetch(
        monkeypatch,
        0,
        install=lambda: card_versions("sample-2", banned=(SINK_RED,)),
    )
    app = update_button(start())
    assert len(calls) == 1
    assert "Card data sample-2" in captions(app)
    assert versions_of(deck_id) == "sample-2"
    assert box_shown(app)
    assert not app.error
    assert card_data_infos(app) == []
    assert not app.sidebar.button(key=state.CARD_UPDATE).disabled


def test_updated_without_summary_toasts(
    card_versions: Callable[..., CardDatabase], monkeypatch: pytest.MonkeyPatch
) -> None:
    app = start()
    fake_fetch(monkeypatch, 0, install=lambda: card_versions("sample-2"))
    monkeypatch.setattr(services, "apply_card_data", lambda: None)
    app = update_button(app)
    assert toasts(app) == [("The card data is now sample-2.", 10)]
    assert card_data_infos(app) == []


@pytest.mark.parametrize("preset", [False, True])
def test_button_update_toasts_once(
    card_versions: Callable[..., CardDatabase],
    monkeypatch: pytest.MonkeyPatch,
    *,
    preset: bool,
) -> None:
    """``preset``: a click during the fetch left the finished run to pick up."""
    app = start()
    fake_fetch(monkeypatch, 0, install=lambda: card_versions("sample-2"))
    if preset:
        card_versions("sample-2")
        app.session_state[state.CARD_UPDATE_RUN] = state.CardUpdateRun(
            FetchOutcome(FetchStatus.UPDATED, "sample-2")
        )
        app.run()
        assert not app.exception, app.exception
    else:
        app = update_button(app)
    assert toasts(app) == [(QUIET_TOAST, 10)]
    assert not box_shown(app)
    assert not app.run().toast


def test_update_button_is_disabled_while_running(
    card_versions: Callable[..., CardDatabase], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unexpected error stops the run mid-update, leaving that state to see."""

    def crash(command: list[str]) -> NoReturn:
        msg = "stopped mid-update"
        raise RuntimeError(msg)

    monkeypatch.setattr(services.core, "run_fetch", crash)
    app = start()
    assert not app.sidebar.button(key=state.CARD_UPDATE).disabled
    app.sidebar.button(key=state.CARD_UPDATE).click().run()
    assert app.exception
    assert app.sidebar.button(key=state.CARD_UPDATE).disabled


def test_a_finished_fetch_is_not_run_again(
    card_versions: Callable[..., CardDatabase], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A click during the fetch reruns the app after the outcome is kept."""
    calls = fake_fetch(monkeypatch, 0)
    app = AppTest.from_file(str(APP), default_timeout=TIMEOUT)
    app.session_state[state.CARD_UPDATE_RUN] = state.CardUpdateRun(
        FetchOutcome(FetchStatus.UP_TO_DATE, "sample-1", "Up to date")
    )
    app.run()
    assert not app.exception, app.exception
    assert not calls
    assert toasts(app) == [("Up to date", 10)]
    assert state.CARD_UPDATE_RUN not in app.session_state


def test_update_button_failure_keeps_decks(
    card_versions: Callable[..., CardDatabase],
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deck_id = saved_deck(text_export())
    fake_fetch(monkeypatch, 1, "fetch_cards: could not download it\n")
    app = update_button(start())
    expected = markup.plain(
        "The card data could not be updated: could not download it. The card "
        "data on disk and your decks are unchanged."
    )
    assert expected in [e.value for e in app.error]
    assert versions_of(deck_id) == "sample-1"
    assert "Card data sample-1" in captions(app)
    assert not box_shown(app)
    assert not app.sidebar.button(key=state.CARD_UPDATE).disabled
    assert expected not in [e.value for e in app.run().error]  # shown once


def test_up_to_date_toasts(
    card_versions: Callable[..., CardDatabase], monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_fetch(monkeypatch, 0)
    app = update_button(start())
    expected = markup.plain("The card data is already up to date (sample-1).")
    assert toasts(app) == [(expected, 10)]
    assert card_data_infos(app) == []
    assert expected not in [e.value for e in app.error]


def test_update_button_exit_3_then_rerun(
    card_versions: Callable[..., CardDatabase],
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deck_id = saved_deck(text_export())
    app = start()
    fake_fetch(
        monkeypatch,
        3,
        "fetch_cards: the decks were not updated\n",
        install=lambda: card_versions("sample-2", banned=(SINK_RED,)),
    )
    app = update_button(app)
    assert versions_of(deck_id) == "sample-2"
    assert box_shown(app)
    assert card_data_infos(app) == []
    assert not app.warning
    assert not any("could not be updated" in e.value for e in app.error)


def test_update_button_exit_3_apply_failure_shows_the_error_screen(
    card_versions: Callable[..., CardDatabase],
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deck_id = saved_deck(text_export())
    app = start()

    def install() -> None:
        card_versions("sample-2")
        monkeypatch.setattr(services, "apply_card_data", locked)

    fake_fetch(monkeypatch, 3, install=install)
    app = update_button(app)
    assert app.error[0].value.startswith(
        "**Your decks can't be updated to the new card data.**"
    )
    assert versions_of(deck_id) == "sample-1"
    assert not app.warning


def test_deck_with_a_missing_card_is_usable(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    services.create_matchup(deck_id, BRAVO_NAME)
    card_versions("sample-2", without=(CardKey("Blood on Her Hands", Pitch.YELLOW),))
    app = open_deck(deck_id)
    assert [t.label for t in app.tabs][:4] == ["Deck", "Tags", "Rules", "Matchups"]
    assert any("not in the card data sample-2" in e.value for e in app.error)
    assert app.button(key="rule_new")
    app.button(key=f"mlist_open_{BRAVO_NAME}").click().run()
    assert not app.exception, app.exception
    assert any("not in the card data sample-2" in e.value for e in app.error)


def test_suggestion_banner_creates_selected_heroes(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    with get_session(get_engine(resolve_db_path())) as session:
        deck = repo.get_deck(session, deck_id)
        plans.add_notices(
            session,
            deck,
            NoticeKind.SUGGESTED,
            [CardKey(DORI_NAME), CardKey(GRAVY_NAME)],
        )
        session.commit()
    app = open_deck(deck_id)
    assert "mlist_suggest_create" in {b.key for b in app.main.button}
    app.checkbox(key=f"mlist_suggest_{GRAVY_NAME}").set_value(False).run()
    click_key(app, "mlist_suggest_create")
    view = services.matchups_tab(deck_id)
    assert view is not None
    assert [row.plan.hero.name for row in view.rows] == [DORI_NAME]
    assert view.suggested == ()
    assert GRAVY_NAME in [
        e.hero for e in view.not_started
    ]  # unticked: still Not started


def test_archived_list_open_delete_and_notice_dismiss(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    key = CardKey(BRAVO_NAME)
    with get_session(get_engine(resolve_db_path())) as session:
        deck = repo.get_deck(session, deck_id)
        plans.set_archived(session, deck, key, archived=True)
        plans.add_notices(session, deck, NoticeKind.ARCHIVED, [key])
        session.commit()
    app = open_deck(deck_id)
    assert "mlist_notice_dismiss" in {b.key for b in app.main.button}
    assert any("Archived (1)" in e.label for e in app.tabs[3].expander)
    click_key(app, "mlist_notice_dismiss")
    assert "mlist_notice_dismiss" not in {b.key for b in app.main.button}
    click_key(app, f"mlist_archived_open_{BRAVO_NAME}")
    assert "Archived: archived." in [m.value for m in app.main.markdown]


def test_toast_md_escapes_and_bolds_the_heading() -> None:
    lines = ("Card data updated", "now v_2<*>", "No deck newly flagged.")
    assert card_update.toast_md(lines) == (
        "**Card data updated**  \nnow v\\_2&lt;\\*&gt;  \nNo deck newly flagged."
    )


def test_updated_md_escapes_the_version() -> None:
    assert card_update.updated_md("v_2<*>") == "The card data is now v\\_2&lt;\\*&gt;."
