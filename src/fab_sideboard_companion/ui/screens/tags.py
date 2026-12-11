"""The deck page's Tags tab: card tags and rankings. Every edit saves at once."""

from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion import services
from fab_sideboard_companion.domain.tag_stats import tag_label
from fab_sideboard_companion.services.views import tag_views
from fab_sideboard_companion.store.repo import DeckNotFoundError
from fab_sideboard_companion.ui import state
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
                shown = (tag_label(t, view.role_options) for t in row.inferred)
                st.caption(label("Inferred: " + " · ".join(shown)))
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


def _opp_heroes_key(tag: str) -> str:
    return f"opp_heroes_{tag}"


def _opp_heroes_changed(deck_id: int, tag: str) -> None:
    heroes = st.session_state.get(_opp_heroes_key(tag))
    if isinstance(heroes, list):
        _attempt(lambda: _toast(services.set_opponent_heroes(deck_id, tag, heroes)))


def _toast(moves: tuple[str, ...]) -> None:
    """Say which heroes moved between the turn-order tags."""
    if moves:
        state.flash(Flash.TOAST, label(" ".join(moves)))


def _opp_open_rename(tag: str) -> None:
    state.put(state.OPP_RENAMING, tag)
    state.put(state.OPP_RENAME_ERROR, None)
    st.session_state[f"opp_rnin_{tag}"] = tag


def _opp_close_rename() -> None:
    state.put(state.OPP_RENAMING, None)
    state.put(state.OPP_RENAME_ERROR, None)


def _opp_save_rename(deck_id: int, old: str) -> None:
    new = state.text(f"opp_rnin_{old}") or ""
    try:
        stored = services.rename_opponent_tag(deck_id, old, new)
    except (ValueError, TypeError) as error:
        state.put(state.OPP_RENAME_ERROR, str(error))
        return
    except DeckNotFoundError:
        return
    _opp_close_rename()
    state.flash(Flash.TOAST, f"Renamed opponent tag {old} to {stored}")


def _opp_add(deck_id: int) -> None:
    name = state.text("opp_new_name") or ""
    heroes = st.session_state.get("opp_new_heroes")
    try:
        _, moves = services.add_opponent_tag(
            deck_id, name, heroes if isinstance(heroes, list) else []
        )
        _toast(moves)
    except (ValueError, TypeError) as error:
        state.put(state.OPP_NEW_ERROR, str(error))
        return
    except DeckNotFoundError:
        return
    state.put(state.OPP_NEW_ERROR, None)
    st.session_state["opp_new_name"] = ""
    st.session_state["opp_new_heroes"] = []


def _opp_rename_form(deck_id: int, tag: str) -> None:
    # No opponent key prefix may start another, or a tag's key could collide
    # (a tag "input_x").
    with st.form(f"opp_rnform_{tag}", border=False):
        st.text_input("New name", key=f"opp_rnin_{tag}")
        save_col, cancel_col, _ = st.columns([1, 1, 6])
        save_col.form_submit_button(
            "Save", type="primary", on_click=_opp_save_rename, args=(deck_id, tag)
        )
        cancel_col.form_submit_button("Cancel", on_click=_opp_close_rename)
    error = state.text(state.OPP_RENAME_ERROR)
    if error:
        st.warning(message_md(error))


def _opponent_tags(deck_id: int, section: tag_views.OpponentSection) -> None:
    st.subheader("Opponent tags")
    st.caption(
        'A general rule can match heroes by these tags. "Go first" and "Go '
        'second" also set your turn order against those heroes. Your own tags live '
        "while at least one hero has them or a matchup targets them; otherwise "
        "removing the last hero removes the tag."
    )
    for item in section.tags:
        st.session_state[_opp_heroes_key(item.tag)] = list(item.heroes)
    for item in section.tags:
        with st.container(border=True):
            title, used, rename = st.columns([4, 3, 1.5], vertical_alignment="center")
            title.markdown(f"**{label(item.tag)}**")
            used.caption(item.used_text)
            if item.builtin:
                pass
            elif state.get(state.OPP_RENAMING) == item.tag:
                _opp_rename_form(deck_id, item.tag)
            else:
                rename.button(
                    "Rename",
                    key=f"opp_rnbtn_{item.tag}",
                    on_click=_opp_open_rename,
                    args=(item.tag,),
                )
            st.multiselect(
                label(f"Heroes: {item.tag}"),
                options=list(section.hero_options),
                key=_opp_heroes_key(item.tag),
                placeholder="add hero...",
                label_visibility="collapsed",
                on_change=_opp_heroes_changed,
                args=(deck_id, item.tag),
            )
            if item.targeted:
                st.caption(
                    "Used by a tag matchup: the tag stays listed without heroes. "
                    "Renaming it renames the matchup."
                )
    with st.form("opp_new_form", border=False):
        st.markdown("**New opponent tag**")
        st.text_input("Tag name", key="opp_new_name")
        st.multiselect(
            "Heroes",
            options=list(section.hero_options),
            key="opp_new_heroes",
            placeholder="pick heroes...",
        )
        st.form_submit_button("Add tag", on_click=_opp_add, args=(deck_id,))
    error = state.text(state.OPP_NEW_ERROR)
    if error:
        st.warning(message_md(error))


def draw(deck_id: int) -> None:
    """Draw the Tags tab of the open deck."""
    view = services.tags_view(deck_id)
    if view is None:
        st.info("Tags need a readable decklist.")
        return
    _card_tags(deck_id, view)
    _rankings(deck_id, view)
    _opponent_tags(deck_id, view.opponent)
