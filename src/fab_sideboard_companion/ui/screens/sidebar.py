"""The sidebar: the one import entry point, the saved decks, settings."""

from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion import services
from fab_sideboard_companion.domain.enums import Pitch, PitchDisplay
from fab_sideboard_companion.domain.pitch_warning import (
    ColorWarning,
    PitchWarningSettings,
)
from fab_sideboard_companion.services.views.models import format_title
from fab_sideboard_companion.ui import icons, state
from fab_sideboard_companion.ui.screens.common import label
from fab_sideboard_companion.ui.state import Flash, Page

if TYPE_CHECKING:
    from fab_sideboard_companion.services.views.models import DeckSummary

PITCH_RADIO = "pitch_radio"
PITCH_CHOICES = {
    PitchDisplay.TEXT: "Text: (red), (yellow), (blue)",
    PitchDisplay.DOTS: "Colored dots after the name",
}
"""The app-wide pitch display setting's options."""

ATTENTION_TOGGLE = "needs_attention_toggle"
UNRELEASED_TOGGLE = "unreleased_toggle"

PITCH_WARN_ON = "pitch_warn_on"
_PITCH_WARN_COLORS = tuple(
    (
        pitch.name.title(),
        f"pitch_warn_{pitch.name.lower()}",
        f"pitch_warn_{pitch.name.lower()}_threshold",
        pitch,
    )
    for pitch in (Pitch.RED, Pitch.YELLOW, Pitch.BLUE)
)
"""Label, switch key, threshold key and pitch of each color's row."""

_LIST_HEIGHT = 320
_ROWS_BEFORE_SCROLL = 5


def deck_caption(deck: DeckSummary) -> str:
    """Return "Hero · Format", "modified <time>" and a pending review, as lines.

    The caller passes it whole through ``label`` (as it always has), which also
    escapes the badge code: it shows as text (owner decision: kept as is).
    """
    pending = "  \n:orange-badge[review pending]" if deck.review_pending else ""
    return (
        f"{deck.hero} · {format_title(deck.format)}  \nmodified {deck.modified}"
        f"{pending}"
    )


def _start_import() -> None:
    state.drop_flow()
    state.drop_import_box()
    state.go(Page.IMPORT)


def _open_picked() -> None:
    picked = state.get(state.DECK_RADIO)
    state.switch_deck(picked if isinstance(picked, int) else None)


def _open_deck_gone() -> None:
    """Forget the open deck, deleted elsewhere (another tab), and the flow.

    The page stays (the Import Deck box keeps its items); a dropped choice or review
    falls back to the home page.
    """
    state.drop_flow()
    state.put(state.OPEN_DECK, None)
    state.flash(Flash.INFO, "The open deck no longer exists (deleted in another tab).")


def _on_import_page(*, has_decks: bool) -> bool:
    """Whether the Import Deck page shows, also as the home page without decks."""
    page = state.page()
    return page is Page.IMPORT or (
        page is Page.HOME and state.open_deck_id() is None and not has_decks
    )


def draw() -> None:
    """Draw the app's sidebar."""
    with st.sidebar:
        st.markdown("### FaB Sideboard Companion")
        decks = services.list_decks()
        ids = [deck.deck_id for deck in decks]
        open_id = state.open_deck_id()
        if open_id is not None and open_id not in ids:
            _open_deck_gone()
            open_id = None
        st.button(
            "Import Deck",
            type="primary",
            width="stretch",
            on_click=_start_import,
            disabled=_on_import_page(has_decks=bool(decks)),
        )
        st.markdown("**Decks**")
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
                    captions=[label(deck_caption(deck)) for deck in decks],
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
        st.caption(icons.CREDIT)


def _keep_pitch() -> None:
    picked = state.get(PITCH_RADIO)
    if isinstance(picked, PitchDisplay):
        services.set_pitch_display(picked)
        state.put(state.PITCH_DISPLAY, picked)


def _keep_attention() -> None:
    services.set_print_needs_attention(on=bool(state.get(ATTENTION_TOGGLE)))


def _keep_unreleased() -> None:
    services.set_show_unreleased(on=bool(state.get(UNRELEASED_TOGGLE)))


def _picked_color(toggle_key: str, threshold_key: str) -> ColorWarning:
    threshold = state.get(threshold_key)
    return ColorWarning(
        enabled=bool(state.get(toggle_key)),
        # 0 is refused: anything but an int is not a threshold.
        threshold=threshold if isinstance(threshold, int) else 0,
    )


def _keep_pitch_warning() -> None:
    """Save the seven pitch warning widgets; a refused value saves nothing."""
    try:
        red, yellow, blue = (
            _picked_color(toggle_key, threshold_key)
            for _, toggle_key, threshold_key, _ in _PITCH_WARN_COLORS
        )
    except ValueError:
        return  # The next run rewrites the widgets from the stored settings.
    services.set_pitch_warning(
        PitchWarningSettings(bool(state.get(PITCH_WARN_ON)), red, yellow, blue)
    )


def _pitch_warning(settings: PitchWarningSettings) -> None:
    """Draw the pitch warning controls (their state is already written)."""
    st.caption("**Pitch warning**")
    st.toggle(
        "Warn when pitch counts change",
        key=PITCH_WARN_ON,
        on_change=_keep_pitch_warning,
    )
    for name, toggle_key, threshold_key, _ in _PITCH_WARN_COLORS:
        switch, threshold = st.columns([3, 2], vertical_alignment="center")
        switch.toggle(
            name,
            key=toggle_key,
            on_change=_keep_pitch_warning,
            disabled=not settings.enabled,
        )
        threshold.number_input(
            "Threshold (cards)",
            min_value=1,
            step=1,
            key=threshold_key,
            on_change=_keep_pitch_warning,
            disabled=not settings.enabled,
            label_visibility="collapsed",
        )
    st.caption(
        "An enabled color warns when its match-deck count differs from the default "
        "configuration by at least the threshold. Applies to every deck."
    )


def _settings() -> None:
    """Draw the app settings (saved in the deck library, for every session)."""
    state.put(PITCH_RADIO, state.get(state.PITCH_DISPLAY) or PitchDisplay.TEXT)
    state.put(ATTENTION_TOGGLE, services.print_needs_attention())
    state.put(UNRELEASED_TOGGLE, services.show_unreleased())
    pitch_warning = services.pitch_warning()
    state.put(PITCH_WARN_ON, pitch_warning.enabled)
    for _, toggle_key, threshold_key, pitch in _PITCH_WARN_COLORS:
        color = pitch_warning.for_pitch(pitch)
        if color is not None:
            state.put(toggle_key, color.enabled)
            state.put(threshold_key, color.threshold)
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
        _pitch_warning(pitch_warning)
        st.button("Hero nicknames", key="nickname_open", on_click=state.open_nicknames)
