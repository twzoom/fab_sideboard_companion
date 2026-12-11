"""The "new class/tag matchup" dialog: Matchups tab.

Keys start with ``tgt_`` (``state.TARGET_WIDGET_PREFIX``): ``tgt_target``,
``tgt_create``, ``tgt_cancel``. Closing the dialog (``state.close_target``)
forgets them.
"""

import streamlit as st

from fab_sideboard_companion import services
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.matchup import PlanKey
from fab_sideboard_companion.store.repo import DeckNotFoundError
from fab_sideboard_companion.ui import state
from fab_sideboard_companion.ui.screens.common import dialog_button, label, plain

_ERROR = "tgt_error"
_TARGET = "tgt_target"


def _create(deck_id: int) -> None:
    name = st.session_state.get(_TARGET)
    if not isinstance(name, str):
        state.put(_ERROR, "Pick a class, talent or tag.")
        return
    try:
        services.create_target(deck_id, name)
    except ValueError as error:
        state.put(_ERROR, str(error))
        return
    except DeckNotFoundError:
        state.close_target()
        return
    state.open_matchup(PlanKey(CardKey(name)))


def draw_dialog(deck_id: int) -> None:
    """Draw the dialog while it is open."""
    if not state.target_dialog_open():
        return
    try:
        options = {option.name: option for option in services.target_options(deck_id)}
    except DeckNotFoundError:
        state.close_target()
        return

    def body() -> None:
        picked = st.selectbox(
            "Class, talent or opponent tag",
            options=list(options),
            index=None,
            format_func=lambda name: options[name].label,
            key=_TARGET,
            placeholder="Choose one",
        )
        if picked in options:
            st.caption(label(options[picked].covers))
        st.caption(
            "A target that already has a matchup is not offered (add variants on "
            "its page)."
        )
        error = st.session_state.pop(_ERROR, None)
        if error is not None:
            st.error(plain(str(error)))
        create_col, cancel_col, _ = st.columns([1, 1, 1])
        dialog_button(
            create_col,
            "Create",
            lambda: _create(deck_id),
            key="tgt_create",
            primary=True,
        )
        dialog_button(cancel_col, "Cancel", state.close_target, key="tgt_cancel")

    st.dialog("New class/tag matchup", on_dismiss=state.close_target)(body)()
