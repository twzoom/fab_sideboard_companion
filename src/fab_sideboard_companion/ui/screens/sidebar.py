"""The sidebar (board 2): the one import entry point, the saved decks, settings."""

import streamlit as st

from fab_sideboard_companion.domain.enums import PitchDisplay
from fab_sideboard_companion.ui import services, state
from fab_sideboard_companion.ui.screens.common import label
from fab_sideboard_companion.ui.state import Flash, Page

PITCH_RADIO = "pitch_radio"
PITCH_CHOICES = {
    PitchDisplay.TEXT: "Text: (red), (yellow), (blue)",
    PitchDisplay.DOTS: "Colored dots after the name",
}
"""The app-wide pitch display setting's options."""

ATTENTION_TOGGLE = "needs_attention_toggle"
UNRELEASED_TOGGLE = "unreleased_toggle"

_LIST_HEIGHT = 320
_ROWS_BEFORE_SCROLL = 5


def _start_import() -> None:
    state.drop_flow()
    state.drop_matchup_offer()
    state.drop_matchup_import()
    state.put(state.IMPORT_TEXT, "")
    state.put(state.UPLOAD_VERSION, int(str(state.get(state.UPLOAD_VERSION, 0))) + 1)
    state.go(Page.IMPORT)


def _open_picked() -> None:
    picked = state.get(state.DECK_RADIO)
    state.switch_deck(picked if isinstance(picked, int) else None)


def _open_deck_gone() -> None:
    """Forget the open deck, deleted elsewhere (another tab), and the flow.

    The page stays (the import box keeps its text); a dropped choice or review
    falls back to the home page.
    """
    state.drop_flow()
    state.drop_matchup_offer()
    state.drop_matchup_import()
    state.put(state.OPEN_DECK, None)
    state.flash(Flash.INFO, "The open deck no longer exists (deleted in another tab).")


def draw() -> None:
    """Draw the app's sidebar."""
    with st.sidebar:
        st.markdown("### FaB Sideboard Companion")
        st.button(
            "Import or sync a deck",
            type="primary",
            width="stretch",
            on_click=_start_import,
        )
        st.markdown("**Decks**")
        decks = services.list_decks()
        ids = [deck.deck_id for deck in decks]
        open_id = state.open_deck_id()
        if open_id is not None and open_id not in ids:
            _open_deck_gone()
            open_id = None
        if not decks:
            st.caption("No decks yet.")
        else:
            names = {deck.deck_id: deck.name for deck in decks}
            state.put(state.DECK_RADIO, open_id)
            height = _LIST_HEIGHT if len(decks) > _ROWS_BEFORE_SCROLL else "content"
            with st.container(height=height, border=True):
                st.radio(
                    "Open a deck",
                    options=ids,
                    format_func=lambda deck_id: label(names[deck_id]),
                    captions=[label(deck.caption) for deck in decks],
                    key=state.DECK_RADIO,
                    on_change=_open_picked,
                )
        st.caption(f"Card data {services.card_data_version()}")
        st.button(
            "Update card data",
            key=state.CARD_UPDATE,
            on_click=state.request_card_update,
            disabled=state.card_update_run() is not None,
        )
        _settings()


def _keep_pitch() -> None:
    picked = state.get(PITCH_RADIO)
    if isinstance(picked, PitchDisplay):
        services.set_pitch_display(picked)
        state.put(state.PITCH_DISPLAY, picked)


def _keep_attention() -> None:
    services.set_print_needs_attention(on=bool(state.get(ATTENTION_TOGGLE)))


def _keep_unreleased() -> None:
    services.set_show_unreleased(on=bool(state.get(UNRELEASED_TOGGLE)))


def _settings() -> None:
    """Draw the app settings (saved in the deck library, for every session)."""
    state.put(PITCH_RADIO, state.get(state.PITCH_DISPLAY) or PitchDisplay.TEXT)
    state.put(ATTENTION_TOGGLE, services.print_needs_attention())
    state.put(UNRELEASED_TOGGLE, services.show_unreleased())
    with st.expander("Settings"):
        st.radio(
            "Pitch",
            list(PITCH_CHOICES),
            format_func=lambda choice: PITCH_CHOICES[choice],
            key=PITCH_RADIO,
            on_change=_keep_pitch,
        )
        st.toggle(
            "Print NEEDS ATTENTION on the PDF",
            key=ATTENTION_TOGGLE,
            on_change=_keep_attention,
        )
        st.toggle(
            "Show unreleased heroes",
            key=UNRELEASED_TOGGLE,
            on_change=_keep_unreleased,
            help="Unreleased heroes get their own list on each deck's Matchups tab.",
        )
