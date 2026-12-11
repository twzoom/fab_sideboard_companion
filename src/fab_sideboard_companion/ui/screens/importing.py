"""The "Import Deck" page: one box for the card list txt and the registration pdf."""

import streamlit as st

from fab_sideboard_companion import services
from fab_sideboard_companion.services import import_box
from fab_sideboard_companion.ui import flow, state
from fab_sideboard_companion.ui.markup import line_label
from fab_sideboard_companion.ui.screens import drop_box
from fab_sideboard_companion.ui.screens.common import alert, label, lines, plain
lazy from fab_sideboard_companion.importers import InputKind

IMPORT_BUTTON = "import_run"
"""The "Import" button's key."""

_TITLE = "Import Deck"
_INTRO = (
    "New deck or sync: an export whose Fabrary link matches a saved deck syncs into "
    "it. Otherwise you choose."
)
_FIRST_INTRO = (
    'Import your first deck: in Fabrary use "Copy card list" and paste it here, drop '
    'the decklist registration pdf ("Print registration sheet"), or give both.'
)
_MAX_SHOWN_PROBLEMS = 8


def show_failure() -> None:
    """Show the last ``ImportFailedError``: bold first line, problems, advice."""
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


def _added() -> None:
    update = import_box.received(state.import_items(), drop_box.added())
    state.put(state.IMPORT_ITEMS, update.items)
    state.put(state.IMPORT_BOX_ERROR, update.problems)


def _remove(kind: InputKind) -> None:
    state.put(state.IMPORT_ITEMS, import_box.without(state.import_items(), kind))
    state.put(state.IMPORT_BOX_ERROR, ())


def _row(item: import_box.ImportItem) -> None:
    with st.container(border=True):
        text_col, remove_col = st.columns([6, 1], vertical_alignment="center")
        text_col.markdown(
            f"**{label(import_box.title(item))}** · {label(import_box.detail(item))}"
        )
        first = import_box.preview(item)
        if first is not None:
            text_col.caption(line_label(first))
        remove_col.button(
            "Remove",
            key=f"import_remove_{item.kind.value}",
            on_click=_remove,
            args=(item.kind,),
        )


def draw() -> None:
    """Draw the page (also the home page's body while no deck is saved)."""
    first_import = not services.list_decks()
    st.title(_TITLE)
    if first_import:
        st.write(_FIRST_INTRO)
    else:
        st.caption(_INTRO)
    show_failure()
    items = state.import_items()
    drop_box.mount(filled=bool(items), on_added=_added)
    for problem in state.import_problems():
        st.error(plain(problem))
    for item in items:
        _row(item)
    import_col, cancel_col, _ = st.columns([1, 1, 4])
    if import_col.button(
        "Import", type="primary", key=IMPORT_BUTTON, disabled=not items
    ):
        state.put(state.IMPORT_BOX_ERROR, ())
        with st.spinner("Reading the exports..."):
            flow.read_exports(items)
        st.rerun()
    if not first_import:
        cancel_col.button("Cancel", on_click=flow.cancel)
    st.caption("A new deck is created at once; a sync saves nothing until you confirm.")
