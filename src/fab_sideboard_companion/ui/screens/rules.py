"""The deck page's Rules tab: the general rules list, the editor, delete."""

from contextlib import suppress
from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING, cast

import streamlit as st

from fab_sideboard_companion import services
from fab_sideboard_companion.cards.database import UnknownCardError
from fab_sideboard_companion.domain.decklist import DeckListError
from fab_sideboard_companion.domain.rules import MAX_COUNT, MAX_NAME_LENGTH, Side
from fab_sideboard_companion.domain.targets import parse_target
from fab_sideboard_companion.services.views import rule_views as rv
from fab_sideboard_companion.store.plans import MatchupNotFoundError, RuleNotFoundError
from fab_sideboard_companion.store.repo import DeckNotFoundError, NoDeckVersionError
from fab_sideboard_companion.ui import state
from fab_sideboard_companion.ui.screens.common import dialog_button, label, lines
from fab_sideboard_companion.ui.state import Flash

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.matchup import PlanKey

_ROW_WIDTHS = [0.5, 4, 3, 3.2]
_MISSING = object()
_UNREADABLE = (DeckListError, UnknownCardError, NoDeckVersionError)

_LIST_CAPTION = (
    "Applied top first to every hero their condition matches, before that hero's "
    "own rules. Hero rules (including the ones the Fabrary import made) are on "
    "each matchup's page."
)


# --- The editor's working copy -------------------------------------------------------


def _key(editor: rv.EditorState, *parts: object) -> str:
    """Return a widget key of this editor (counter and rule id keep rules apart).

    Key an action's or swap row's widgets by its ``uid``, never its position.
    """
    head = f"{state.RULE_WIDGET_PREFIX}{editor.counter}_{editor.rule_id or 'new'}"
    return "_".join([head, *map(str, parts)])


def _value[T](key: str, current: T) -> T:
    """Return the widget's value as of the last run, else ``current``."""
    found = st.session_state.get(key, _MISSING)
    return current if found is _MISSING else cast("T", found)


def _read_line(editor: rv.EditorState, line: rv.LineDraft) -> rv.LineDraft:
    """Return ``line`` with the values of its widgets (as of the last run)."""
    prefix = f"l{line.uid}_"

    def get[T](field: str, current: T) -> T:
        return _value(_key(editor, prefix + field), current)

    mode = "Add" if line.side is Side.ADD else "Remove"
    side = Side.ADD if get("side", mode) == "Add" else Side.REMOVE
    tag_line = get("type", "Tag" if line.tag_line else "Card") == "Tag"
    if side is not line.side or tag_line != line.tag_line:
        # The pickers offer other choices now: start them again.
        return replace(
            line, side=side, tag_line=tag_line, key=None, tag=None, replaces=None
        )
    key = get(f"card_{side.value}", line.key)
    return replace(
        line,
        key=key,
        tag=get(f"tag_{side.value}", line.tag),
        count=int(get("count", line.count)),
        concentrate=bool(get("concentrate", line.concentrate)),
        replaces=get("replaces", line.replaces) if side is Side.ADD else None,
    )


def _current(editor: rv.EditorState) -> rv.RuleDraft:
    """Return the editor's draft with every widget value read into it."""
    draft = editor.draft
    return replace(
        draft,
        name=str(_value(_key(editor, "name"), draft.name)),
        opponent_tags=tuple(_value(_key(editor, "tags"), draft.opponent_tags)),
        classes_talents=tuple(_value(_key(editor, "classes"), draft.classes_talents)),
        lines=tuple(_read_line(editor, line) for line in draft.lines),
    )


def _store(
    editor: rv.EditorState, draft: rv.RuleDraft, errors: tuple[str, ...] = ()
) -> None:
    state.put(state.RULE_EDITOR, replace(editor, draft=draft, errors=errors))


def _edit(change: Callable[[rv.RuleDraft], rv.RuleDraft]) -> None:
    """Read every widget into the draft, apply one structural change, keep it."""
    editor = state.rule_editor()
    if editor is not None:
        _store(editor, change(_current(editor)))


# --- Opening and closing -------------------------------------------------------------


def open_editor(
    deck_id: int,
    rule_id: str | None,
    plan: PlanKey | None = None,
    *,
    start: rv.RuleDraft | None = None,
) -> None:
    """Open the editor on a new rule or on ``rule_id`` (a callback).

    With ``plan`` it edits a hero rule on that matchup's page (no "When"
    section); a new one is on for ``plan`` only.
    A new rule starts as ``start``, else empty.
    """
    draft = start or rv.new_draft()
    try:
        if rule_id is not None:
            draft = rv.draft_from_rule(services.get_rule(deck_id, rule_id))
    except RuleNotFoundError, DeckNotFoundError:
        return
    count = int(str(state.get(state.RULE_COUNTER, 0))) + 1
    state.drop_rule_editor()
    state.put(state.RULE_COUNTER, count)
    state.put(state.RULE_EDITOR, rv.EditorState(rule_id, draft, count, plan=plan))


def close_editor() -> None:
    """Close the editor without saving (a callback)."""
    state.drop_rule_editor()


def _save(deck_id: int) -> None:
    editor = state.rule_editor()
    if editor is None:
        return
    draft = _current(editor)
    try:
        messages = services.save_rule(deck_id, draft, editor.rule_id, plan=editor.plan)
    except RuleNotFoundError, DeckNotFoundError, MatchupNotFoundError:
        state.drop_rule_editor()
        return
    if messages:
        _store(editor, draft, messages)
        return
    state.drop_rule_editor()
    state.flash(Flash.TOAST, "Saved the rule")


def _move(deck_id: int, rule_id: str, step: int) -> None:
    try:
        services.move_rule(deck_id, rule_id, step)
    except RuleNotFoundError, DeckNotFoundError:
        return


def _ask_delete(rule_id: str) -> None:
    state.put(state.RULE_DELETE, rule_id)


def _cancel_delete() -> None:
    st.session_state.pop(state.RULE_DELETE, None)


def _delete(deck_id: int, rule_id: str) -> None:
    with suppress(RuleNotFoundError, DeckNotFoundError):
        services.delete_rule(deck_id, rule_id)
    st.session_state.pop(state.RULE_DELETE, None)
    state.flash(Flash.TOAST, "Deleted the rule")


# --- The list ------------------------------------------------------------------------


def _delete_dialog(deck_id: int, row: rv.RuleRowView) -> None:
    def body() -> None:
        try:
            impact = services.rule_delete_impact(deck_id, row.rule_id)
        except RuleNotFoundError, DeckNotFoundError:
            _cancel_delete()
            st.rerun()
        st.write(rv.impact_text(impact.matchups, impact.pairs))
        delete_col, cancel_col, _ = st.columns([1, 1, 1])
        dialog_button(
            delete_col,
            "Delete rule",
            partial(_delete, deck_id, row.rule_id),
            key="rule_del_confirm",
            primary=True,
        )
        dialog_button(cancel_col, "Cancel", _cancel_delete, key="rule_del_cancel")

    st.dialog(f'Delete "{label(row.title)}"?', on_dismiss=_cancel_delete)(body)()


def _list(deck_id: int) -> None:
    rows = services.rules_tab(deck_id)
    title_col, new_col = st.columns([5, 1], vertical_alignment="center")
    title_col.subheader(f"General rules ({len(rows)})")
    new_col.button(
        "New rule",
        type="primary",
        key="rule_new",
        on_click=open_editor,
        args=(deck_id, None),
    )
    st.caption(_LIST_CAPTION)
    if not rows:
        st.info("No general rules yet.")
    last = len(rows) - 1
    for index, row in enumerate(rows):
        number, title, when, buttons = st.columns(
            _ROW_WIDTHS, vertical_alignment="center"
        )
        number.markdown(str(index + 1))
        title.markdown(f"**{label(row.title)}**")
        if row.caption:
            title.caption(label(row.caption))
        when.markdown(label(row.condition))
        when.caption(row.matches)
        up, down, edit, delete = buttons.columns(4)
        up.button(
            "",
            icon=":material/arrow_upward:",
            key=f"rule_up_{row.rule_id}",
            help="Move up",
            disabled=index == 0,
            on_click=_move,
            args=(deck_id, row.rule_id, -1),
        )
        down.button(
            "",
            icon=":material/arrow_downward:",
            key=f"rule_down_{row.rule_id}",
            help="Move down",
            disabled=index == last,
            on_click=_move,
            args=(deck_id, row.rule_id, 1),
        )
        edit.button(
            "",
            icon=":material/edit:",
            key=f"rule_edit_{row.rule_id}",
            help="Edit",
            on_click=open_editor,
            args=(deck_id, row.rule_id),
        )
        delete.button(
            "",
            icon=":material/delete:",
            key=f"rule_del_{row.rule_id}",
            help="Delete",
            on_click=_ask_delete,
            args=(row.rule_id,),
        )
    pending = state.get(state.RULE_DELETE)
    for row in rows:
        if row.rule_id == pending:
            _delete_dialog(deck_id, row)


# --- The editor ----------------------------------------------------------------------


def _init(key: str, value: object) -> None:
    """Write a widget's start value once (never pass ``value=``: it would reset)."""
    if key not in st.session_state:
        st.session_state[key] = value


def _pick[T](
    title: str,
    key: str,
    names: Mapping[T, str],
    current: T | None,
    none_label: str,
) -> None:
    """Draw a selectbox of ``names`` plus "nothing"; the current value stays offered."""
    choices: list[T | None] = [None, *names]
    if current is not None and current not in names:
        choices.append(current)
    _init(key, current)
    st.selectbox(
        label(title),
        choices,
        key=key,
        format_func=lambda v: none_label if v is None else label(names.get(v, str(v))),
    )


def _card_names(options: Sequence[rv.CardOption]) -> dict[CardKey, str]:
    return {o.key: o.label for o in options}


def _count(key: str, value: int, title: str = "Count") -> None:
    _init(key, value)
    st.number_input(title, min_value=1, max_value=MAX_COUNT, step=1, key=key)


def _line_header(editor: rv.EditorState, number: int, line: rv.LineDraft) -> None:
    left, right = st.columns([6, 1], vertical_alignment="center")
    left.markdown(f"**Line {number}**")
    right.button(
        "Remove",
        key=_key(editor, f"l{line.uid}_remove"),
        on_click=_edit,
        args=(lambda d, uid=line.uid: rv.remove_line(d, uid),),
    )


def _line_pickers(
    editor: rv.EditorState,
    line: rv.LineDraft,
    options: rv.EditorOptions,
    removed: Mapping[CardKey, str],
) -> None:
    prefix = f"l{line.uid}_"
    adding = line.side is Side.ADD
    if line.tag_line:
        tags = options.tags if adding else options.remove_tags
        _pick(
            "Tagged",
            _key(editor, prefix + f"tag_{line.side.value}"),
            rv.tag_names(tags),
            line.tag,
            "Pick a tag",
        )
        if not adding:
            concentrate = _key(editor, prefix + "concentrate")
            _init(concentrate, line.concentrate)
            st.checkbox(
                "Concentrate (cut every copy of the top card first)", key=concentrate
            )
        return
    cards = options.add_cards if adding else options.remove_cards
    _pick(
        "Card",
        _key(editor, prefix + f"card_{line.side.value}"),
        _card_names(cards),
        line.key,
        "Pick a card",
    )
    if adding and line.key in options.loadout:
        _pick(
            "Takes the place of",
            _key(editor, prefix + "replaces"),
            removed,
            line.replaces,
            "Pick the removed item",
        )


def _line_fields(
    editor: rv.EditorState,
    line: rv.LineDraft,
    options: rv.EditorOptions,
    removed: Mapping[CardKey, str],
) -> None:
    """Draw the fields of one line."""
    prefix = f"l{line.uid}_"
    side, kind, count = st.columns([2, 2, 1.5])
    side_key = _key(editor, prefix + "side")
    _init(side_key, "Add" if line.side is Side.ADD else "Remove")
    side.radio("Add or remove", ["Add", "Remove"], key=side_key, horizontal=True)
    kind_key = _key(editor, prefix + "type")
    _init(kind_key, "Tag" if line.tag_line else "Card")
    kind.radio("Target", ["Card", "Tag"], key=kind_key, horizontal=True)
    with count:
        _count(_key(editor, prefix + "count"), line.count)
    _line_pickers(editor, line, options, removed)


def _condition(
    deck_id: int, editor: rv.EditorState, draft: rv.RuleDraft, options: rv.EditorOptions
) -> None:
    st.markdown("**When**")
    tags_col, classes_col = st.columns(2)
    tags_key = _key(editor, "tags")
    _init(tags_key, list(draft.opponent_tags))
    tags_col.multiselect(
        "Opponent tags",
        options=sorted({*options.opponent_tags, *draft.opponent_tags}),
        key=tags_key,
        accept_new_options=True,
        placeholder="add...",
    )
    classes_key = _key(editor, "classes")
    _init(classes_key, list(draft.classes_talents))
    classes_col.multiselect(
        "Classes and talents",
        options=list(options.classes_talents),
        key=classes_key,
        format_func=rv.display_name,
        placeholder="e.g. Warrior, Lightning...",
    )
    matched = services.matched_heroes(deck_id, draft)
    now = ", ".join(matched) if matched else "no hero"
    targeted = services.matched_targets(deck_id, draft)
    st.caption(
        "Matches a hero with any of these (Essence counts). Now: "
        + label(now + targeted)
        + "."
    )


def draw_editor(deck_id: int, editor: rv.EditorState) -> None:
    """Draw the open editor (a hero editor has no "When" section)."""
    try:
        options = services.editor_options(deck_id, editor.rule_id)
    except _UNREADABLE:
        st.info("Rules need a readable decklist.")
        st.button("Cancel", key="rule_unreadable_cancel", on_click=close_editor)
        return
    except RuleNotFoundError:
        close_editor()
        st.rerun()
    draft = _current(editor)
    _store(editor, draft, editor.errors)
    hero_rule = editor.hero is not None and parse_target(editor.hero) is None
    kind = "hero rule" if hero_rule else "rule"
    st.subheader(f"New {kind}" if editor.rule_id is None else f"Edit {kind}")
    _shared_note(deck_id, editor)
    name_key = _key(editor, "name")
    _init(name_key, draft.name)
    st.text_input(f"Name (optional, up to {MAX_NAME_LENGTH} characters)", key=name_key)
    if editor.hero is None:
        _condition(deck_id, editor, draft, options)
    st.markdown("**Lines** (what the rule adds to and removes from the match deck)")
    removed = {
        line.key: str(line.key)
        for line in draft.lines
        if line.side is Side.REMOVE and line.key in options.loadout and line.key
    }
    for number, line in enumerate(draft.lines, start=1):
        with st.container(border=True):
            _line_header(editor, number, line)
            _line_fields(editor, line, options, removed)
    remove_col, add_col, _ = st.columns([1, 1, 4])
    remove_col.button(
        "+ Remove line",
        key=_key(editor, "add_remove_line"),
        on_click=_edit,
        args=(lambda d: rv.add_line(d, Side.REMOVE),),
    )
    add_col.button(
        "+ Add line",
        key=_key(editor, "add_add_line"),
        on_click=_edit,
        args=(lambda d: rv.add_line(d, Side.ADD),),
    )
    if editor.errors:
        st.error(lines(editor.errors))
    save_col, cancel_col, _ = st.columns([1, 1, 4])
    save_col.button(
        "Save rule",
        type="primary",
        key=_key(editor, "save"),
        on_click=_save,
        args=(deck_id,),
    )
    cancel_col.button("Cancel", key=_key(editor, "cancel"), on_click=close_editor)


def _shared_note(deck_id: int, editor: rv.EditorState) -> None:
    """Say which plans an edit of a shared hero rule changes."""
    if editor.plan is None or editor.rule_id is None:
        return
    try:
        on_in = services.rule_delete_impact(deck_id, editor.rule_id).on_in
    except RuleNotFoundError, DeckNotFoundError:
        return
    if on_in:
        names = label(rv.plan_names(on_in))
        st.caption(f"Changes apply to every plan that has it on: {names}.")


def draw(deck_id: int) -> None:
    """Draw the Rules tab of the open deck."""
    editor = state.rule_editor()
    if editor is None or editor.hero is not None:
        _list(deck_id)
    else:
        draw_editor(deck_id, editor)
