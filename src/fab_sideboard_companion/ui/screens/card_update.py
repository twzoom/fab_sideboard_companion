"""The card data update: the running button, its result and the summary box."""

from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion import services
from fab_sideboard_companion.services.views import card_update_views
from fab_sideboard_companion.services.views.card_update_views import FetchStatus
from fab_sideboard_companion.ui import state
from fab_sideboard_companion.ui.screens.common import label, plain
from fab_sideboard_companion.ui.state import Flash

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator

    from fab_sideboard_companion.services.views.card_update_views import CappedList

RUNNING_TEXT = (
    "Updating the card data: downloading the card vault data and the legality "
    "pages. This takes a minute or two; your decks are updated right after."
)


def run(slot: DeltaGenerator) -> None:
    """Run a requested update with its spinner in ``slot``, then rerun the app.

    The outcome is kept on the run object first: a click during the fetch makes
    Streamlit rerun at the next session access, which must not fetch again.
    """
    update = state.card_update_run()
    if update is None:
        return
    if update.outcome is None:
        with slot, st.spinner(RUNNING_TEXT):
            update.outcome = services.update_card_data()
    outcome = update.outcome
    match outcome.status:
        case FetchStatus.FAILED:
            state.flash(Flash.ERROR, outcome.message)
        case FetchStatus.UP_TO_DATE:
            state.flash(Flash.FADING, plain(outcome.message))
        case FetchStatus.UPDATED | FetchStatus.NOT_APPLIED:
            state.put(state.CARD_UPDATED, outcome.version)
    state.drop_card_update_run()
    st.rerun()


def announce() -> None:
    """Toast an update that newly flagged no deck, once; waits for a running one.

    Its summary is removed. After an update that left no summary at all, the toast
    names the new version.
    """
    if state.card_update_run() is not None:
        return
    version = state.take_card_updated()
    quiet = services.take_quiet_card_update()
    if quiet is not None:
        state.flash(Flash.FADING, toast_md(quiet))
    elif version is not None and services.pending_card_update() is None:
        state.flash(Flash.FADING, updated_md(version))


def updated_md(version: str) -> str:
    """Return the note of an update that left no summary, escaped."""
    return plain(card_update_views.updated_message(version))


def toast_md(lines: tuple[str, str, str]) -> str:
    """Return the fading toast's lines as escaped Markdown, the heading bold.

    Streamlit cuts a toast after three lines (``card_update_views.fading_lines``).
    """
    heading, *rest = lines
    return "  \n".join((f"**{plain(heading)}**", *(plain(line) for line in rest)))


def _bullets(lines: CappedList) -> None:
    """Draw a list; what doesn't fit goes into an "and N more" expander."""
    st.markdown("\n".join(f"- {plain(line)}" for line in lines.shown))
    if lines.more is not None:
        with st.expander(lines.more):
            st.markdown("\n".join(f"- {plain(line)}" for line in lines.rest))


def draw_summary() -> None:
    """Draw the pending update's summary box, until it is dismissed."""
    view = services.pending_card_update()
    if view is None:
        return
    with st.container(border=True):
        with st.container(
            horizontal=True,
            horizontal_alignment="distribute",
            vertical_alignment="center",
        ):
            st.subheader(view.heading, width="content")
            st.button(
                "Dismiss",
                key=state.CARD_UPDATE_DISMISS,
                on_click=services.dismiss_card_update,
            )
        st.caption(label(view.caption))
        for title, lines in (
            ("New heroes", view.new_heroes),
            ("Bans and legality changes", view.changes),
            ("Matchups archived or restored", view.lifecycle),
        ):
            if lines:
                st.markdown(f"#### {title}")
                _bullets(lines)
        if view.flagged:
            st.markdown("#### Newly flagged decks")
        for deck in view.flagged:
            with st.container(horizontal=True, vertical_alignment="center"):
                st.button(
                    "Open",
                    key=f"{state.CARD_UPDATE_OPEN_PREFIX}{deck.deck_id}",
                    on_click=state.switch_deck,
                    args=(deck.deck_id,),
                )
                st.markdown(f"**{plain(deck.name)}**", width="content")
            _bullets(deck.lines)
        if view.unflagged is not None:
            st.caption(label(view.unflagged))
        for note in view.notes:
            st.caption(label(note))
