"""The deck page's Tags tab (#19): card tags and rankings. Every edit saves at once."""

from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion.store.repo import DeckNotFoundError
from fab_sideboard_companion.ui import services, state, tag_views
from fab_sideboard_companion.ui.screens.common import (
    alert,
    card_md,
    label,
    message_md,
)
from fab_sideboard_companion.ui.state import Flash

if TYPE_CHECKING:
    from collections.abc import Callable

    from fab_sideboard_companion.domain.cards import CardKey

_ROW_WIDTHS = [4, 1, 1, 1, 6]
_RANK_WIDTHS = [0.7, 5, 1, 1, 1.6]
SHOW_INFERRED = "tag_show_inferred"
RANK_TAG = "rank_tag"
RENAME_INPUT = "rank_rename_input"


def _core_key(key: CardKey) -> str:
    return f"tag_core_{key}"


def _roles_key(key: CardKey) -> str:
    return f"tag_roles_{key}"


def _attempt(call: Callable[[], object]) -> bool:
    """Run a library write; a refused edit becomes the tab's error message."""
    try:
        call()
    except (ValueError, TypeError, IndexError) as error:
        state.put(state.TAG_ERROR, str(error))
        return False
    except DeckNotFoundError:
        return False  # the page notices the deleted deck on its next draw
    return True


def _roles_changed(deck_id: int, key: CardKey) -> None:
    names = st.session_state.get(_roles_key(key))
    if isinstance(names, list):
        _attempt(lambda: services.set_role_tags(deck_id, key, names))


def _core_changed(deck_id: int, key: CardKey) -> None:
    locked = bool(st.session_state.get(_core_key(key)))
    _attempt(lambda: services.set_core(deck_id, key, locked=locked))


def _move(deck_id: int, tag: str, key: CardKey, index: int) -> None:
    _attempt(lambda: services.move_ranked(deck_id, tag, key, index))


def _open_rename(tag: str) -> None:
    state.put(state.TAG_RENAMING, tag)
    state.put(state.TAG_RENAME_ERROR, None)
    st.session_state[RENAME_INPUT] = tag


def _close_rename() -> None:
    state.put(state.TAG_RENAMING, None)
    state.put(state.TAG_RENAME_ERROR, None)


def _save_rename(deck_id: int, old: str) -> None:
    new = state.text(RENAME_INPUT) or ""
    try:
        stored = services.rename_role_tag(deck_id, old, new)
    except (ValueError, TypeError) as error:
        state.put(state.TAG_RENAME_ERROR, str(error))
        return
    except DeckNotFoundError:
        return
    st.session_state[RANK_TAG] = stored
    _close_rename()
    state.flash(Flash.TOAST, f"Renamed tag {old} to {stored}")


def _card_tags(deck_id: int, view: tag_views.TagsView) -> None:
    st.subheader("Card tags")
    show = st.toggle("Show inferred tags", key=SHOW_INFERRED)
    for row in view.rows:  # stored values are the truth: a refused edit resets
        st.session_state[_core_key(row.key)] = row.core
        st.session_state[_roles_key(row.key)] = list(row.roles)
    head = st.columns(_ROW_WIDTHS)
    titles = ("Card", "Main", "Side", "Core", "Role tags")
    for column, text in zip(head, titles, strict=True):
        column.caption(text)
    for row in view.rows:
        name, main, side, core, roles = st.columns(
            _ROW_WIDTHS, vertical_alignment="center"
        )
        name.markdown(card_md(row.key), unsafe_allow_html=True)
        main.markdown(str(row.main))
        side.markdown(str(row.side))
        core.checkbox(
            label(f"Core: {row.key}"),
            key=_core_key(row.key),
            label_visibility="collapsed",
            on_change=_core_changed,
            args=(deck_id, row.key),
        )
        with roles:
            st.multiselect(
                label(f"Role tags: {row.key}"),
                options=list(view.role_options),
                key=_roles_key(row.key),
                accept_new_options=True,
                placeholder="add...",
                label_visibility="collapsed",
                on_change=_roles_changed,
                args=(deck_id, row.key),
            )
            if show and row.inferred:
                st.caption(label("Inferred: " + " · ".join(row.inferred)))
    error = state.text(state.TAG_ERROR)
    if error:
        alert("error", message_md(error))
        st.session_state.pop(state.TAG_ERROR, None)


def _rename_form(deck_id: int, tag: str) -> None:
    with st.form("rank_rename_form", border=False):
        st.text_input("New name", key=RENAME_INPUT)
        save_col, cancel_col, _ = st.columns([1, 1, 6])
        save_col.form_submit_button(
            "Save", type="primary", on_click=_save_rename, args=(deck_id, tag)
        )
        cancel_col.form_submit_button("Cancel", on_click=_close_rename)
    error = state.text(state.TAG_RENAME_ERROR)
    if error:
        st.warning(message_md(error))


def _ranking_rows(
    deck_id: int, tag: str, rows: tuple[tag_views.RankingRow, ...]
) -> None:
    head = st.columns(_RANK_WIDTHS)
    for column, text in zip(head, ("#", "Card", "Main", "Side", ""), strict=True):
        if text:
            column.caption(text)
    last = len(rows) - 1
    for index, row in enumerate(rows):
        number, name, main, side, buttons = st.columns(
            _RANK_WIDTHS, vertical_alignment="center"
        )
        number.markdown(str(row.position))
        lock = " :material/lock:" if row.locked else ""
        name.markdown(card_md(row.key) + lock, unsafe_allow_html=True)
        main.markdown("-" if row.main is None else str(row.main))
        side.markdown(str(row.side))
        up_col, down_col = buttons.columns(2)
        up_col.button(
            "",
            icon=":material/arrow_upward:",
            key=f"rank_up_{row.key}",
            help="Move up",
            disabled=index == 0,
            on_click=_move,
            args=(deck_id, tag, row.key, index - 1),
        )
        down_col.button(
            "",
            icon=":material/arrow_downward:",
            key=f"rank_down_{row.key}",
            help="Move down",
            disabled=index == last,
            on_click=_move,
            args=(deck_id, tag, row.key, index + 1),
        )


def _rankings(deck_id: int, view: tag_views.TagsView) -> None:
    st.subheader("Rankings")
    if not view.options:
        st.caption("No card has a ranked tag yet.")
        return
    tags = [option.tag for option in view.options]
    if st.session_state.get(RANK_TAG) not in tags:
        st.session_state.pop(RANK_TAG, None)
    options = {option.tag: option for option in view.options}
    tag = st.selectbox(
        "Tag",
        tags,
        key=RANK_TAG,
        format_func=lambda t: label(options[t].label),
    )
    if tag is None:
        return
    st.caption(
        "Cuts walk this list from the top over match-deck copies; adds walk it over "
        "sideboard copies. " + label(tag_views.used_by_text(view.used_by[tag]))
    )
    if options[tag].kind == tag_views.KIND_ROLE:
        if state.get(state.TAG_RENAMING) == tag:
            _rename_form(deck_id, tag)
        else:
            st.button(
                "Rename",
                key="rank_rename_open",
                on_click=_open_rename,
                args=(tag,),
            )
    _ranking_rows(deck_id, tag, view.rankings[tag])


def draw(deck_id: int) -> None:
    """Draw the Tags tab of the open deck."""
    view = services.tags_view(deck_id)
    if view is None:
        st.info("Tags need a readable decklist.")
        return
    _card_tags(deck_id, view)
    _rankings(deck_id, view)
