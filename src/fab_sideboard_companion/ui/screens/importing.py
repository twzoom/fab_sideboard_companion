"""The import box (board 3): paste the card list txt and/or drop the decklist registration pdf."""

import streamlit as st

from fab_sideboard_companion.ui import flow, services, state
from fab_sideboard_companion.ui.models import DroppedFile
from fab_sideboard_companion.ui.screens.common import alert, lines, plain

_INTRO = (
    "An export whose Fabrary link matches a saved deck syncs into that deck. "
    "Otherwise you choose: a new deck, or a saved deck with the same hero."
)
_MAX_SHOWN_PROBLEMS = 8


def upload_key() -> str:
    """Return the uploader's widget key (a new one clears the uploader)."""
    return f"{state.IMPORT_UPLOAD}_{state.get(state.UPLOAD_VERSION, 0)}"


def dropped() -> DroppedFile | None:
    """Return the dropped file; a file over 2 MB is never read."""
    upload = st.session_state.get(upload_key())
    if upload is None:
        return None
    if upload.size > services.MAX_UPLOAD_BYTES:
        return DroppedFile(upload.name, upload.size, b"")
    return DroppedFile(upload.name, upload.size, upload.getvalue())


def show_failure() -> None:
    """Show the last ``ImportFailed``: bold first line, problems, advice."""
    failure = state.get(state.IMPORT_ERROR)
    if not isinstance(failure, tuple):
        return
    reason, problems = failure
    if not problems:
        st.error(plain(reason))
        return
    reason_lines = reason.splitlines()
    advice = reason_lines[-1] if len(reason_lines) > 1 else ""
    shown = list(problems[:_MAX_SHOWN_PROBLEMS])
    body = f"**{plain(reason_lines[0])}**\n\n{lines(shown)}\n\n{plain(advice)}"
    alert("error", body)
    if len(problems) > _MAX_SHOWN_PROBLEMS:
        with st.expander(f"Show all {len(problems)} problems"):
            st.markdown(lines(list(problems)), unsafe_allow_html=True)


def draw(*, first_import: bool = False) -> None:
    """Draw the import box (the home page's body when no deck is saved)."""
    if first_import:
        st.subheader("Import your first deck")
        st.write(
            'In Fabrary, use "Copy card list" and paste the card list txt, drop the '
            'decklist registration pdf ("Print registration sheet"), '
            "or give both. Nothing is saved until you confirm the review."
        )
    else:
        st.title("Import or sync a deck")
        st.caption(_INTRO)
    show_failure()
    left, right = st.columns(2, gap="large")
    with left:
        st.text_area("Card list txt", height=300, key=state.IMPORT_TEXT)
        st.caption('From Fabrary: "Copy card list".')
    with right:
        st.file_uploader(
            "Decklist registration pdf, or the card list txt as a .txt file",
            type=["pdf", "txt"],
            key=upload_key(),
        )
        st.caption(
            "Optional. A decklist registration pdf also gives the main/sideboard split (per the deck's "
            "PDF split mode). A dropped .txt file counts as the card list txt. "
            "Limit 2 MB."
        )
    file = dropped()
    too_big = None if file is None else services.too_big(file)
    if too_big is not None:
        st.error(plain(too_big))
    text = state.text(state.IMPORT_TEXT) or ""
    st.caption(
        "Give the card list txt, the decklist registration pdf, or both (they must be of the same "
        "deck version). Nothing is saved until you confirm the review."
    )
    nothing = not text.strip() and file is None
    read_col, cancel_col, _ = st.columns([1, 1, 4])
    if read_col.button(
        "Read exports", type="primary", disabled=nothing or too_big is not None
    ):
        with st.spinner("Reading the exports..."):
            flow.read_exports(text, file)
        st.rerun()
    if not first_import:
        cancel_col.button("Cancel", on_click=flow.cancel)
