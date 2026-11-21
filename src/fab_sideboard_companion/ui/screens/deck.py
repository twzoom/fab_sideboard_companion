"""The deck view (board 7) and the home page's empty states (board 2)."""

import time
from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion.domain.enums import FlagLevel, PdfSplitMode
from fab_sideboard_companion.store.repo import DeckNotFoundError
from fab_sideboard_companion.ui import services, state
from fab_sideboard_companion.ui.icons import svg
from fab_sideboard_companion.ui.screens import importing, loadout_picker
from fab_sideboard_companion.ui.screens.common import (
    alert,
    card_md,
    deck_url,
    label,
    message_md,
    plain,
)
from fab_sideboard_companion.ui.state import Flash

if TYPE_CHECKING:
    from fab_sideboard_companion.ui.models import DeckView, ZoneLine

DELETE_GUARD_SECONDS = 1.0
"""How long "Delete permanently" ignores clicks after the dialog opens."""

_SPLIT_MODES = {
    PdfSplitMode.INFER: "Infer from Fabrary's matchups",
    PdfSplitMode.KEEP: "Keep my saved split",
}
_SPLIT_CAPTIONS = {
    PdfSplitMode.INFER: (
        "A sync from a decklist registration pdf works out main and sideboard again from its matchups; "
        "the review shows the moves as proposals. A decklist registration pdf without matchups keeps "
        "your saved split."
    ),
    PdfSplitMode.KEEP: (
        "A sync from a decklist registration pdf works like one from a card list txt: added copies and new cards go to "
        "main, removed copies come out of the sideboard first."
    ),
}
_FLAG_GROUPS = (
    (FlagLevel.ERROR, "Errors", "error"),
    (FlagLevel.WARNING, "Warnings", "warning"),
    (FlagLevel.INFO, "Info", "info"),
)


def _open_delete() -> None:
    state.put(state.DELETE_OPENED_AT, time.monotonic())


def _close_delete() -> None:
    state.put(state.DELETE_OPENED_AT, None)


def _delete_armed() -> bool:
    opened = state.get(state.DELETE_OPENED_AT)
    if not isinstance(opened, float):
        return False
    return time.monotonic() - opened >= DELETE_GUARD_SECONDS


@st.fragment(run_every=0.5)
def _delete_buttons(deck_id: int) -> None:
    armed = _delete_armed()
    cancel_col, _, delete_col = st.columns([1, 1, 1])
    if cancel_col.button("Cancel", key="delete_cancel"):
        _close_delete()
        st.rerun()
    if delete_col.button(
        "Delete permanently",
        type="primary",
        disabled=not armed,
        key="delete_confirm",
        width="stretch",
    ):
        if not _delete_armed():
            return
        _close_delete()
        try:
            name = services.delete_deck(deck_id)
        except DeckNotFoundError:
            name = "the deck"
        state.drop_flow()
        state.open_deck(None)
        state.flash(Flash.SUCCESS, f"Deleted {name}.")
        st.rerun()


@st.dialog("Delete deck", on_dismiss=_close_delete)
def _delete_dialog(deck_id: int, name: str) -> None:
    st.write(f"Delete {label(name)} and all its saved versions? This can't be undone.")
    st.write("")
    _delete_buttons(deck_id)


def _rename_key(deck_id: int) -> str:
    return f"rename_input_{deck_id}"


def _start_rename(deck_id: int) -> None:
    st.session_state.pop(_rename_key(deck_id), None)
    state.put(state.RENAMING, deck_id)


def _stop_rename(deck_id: int) -> None:
    st.session_state.pop(_rename_key(deck_id), None)
    state.put(state.RENAMING, None)


def _rename_form(view: DeckView) -> None:
    """Replace the title with a text box; Enter or Save renames, Cancel keeps."""
    with st.form(f"rename_form_{view.deck_id}", border=False):
        name = st.text_input(
            "Deck name",
            value=view.name,
            key=_rename_key(view.deck_id),
            label_visibility="collapsed",
        )
        save_col, cancel_col, _ = st.columns([1, 1, 6])
        saved = save_col.form_submit_button("Save", type="primary")
        cancelled = cancel_col.form_submit_button("Cancel")
    st.caption("Your own name for this deck. Syncs from Fabrary never change it.")
    if cancelled:
        _stop_rename(view.deck_id)
        st.rerun()
    if saved:
        try:
            stored = services.rename_deck(view.deck_id, name)
        except ValueError as error:
            st.warning(plain(str(error)))
            return
        except DeckNotFoundError:
            state.drop_flow()
            state.open_deck(None)
            st.rerun()
        _stop_rename(view.deck_id)
        state.flash(Flash.TOAST, f"Renamed to {stored}")
        st.rerun()


def _title(view: DeckView) -> bool:
    """Draw the title with its Rename button; return whether the rename box shows."""
    if state.get(state.RENAMING) == view.deck_id:
        _rename_form(view)
        return True
    title_col, button_col = st.columns([6, 1], vertical_alignment="center")
    title_col.title(label(view.name))
    button_col.button("Rename", on_click=_start_rename, args=(view.deck_id,))
    return False


def _set_split_mode(deck_id: int, key: str) -> None:
    mode = state.get(key)
    if isinstance(mode, PdfSplitMode):
        services.set_pdf_split_mode(deck_id, mode)


def _settings(deck_id: int, name: str, mode: PdfSplitMode) -> None:
    with st.expander("Deck settings", expanded=True):
        key = f"split_mode_{deck_id}"
        st.radio(
            "PDF split mode",
            list(_SPLIT_MODES),
            index=list(_SPLIT_MODES).index(mode),
            format_func=lambda m: _SPLIT_MODES[m],
            captions=[_SPLIT_CAPTIONS[m] for m in _SPLIT_MODES],
            key=key,
            on_change=_set_split_mode,
            args=(deck_id, key),
        )
        st.divider()
        st.button("Delete deck", on_click=_open_delete)
        st.caption(f"Permanently deletes {label(name)} and all its versions.")


def _flags(view: DeckView) -> None:
    """Draw the deck checks; hidden when there is nothing to say."""
    if view.flags is None:
        st.subheader("Deck checks")
        st.info("Silver Age deck checks arrive in a later version.")
        return
    if not view.flags:
        return
    st.subheader("Deck checks")
    st.caption("For information only: acknowledging warnings arrives with matchups.")
    for level, title, kind in _FLAG_GROUPS:
        flags = [flag for flag in view.flags if flag.level is level]
        if not flags:
            continue
        st.markdown(f"**{title} ({len(flags)})**")
        for flag in flags:
            alert(kind, message_md(flag.message))


def _zone_line(line: ZoneLine) -> str:
    icon = svg(line.icon) if line.icon else ""
    return f"{line.count} {icon}{card_md(line.key)}"


def _zones(view: DeckView) -> None:
    st.subheader("Decklist")
    columns = st.columns(2)
    for index, zone in enumerate(view.zones):
        with columns[0 if index == 0 else 1]:
            st.markdown(f"**{zone.label} ({zone.total})**")
            st.markdown(
                "  \n".join(_zone_line(line) for line in zone.lines),
                unsafe_allow_html=True,
            )


def draw_deck(deck_id: int) -> None:
    """Draw the open deck at its last approved version."""
    try:
        view = services.deck_view(deck_id)
    except DeckNotFoundError:
        state.drop_flow()
        state.open_deck(None)
        st.rerun()
    _title(view)
    st.caption(
        f"{label(view.hero)} · {services.format_name(view.format)} · turn order "
        f"default: {view.turn_order} · card data {label(view.card_db_version)} · "
        f"last modified {label(view.modified)}"
    )
    if view.fabrary_name is not None and view.fabrary_name != view.name:
        st.markdown(f"Fabrary name: **{plain(view.fabrary_name)}**")
    if view.link is not None:
        button_col, link_col = st.columns([1, 5], vertical_alignment="center")
        button_col.link_button("Open on Fabrary", deck_url(view.link))
        link_col.caption(label(view.link))
    else:
        st.caption(
            "No Fabrary link (imported from a decklist registration pdf, or the card list txt had none)."
        )
    if view.problem is not None:
        st.error(plain(view.problem))
    for column, metric in zip(st.columns(3), view.metrics, strict=False):
        with column:
            st.metric(metric.label, metric.value)
            if metric.caption:
                st.caption(metric.caption)
    _flags(view)
    _zones(view)
    if view.loadout is not None:
        st.subheader("Default loadout")
        loadout_picker.describe(view.loadout, view.hero)
    _settings(view.deck_id, view.name, view.split_mode)
    if state.get(state.DELETE_OPENED_AT) is not None:
        _delete_dialog(view.deck_id, view.name)


def draw_home() -> None:
    """Draw the open deck, or the empty states when none is open."""
    deck_id = state.open_deck_id()
    if deck_id is not None:
        draw_deck(deck_id)
        return
    if not services.list_decks():
        importing.draw(first_import=True)
        return
    st.subheader("No deck open")
    st.info(
        "Open a deck from the sidebar, or import one. An export whose Fabrary link "
        "matches a saved deck syncs into it; otherwise you choose a new deck or a "
        "saved deck with the same hero."
    )
