"""The deck view (board 7) and the home page's empty states (board 2)."""

import time
from contextlib import suppress
from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion.changes.sync_stage import SPLIT_MODE_TITLES
from fab_sideboard_companion.domain.enums import FlagLevel, PdfSplitMode, TurnOrder
from fab_sideboard_companion.store.repo import DeckNotFoundError
from fab_sideboard_companion.ui import flow, services, state
from fab_sideboard_companion.ui.icons import svg
from fab_sideboard_companion.ui.matchup_views import order_words
from fab_sideboard_companion.ui.models import ChoiceNeeded, DroppedFile
from fab_sideboard_companion.ui.screens import (
    deck_edit,
    importing,
    loadout,
    matchup_import,
    matchups,
    rules,
    suggestions,
    tags,
)
from fab_sideboard_companion.ui.screens.common import (
    alert,
    card_md,
    deck_url,
    label,
    message_md,
    pitch_md,
    plain,
)
from fab_sideboard_companion.ui.state import Flash

if TYPE_CHECKING:
    from fab_sideboard_companion.ui.models import DeckView, ZoneLine

DELETE_GUARD_SECONDS = 1.0
"""How long "Delete permanently" ignores clicks after the dialog opens."""

_SPLIT_CAPTIONS = {
    PdfSplitMode.INFER: (
        "When a sync from a decklist registration pdf would split main and sideboard "
        "differently from your saved split, the review asks; Fabrary's split (from "
        "the matchups) is preselected."
    ),
    PdfSplitMode.KEEP: (
        "When a sync from a decklist registration pdf would split main and sideboard "
        "differently from your saved split, the review asks; your saved split is "
        "preselected."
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
        state.drop_matchup_offer()
        state.drop_matchup_import()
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
        # A deck deleted elsewhere: the next draw notices and leaves it.
        with suppress(DeckNotFoundError):
            services.set_pdf_split_mode(deck_id, mode)


MATCHUP_UPLOAD_CAPTION = (
    "Only heroes without a matchup are filled; existing matchups are never changed. "
    "The PDF's hero must be this deck's hero; matchup lines that no longer fit the "
    "deck are left out and marked with a warning."
)


def matchup_upload_key() -> str:
    """Return the Deck settings uploader's key (a new one clears it)."""
    return state.matchup_key("upload", state.get(state.MATCHUP_UPLOAD_VERSION, 0))


def settings_dropped() -> DroppedFile | None:
    """Return the PDF dropped in Deck settings; a file over 2 MB is never read."""
    upload = st.session_state.get(matchup_upload_key())
    if upload is None:
        return None
    if upload.size > services.MAX_UPLOAD_BYTES:
        return DroppedFile(upload.name, upload.size, b"")
    return DroppedFile(upload.name, upload.size, upload.getvalue())


def _matchup_upload(deck_id: int) -> None:
    """Draw "Import Fabrary matchups" (Board B): a dropped PDF is read at once."""
    st.markdown("**Import Fabrary matchups**")
    st.file_uploader(
        "Decklist registration pdf",
        type=["pdf"],
        key=matchup_upload_key(),
        label_visibility="collapsed",
    )
    st.caption(MATCHUP_UPLOAD_CAPTION + " Limit 2 MB.")
    matchup_import.draw_error()
    file = settings_dropped()
    if file is None:
        return
    state.put(
        state.MATCHUP_UPLOAD_VERSION,
        int(str(state.get(state.MATCHUP_UPLOAD_VERSION, 0))) + 1,
    )
    message = services.too_big(file)
    if message is None and not file.data.startswith(b"%PDF-"):
        message = "Drop the decklist registration pdf (a .pdf file)."
    if message is not None:
        state.put(state.MATCHUP_ERROR, (message, ()))
        st.rerun()
    with st.spinner("Reading the decklist registration pdf..."):
        flow.read_matchup_pdf(deck_id, file)
    st.rerun()


def _review_banner(*, pending: bool, pick: bool) -> None:
    """Draw the pending change review's banner (#30)."""
    if not pending:
        return
    with st.container(border=True):
        if pick:
            st.markdown(
                "**Review pending.** A change waits for your default loadout pick: "
                "answer it on the Deck tab. Matchups and the PDF still show the last "
                "approved state."
            )
            return
        st.markdown(
            "**Review pending.** A change is waiting for your review. Matchups and "
            "the PDF still show the last approved state."
        )
        if st.button("Review changes", key="cr_open", type="primary"):
            state.open_change_review()
            st.rerun()


def _import_notes(deck_id: int) -> None:
    """Draw "About this import" of a newly created deck, until dismissed."""
    notes = state.import_notes()
    if notes is None or notes.deck_id != deck_id:
        return
    with st.container(border=True):
        st.markdown(f"**About this import**  \n{plain(notes.split_line)}")
        if notes.hint is not None:
            st.markdown(plain(notes.hint))
        for note in notes.split_notes:
            alert("warning", f"Split: {message_md(note)}")
        if notes.split_notes:
            st.caption('Correct this with "Edit deck".')
        for warning in notes.warnings:
            alert("warning", f"Import: {message_md(warning)}")
        if notes.copied is not None:
            st.info(plain(notes.copied))
        title = f"Import log · {len(notes.log)} lines: every card of the export"
        with st.expander(title):
            st.markdown(
                "\n".join(f"- {pitch_md(plain(line))}" for line in notes.log),
                unsafe_allow_html=True,
            )
        st.button("Dismiss", key="ai_dismiss", on_click=state.drop_import_notes)


def _offer(deck_id: int, *, needs_pick: bool) -> None:
    """Draw the matchup import offer after a first import (Board A)."""
    parsed = state.matchup_offer(deck_id)
    if parsed is None or parsed.pdf is None:
        return
    count = len(parsed.pdf.matchups)
    with st.container(border=True):
        st.markdown(f"**Import the PDF's {count} Fabrary matchups?**")
        st.write(
            "Each becomes a matchup with its own swaps, loadout, turn order and "
            "note. You can do it later from Deck settings (with the PDF)."
        )
        import_col, dismiss_col, _ = st.columns([1, 1, 4])
        if import_col.button(
            "Import matchups…",
            type="primary",
            key="mi_offer_import",
            disabled=needs_pick,
        ):
            with st.spinner("Reading the matchups..."):
                flow.stage_matchups(deck_id, parsed)
            st.rerun()
        dismiss_col.button(
            "Not now", key="mi_offer_dismiss", on_click=state.drop_matchup_offer
        )
        if needs_pick:
            st.caption('Pick the default loadout first ("Edit deck").')


_TURN_TITLES = {
    TurnOrder.FIRST: "Go first",
    TurnOrder.SECOND: "Go second",
    TurnOrder.NO_PREFERENCE: "No preference",
}


def _set_turn_default(deck_id: int, key: str) -> None:
    order = state.get(key)
    if isinstance(order, TurnOrder):
        with suppress(DeckNotFoundError):
            services.set_turn_order_default(deck_id, order)


def _settings(deck_id: int, name: str, mode: PdfSplitMode, turn: TurnOrder) -> None:
    with st.expander("Deck settings", expanded=True):
        turn_key = f"turn_default_{deck_id}"
        st.radio(
            "Turn order default",
            list(_TURN_TITLES),
            index=list(_TURN_TITLES).index(turn),
            format_func=lambda order: _TURN_TITLES[order],
            key=turn_key,
            on_change=_set_turn_default,
            args=(deck_id, turn_key),
            horizontal=True,
        )
        st.divider()
        key = f"split_mode_{deck_id}"
        st.radio(
            "PDF split mode",
            list(SPLIT_MODE_TITLES),
            index=list(SPLIT_MODE_TITLES).index(mode),
            format_func=lambda m: SPLIT_MODE_TITLES[m],
            captions=[_SPLIT_CAPTIONS[m] for m in SPLIT_MODE_TITLES],
            key=key,
            on_change=_set_split_mode,
            args=(deck_id, key),
        )
        st.divider()
        _matchup_upload(deck_id)
        st.divider()
        st.button("Delete deck", on_click=_open_delete)
        st.caption(f"Permanently deletes {label(name)} and all its versions.")


def _flags(view: DeckView) -> None:
    """Draw the deck checks; hidden when there is nothing to say."""
    if not view.flags:
        return
    st.subheader("Deck checks")
    st.caption(
        "For information only: warnings of a matchup are acknowledged on its page."
    )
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


def _deck_body(view: DeckView) -> None:
    """Draw the editor while one is open, else the saved deck and "Edit deck"."""
    editing = state.deck_edit()
    before = None if editing is None else editing.before
    if editing is not None and before is not None and before.deck_id == view.deck_id:
        deck_edit.draw(editing)
        return
    if view.equipment is not None:
        st.button(
            "Edit deck",
            key="deck_edit",
            on_click=flow.start_edit,
            args=(view.deck_id,),
            disabled=view.review_pending,
        )
        if view.review_pending:
            st.caption("Apply or discard the pending review first.")
        loadout.draw_saved(view.equipment, view.loadout, view.hero)
    for column, metric in zip(st.columns(3), view.metrics, strict=False):
        with column:
            st.metric(metric.label, metric.value)
            if metric.caption:
                st.caption(metric.caption)
    _flags(view)
    _zones(view)


def draw_deck(deck_id: int) -> None:
    """Draw the open deck at its last approved version."""
    try:
        view = services.deck_view(deck_id)
    except DeckNotFoundError:
        state.drop_flow()
        state.open_deck(None)
        st.rerun()
    _title(view)
    turn = order_words(TurnOrder(view.turn_order))
    st.caption(
        f"{label(view.hero)} · {services.format_name(view.format)} · turn order "
        f"default: {turn} · card data {label(view.card_db_version)} · "
        f"last modified {label(view.modified)}"
    )
    if view.review_pending and state.deck_edit() is not None:
        state.drop_deck_edit()  # a change arrived under the open editor
    pick = services.pending_pick(view.deck_id) if view.review_pending else None
    _review_banner(pending=view.review_pending, pick=pick is not None)
    _import_notes(view.deck_id)
    _offer(view.deck_id, needs_pick=isinstance(view.loadout, ChoiceNeeded))
    suggestions.draw_offer(view.deck_id)
    deck_tab, tags_tab, rules_tab, matchups_tab = st.tabs(
        ["Deck", "Tags", "Rules", "Matchups"], key=state.DECK_TABS, on_change="rerun"
    )
    with deck_tab:
        _settings(view.deck_id, view.name, view.split_mode, TurnOrder(view.turn_order))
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
        if pick is not None:
            deck_edit.draw_pick(view.deck_id, pick)
        _deck_body(view)
    with tags_tab:
        tags.draw(view.deck_id)
    with rules_tab:
        suggestions.draw_section(view.deck_id)
        rules.draw(view.deck_id)
    with matchups_tab:
        matchups.draw(view.deck_id)
    if state.get(state.DELETE_OPENED_AT) is not None:
        _delete_dialog(view.deck_id, view.name)


def draw_home() -> None:
    """Draw the open deck, or the empty states when none is open."""
    deck_id = state.open_deck_id()
    if deck_id is not None:
        draw_deck(deck_id)
        return
    if not services.list_decks():
        importing.draw()
        return
    st.subheader("No deck open")
    st.info(
        "Open a deck from the sidebar, or import one. An export whose Fabrary link "
        "matches a saved deck syncs into it; otherwise you choose a new deck or a "
        "saved deck with the same hero."
    )
