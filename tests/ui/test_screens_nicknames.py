"""``AppTest`` tests of the hero nicknames page."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.enums import Format
from fab_sideboard_companion.domain.hero_names import (
    DEFAULT_HERO_NICKNAMES,
    HeroNicknames,
)
from fab_sideboard_companion.ui import services, state
from tests.ui.app_helpers import (
    BRAVO_NAME,
    GRAVY,
    SWAP,
    _share_link,
    button,
    click,
    click_key,
    fill_box,
    format_box,
    import_page,
    import_screen,
    markdown_values,
    open_deck,
    open_page,
    paste,
    pasted,
    pdf_only,
    pick_format,
    pk,
    saved_clean_deck,
    saved_deck,
    sideboard_deck,
    start,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from streamlit.testing.v1 import AppTest

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup


# --- Hero nicknames ------------------------------------------------------------------

MARIO = "Arakni, Marionette"


def open_nickname_page(app: AppTest) -> AppTest:
    """Press the sidebar's "Hero nicknames" button."""
    app.sidebar.button(key="nickname_open").click().run()
    assert not app.exception, app.exception
    assert app.session_state[state.PAGE] == state.Page.HERO_NICKNAMES
    return app


def nickname_values(app: AppTest) -> dict[str, str]:
    """Return the shown nicknames by hero."""
    return {
        str(t.key).removeprefix("nick_edit_"): str(t.value)
        for t in app.main.text_input
        if str(t.key).startswith("nick_edit_")
    }


def add_nickname(app: AppTest, hero: str, nickname: str) -> AppTest:
    """Fill the add form and press "Add nickname"."""
    app.selectbox(key="nick_add_hero").set_value(hero)
    app.text_input(key="nick_add_name").set_value(nickname)
    return click(app, "Add nickname")


def test_nickname_page_lists_prefills(clean_app: None, clean_db: CardDatabase) -> None:
    app = open_nickname_page(open_deck(saved_clean_deck(clean_db)))
    assert [t.value for t in app.title] == ["Hero nicknames"]
    assert list(nickname_values(app).values()) == ["Slippy", "Huntsman", "Mario"]
    assert any(m.value.endswith("(not in the card data)") for m in app.main.markdown)
    assert BRAVO_NAME in app.selectbox(key="nick_add_hero").options


def test_add_nickname_shows_on_matchups_tab(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    app = open_nickname_page(open_deck(deck_id))
    add_nickname(app, BRAVO_NAME, "Showman")
    assert [t.value for t in app.toast] == ["Nickname saved"]
    assert nickname_values(app)[BRAVO_NAME] == "Showman"
    assert app.text_input(key="nick_add_name").value == ""
    assert BRAVO_NAME not in app.selectbox(key="nick_add_hero").options
    click_key(app, "nick_back")
    assert app.session_state[state.PAGE] == state.Page.HOME
    assert "**Showman** :green-badge[Ready]" in markdown_values(app)


@pytest.mark.parametrize(
    ("nickname", "message"),
    [("mario", "is already the nickname of"), ("  ", "must not be empty")],
)
def test_add_nickname_refused(
    clean_app: None, clean_db: CardDatabase, nickname: str, message: str
) -> None:
    app = open_nickname_page(open_deck(saved_clean_deck(clean_db)))
    add_nickname(app, BRAVO_NAME, nickname)
    assert [message in e.value for e in app.error] == [True]
    assert not app.toast
    assert services.core.hero_nicknames() == DEFAULT_HERO_NICKNAMES
    app.run()
    assert not app.error


@pytest.mark.parametrize(
    ("nickname", "message"),
    [
        ("slippy", "is already the nickname of"),
        ("", "Use Remove to delete a nickname"),
    ],
)
def test_edit_nickname_refused_when_taken(
    clean_app: None, clean_db: CardDatabase, nickname: str, message: str
) -> None:
    app = open_nickname_page(open_deck(saved_clean_deck(clean_db)))
    app.text_input(key=f"nick_edit_{MARIO}").set_value(nickname).run()
    assert not app.exception, app.exception
    assert [message in e.value for e in app.error] == [True]
    assert app.text_input(key=f"nick_edit_{MARIO}").value == "Mario"
    assert services.core.hero_nicknames() == DEFAULT_HERO_NICKNAMES
    app.run()
    assert not app.error


def test_edit_nickname_saves(clean_app: None, clean_db: CardDatabase) -> None:
    app = open_nickname_page(open_deck(saved_clean_deck(clean_db)))
    app.text_input(key=f"nick_edit_{MARIO}").set_value("Puppet").run()
    assert not app.exception, app.exception
    assert not app.error
    assert services.core.hero_nicknames().nickname(MARIO) == "Puppet"


def test_remove_nickname(clean_app: None, clean_db: CardDatabase) -> None:
    app = open_nickname_page(open_deck(saved_clean_deck(clean_db)))
    for hero in list(nickname_values(app)):
        click_key(app, f"nick_remove_{hero}")
    assert nickname_values(app) == {}
    assert "No nicknames yet." in [c.value for c in app.main.caption]
    assert services.core.hero_nicknames() == HeroNicknames({})


def test_nickname_page_without_open_deck(
    clean_app: None, clean_db: CardDatabase
) -> None:
    app = open_nickname_page(start())
    add_nickname(app, BRAVO_NAME, "Showman")
    assert services.core.hero_nicknames().nickname(BRAVO_NAME) == "Showman"
    click_key(app, "nick_back")
    assert app.session_state[state.PAGE] == state.Page.HOME


def test_nickname_back_returns_to_matchup_page(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    app = open_nickname_page(open_page(deck_id))
    # Opening it again keeps the page to return to.
    open_nickname_page(app)
    click_key(app, "nick_back")
    assert app.session_state[state.PAGE] == state.Page.MATCHUP
    assert app.session_state[state.OPEN_MATCHUP] == pk(BRAVO_NAME)
    assert app.radio(key="mu_turn").value == "default"
    assert state.NICKNAME_RETURN not in app.session_state


def test_nickname_back_keeps_pasted_text(
    clean_app: None, clean_db: CardDatabase
) -> None:
    app = fill_box(import_page(), pasted("Name: kept"))
    open_nickname_page(app)
    app.run()
    click_key(app, "nick_back")
    assert app.session_state[state.PAGE] == state.Page.IMPORT
    assert app.session_state[state.IMPORT_ITEMS] == (pasted("Name: kept"),)


def test_nickname_back_keeps_target_page_picks(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    older = saved_deck(text_export(name="Older"))
    newer = saved_deck(text_export(name="Newer").split("\nSee the full")[0])
    _share_link(older, 1)
    _share_link(newer, 5)
    app = paste(import_page(), text_export(name="Fabrary version"))
    app.main.selectbox(key=state.CHOICE_DECK).set_value(older).run()
    open_nickname_page(app)
    app.run()
    click_key(app, "nick_back")
    assert app.main.radio[0].value == "Sync into an existing deck"
    assert app.main.selectbox(key=state.CHOICE_DECK).value == older
    app.main.radio[0].set_value("Create a new deck").run()
    open_nickname_page(app)
    app.run()
    click_key(app, "nick_back")
    assert app.main.radio[0].value == "Create a new deck"
    # A new read starts from the preselection again.
    app = click(app, "Cancel")
    next(b for b in app.sidebar.button if b.label == "Import Deck").click().run()
    app = paste(app, text_export(name="Fabrary version"))
    assert app.main.radio[0].value == "Sync into an existing deck"
    assert app.main.selectbox(key=state.CHOICE_DECK).value == newer


def test_nickname_back_keeps_picked_format(
    sample_app: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    pdf_only(monkeypatch)
    app = pick_format(paste(start(), "pdf"), Format.LL)
    open_nickname_page(app)
    app.run()
    click_key(app, "nick_back")
    assert format_box(app).value is Format.LL
    assert not button(app, "Create a new deck").disabled


def test_nickname_back_keeps_matchup_import_picks(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(open_deck(deck_id), monkeypatch, matchup_block("Wide", *SWAP))
    app.multiselect[0].select(GRAVY).run()
    picked = app.multiselect[0].value
    open_nickname_page(app)
    app.run()
    click_key(app, "nick_back")
    assert app.session_state[state.PAGE] == state.Page.MATCHUP_IMPORT
    assert app.multiselect[0].value == picked
