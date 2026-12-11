"""Streamlit entry point: ``uv run --extra ui streamlit run .../ui/app.py``.

Opens the deck library first: the database is upgraded once (an upgrade or
version error blocks the app with no sidebar), then the downloaded card data is
loaded (missing data blocks it too) and applied to every deck (a failure blocks
it too). Then it reads the pitch setting for this run, draws the sidebar, the
card data update's summary (a toast instead when no deck is newly flagged) and
the current screen. Screens reach the library only through ``services/``.
"""

import contextlib
import logging
from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion import services
from fab_sideboard_companion.services import review_db
from fab_sideboard_companion.services.options import UsageError
from fab_sideboard_companion.store.db import DatabaseTooNewError, DatabaseUpgradeError
from fab_sideboard_companion.ui import state
from fab_sideboard_companion.ui.screens import (
    card_update,
    change_review,
    choice,
    deck,
    importing,
    matchup,
    nicknames,
    pdf_export,
    review,
    sidebar,
    suggestions,
)
from fab_sideboard_companion.ui.screens.common import plain
from fab_sideboard_companion.ui.screens.startup import (
    draw_card_data_error,
    draw_card_update_error,
    draw_copy_db_banner,
    draw_db_error,
    draw_test_db_banner,
    draw_test_db_error,
    draw_usage_error,
)
from fab_sideboard_companion.ui.state import Flash, Page

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

APPLYING_TEXT = "Applying the card data to your decks..."
_LOGGER = logging.getLogger(__name__)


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
        with st.spinner("Loading the card data..."):
            services.load_card_data()
    except services.CARD_DATA_ERRORS as error:
        draw_card_data_error(error, upgraded)
    _apply_card_data(upgraded)
    services.release_waiting()
    backup = services.upgrade_notice()
    if backup is not None:
        st.toast(
            "The deck library was upgraded. A backup of the old file was kept: "
            f"{plain(str(backup))}"
        )


def _apply_card_data(upgraded: Path | None) -> None:
    """Move every deck to the installed card data, or block the app."""
    try:
        spinner = (
            st.spinner(APPLYING_TEXT)
            if services.decks_need_card_data()
            else contextlib.nullcontext()
        )
        with spinner:
            services.apply_card_data()
    except Exception as error:
        # Whatever fails, the decks keep their data and the app has to say so.
        _LOGGER.exception("Applying the card data failed")
        draw_card_update_error(error, upgraded)


def _flashes() -> None:
    for kind, message in state.take_flashes():
        if kind is Flash.TOAST:
            st.toast(plain(message))
        elif kind is Flash.FADING:
            st.toast(message, duration=state.FADE_SECONDS)
        elif kind is Flash.SUCCESS:
            st.success(plain(message))
        elif kind is Flash.ERROR:
            st.error(plain(message))
        else:
            st.info(plain(message))


def _draw_matchup() -> None:
    """Draw the open matchup's page; without a deck or hero show the deck page."""
    deck_id = state.open_deck_id()
    plan = state.open_matchup_plan()
    if deck_id is None or plan is None:
        state.drop_matchup_page()
        state.go(Page.HOME)
        deck.draw_home()
        return
    matchup.draw(deck_id, plan)


def _draw_pdf_export() -> None:
    """Draw the PDF export page; without an open deck show the home page."""
    deck_id = state.open_deck_id()
    if deck_id is None:
        state.drop_pdf_page()
        state.go(Page.HOME)
        deck.draw_home()
        return
    pdf_export.draw(deck_id)


def _draw_change_review() -> None:
    """Draw the open deck's pending review; without a deck show the home page."""
    deck_id = state.open_deck_id()
    if deck_id is None:
        state.drop_change_review_page()
        state.go(Page.HOME)
        deck.draw_home()
        return
    change_review.draw(deck_id)


def _draw_suggestion() -> None:
    """Draw the suggestion preview; without a deck show the home page."""
    deck_id = state.open_deck_id()
    if deck_id is None:
        state.drop_suggestion_page()
        state.go(Page.HOME)
        deck.draw_home()
        return
    suggestions.draw(deck_id)


_PAGES: dict[Page, Callable[[], None]] = {
    Page.IMPORT: importing.draw,
    Page.CHOICE: choice.draw,
    Page.REVIEW: review.draw,
    Page.MATCHUP: _draw_matchup,
    Page.PDF_EXPORT: _draw_pdf_export,
    Page.CHANGE_REVIEW: _draw_change_review,
    Page.HERO_NICKNAMES: nicknames.draw,
    Page.SUGGESTION: _draw_suggestion,
    Page.HOME: deck.draw_home,
}


def _draw_page() -> None:
    """Draw the current screen in the main area."""
    _PAGES[state.page()]()


def main() -> None:
    """Draw one run of the app."""
    st.set_page_config(page_title="FaB Sideboard Companion", layout="wide")
    try:
        options = services.app_options()
    except UsageError as error:
        draw_usage_error(error)
    if options.test_db or options.review_db:
        try:
            chosen = services.test_db_choice()
        except OSError as error:
            draw_test_db_banner(None)
            draw_test_db_error(error)
        if chosen is not None and chosen.kind == review_db.COPY:
            draw_copy_db_banner(services.db_path())
        elif chosen is not None:
            draw_test_db_banner(services.db_path(), chosen.note)
    _open_library()
    card_update.announce()
    state.put(state.PITCH_DISPLAY, services.pitch_display())
    sidebar.draw()
    # Both slots are always there, so the page below keeps its place.
    update_slot = st.empty()
    _flashes()
    with st.empty():
        card_update.draw_summary()
    _draw_page()
    card_update.run(update_slot)


if __name__ == "__main__":
    main()
