"""The "Hero nicknames" page: app-wide, every change saves at once.

Keys: ``nick_back``, the form ``nick_add_form`` with ``nick_add_hero``,
``nick_add_name`` and ``nick_add``, and per nickname ``nick_edit_<hero>`` and
``nick_remove_<hero>``.
"""

from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion import services
from fab_sideboard_companion.domain.hero_names import NicknameError
from fab_sideboard_companion.ui import state
from fab_sideboard_companion.ui.markup import line_label
from fab_sideboard_companion.ui.screens.common import label, plain
from fab_sideboard_companion.ui.state import Flash

if TYPE_CHECKING:
    from fab_sideboard_companion.services.views.nickname_views import NicknameRow

ADD_HERO = "nick_add_hero"
ADD_NAME = "nick_add_name"
_EMPTIED = "Use Remove to delete a nickname."
_ROW_WIDTHS = [4, 3, 1]


def _edit_key(hero: str) -> str:
    return f"nick_edit_{hero}"


def _save(hero: str, nickname: str) -> bool:
    """Save a nickname; a refused one becomes the page's error message."""
    try:
        services.set_hero_nickname(hero, nickname)
    except NicknameError as error:
        state.put(state.NICKNAME_ERROR, str(error))
        return False
    return True


def _add() -> None:
    hero = state.text(ADD_HERO)
    if hero is None or not _save(hero, state.text(ADD_NAME) or ""):
        return
    # Writing the values resets the browser's fields; popping the keys doesn't.
    options = services.nicknames_view().options
    st.session_state[ADD_HERO] = options[0] if options else None
    st.session_state[ADD_NAME] = ""
    state.flash(Flash.TOAST, "Nickname saved")


def _edit(hero: str) -> None:
    nickname = state.text(_edit_key(hero)) or ""
    if nickname.strip():
        _save(hero, nickname)
    else:
        state.put(state.NICKNAME_ERROR, _EMPTIED)


def _row(row: NicknameRow) -> None:
    # The stored value is the truth: a refused edit resets.
    st.session_state[_edit_key(row.hero)] = row.nickname
    name_col, edit_col, remove_col = st.columns(
        _ROW_WIDTHS, vertical_alignment="center"
    )
    gone = "" if row.in_card_data else " (not in the card data)"
    name_col.markdown(line_label(f"{row.hero}{gone}"))
    edit_col.text_input(
        label(f"Nickname of {row.hero}"),
        key=_edit_key(row.hero),
        on_change=_edit,
        args=(row.hero,),
        label_visibility="collapsed",
    )
    remove_col.button(
        "Remove",
        key=f"nick_remove_{row.hero}",
        on_click=services.remove_hero_nickname,
        args=(row.hero,),
    )


def draw() -> None:
    """Draw the page."""
    state.keep_import_widgets()
    view = services.nicknames_view()
    st.title("Hero nicknames")
    st.caption(
        "A nickname replaces the hero's name on the Matchups tab, matchup pages "
        "and the PDF, for every deck."
    )
    st.button("Back", key="nick_back", on_click=state.close_nicknames)
    with st.form("nick_add_form"):
        st.selectbox("Hero", view.options, key=ADD_HERO)
        st.text_input("Nickname", key=ADD_NAME)
        st.form_submit_button("Add nickname", key="nick_add", on_click=_add)
    error = st.session_state.pop(state.NICKNAME_ERROR, None)
    if isinstance(error, str):
        st.error(plain(error))
    if not view.rows:
        st.caption("No nicknames yet.")
    for row in view.rows:
        _row(row)
