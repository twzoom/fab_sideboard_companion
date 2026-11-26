"""Streamlit entry point: ``uv run --extra ui streamlit run .../ui/app.py``.

Opens the deck library first: the database is upgraded once (an upgrade or
version error blocks the app with no sidebar), then the downloaded card data is
loaded (missing data blocks it too). Then it reads the pitch setting for this
run, draws the sidebar and the current screen. Screens reach the library only
through ``ui/services.py``.
"""

import streamlit as st

from fab_sideboard_companion.store.db import DatabaseTooNewError, DatabaseUpgradeError
from fab_sideboard_companion.ui import services, state
from fab_sideboard_companion.ui.options import UsageError
from fab_sideboard_companion.ui.screens import (
    choice,
    deck,
    importing,
    matchup,
    matchup_import,
    pdf_export,
    review,
    sidebar,
)
from fab_sideboard_companion.ui.screens.common import plain
from fab_sideboard_companion.ui.screens.startup import (
    draw_card_data_error,
    draw_db_error,
    draw_test_db_banner,
    draw_test_db_error,
    draw_usage_error,
)
from fab_sideboard_companion.ui.state import Flash, Page


def _open_library() -> None:
    """Open the library or block the app; toast an upgrade backup once per process.

    The one-time toast is taken only after a successful start; until then the
    card-data error screen names the backup itself.
    """
    try:
        upgraded = services.open_library()
    except (DatabaseUpgradeError, DatabaseTooNewError) as error:
        draw_db_error(error)
    try:
        services.library()
    except services.CARD_DATA_ERRORS as error:
        draw_card_data_error(error, upgraded)
    backup = services.upgrade_notice()
    if backup is not None:
        st.toast(
            "The deck library was upgraded. A backup of the old file was kept: "
            f"{plain(str(backup))}"
        )


def _flashes() -> None:
    for kind, message in state.take_flashes():
        if kind is Flash.TOAST:
            st.toast(plain(message))
        elif kind is Flash.SUCCESS:
            st.success(plain(message))
        else:
            st.info(plain(message))


def _draw_matchup() -> None:
    """Draw the open matchup's page; without a deck or hero show the deck page."""
    deck_id = state.open_deck_id()
    hero = state.open_matchup_hero()
    if deck_id is None or hero is None:
        state.drop_matchup_page()
        state.go(Page.HOME)
        deck.draw_home()
        return
    matchup.draw(deck_id, hero)


def _draw_pdf_export() -> None:
    """Draw the PDF export page; without an open deck show the home page."""
    deck_id = state.open_deck_id()
    if deck_id is None:
        state.drop_pdf_page()
        state.go(Page.HOME)
        deck.draw_home()
        return
    pdf_export.draw(deck_id)


def _draw_page() -> None:
    """Draw the current screen in the main area."""
    match state.page():
        case Page.IMPORT:
            importing.draw()
        case Page.CHOICE:
            choice.draw()
        case Page.REVIEW:
            review.draw()
        case Page.MATCHUP_IMPORT:
            matchup_import.draw()
        case Page.MATCHUP:
            _draw_matchup()
        case Page.PDF_EXPORT:
            _draw_pdf_export()
        case Page.HOME:
            deck.draw_home()


def main() -> None:
    """Draw one run of the app."""
    st.set_page_config(page_title="FaB Sideboard Companion", layout="wide")
    try:
        options = services.app_options()
    except UsageError as error:
        draw_usage_error(error)
    if options.test_db:
        try:
            test_file = services.db_path()
        except OSError as error:
            draw_test_db_banner(None)
            draw_test_db_error(error)
        draw_test_db_banner(test_file)
    _open_library()
    state.put(state.PITCH_DISPLAY, services.pitch_display())
    sidebar.draw()
    _flashes()
    _draw_page()


if __name__ == "__main__":
    main()
