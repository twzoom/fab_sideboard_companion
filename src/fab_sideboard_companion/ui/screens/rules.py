"""The deck page's Rules tab (#19): the general rules list, the editor, delete."""

from contextlib import suppress
from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING, cast

import streamlit as st

from fab_sideboard_companion.cards.database import UnknownCardError
from fab_sideboard_companion.domain.decklist import DeckListError
from fab_sideboard_companion.domain.enums import EquipZone
from fab_sideboard_companion.domain.rules import MAX_COUNT, MAX_NAME_LENGTH
from fab_sideboard_companion.domain.targets import parse_target
from fab_sideboard_companion.store.plans import MatchupNotFoundError, RuleNotFoundError
from fab_sideboard_companion.store.repo import DeckNotFoundError, NoDeckVersionError
from fab_sideboard_companion.ui import rule_views as rv
from fab_sideboard_companion.ui import services, state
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


def _read_swap(editor: rv.EditorState, action: rv.ConcreteSwapDraft) -> rv.ActionDraft:
    def rows(side: tuple[rv.SwapRow, ...]) -> tuple[rv.SwapRow, ...]:
        return tuple(
            replace(
                row,
                key=_value(_key(editor, f"r{row.uid}_card"), row.key),
                count=int(_value(_key(editor, f"r{row.uid}_count"), row.count)),
            )
            for row in side
        )

    return replace(action, outs=rows(action.outs), ins=rows(action.ins))


def _read_zone(editor: rv.EditorState, action: rv.ZoneDraft) -> rv.ActionDraft:
    prefix = f"a{action.uid}_"
    zone = _value(_key(editor, prefix + "zone"), action.zone)
    if zone != action.zone:
        return replace(action, zone=zone, item=None)
    item = _value(_key(editor, prefix + f"item_{action.zone.value}"), action.item)
    return replace(action, item=item)


def _read_action(editor: rv.EditorState, action: rv.ActionDraft) -> rv.ActionDraft:
    """Return ``action`` with the values of its widgets (as of the last run)."""
    prefix = f"a{action.uid}_"

    def get[T](field: str, current: T) -> T:
        return _value(_key(editor, prefix + field), current)

    match action:
        case rv.ConcreteSwapDraft():
            return _read_swap(editor, action)
        case rv.TagSwapDraft():
            return replace(
                action,
                cut_tag=get("cut", action.cut_tag),
                add_tag=get("add", action.add_tag),
                count=int(get("count", action.count)),
                concentrate=bool(get("concentrate", action.concentrate)),
            )
        case rv.AddCutDraft():
            return replace(
                action,
                key=get("card", action.key),
                add=get("mode", "Add" if action.add else "Cut") == "Add",
                copies=int(get("copies", action.copies)),
            )
        case rv.ZoneDraft():
            return _read_zone(editor, action)
        case rv.HandsDraft():
            return replace(
                action,
                hand1=get("hand1", action.hand1),
                hand2=get("hand2", action.hand2),
            )
        case rv.ModularDraft():
            return replace(
                action,
                item=get("item", action.item),
                wear=get("mode", "Wear" if action.wear else "Remove") == "Wear",
                count=int(get("count", action.count)),
            )


def _current(editor: rv.EditorState) -> rv.RuleDraft:
    """Return the editor's draft with every widget value read into it."""
    draft = editor.draft
    return replace(
        draft,
        name=str(_value(_key(editor, "name"), draft.name)),
        opponent_tags=tuple(_value(_key(editor, "tags"), draft.opponent_tags)),
        classes_talents=tuple(_value(_key(editor, "classes"), draft.classes_talents)),
        actions=tuple(_read_action(editor, a) for a in draft.actions),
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


def _tag_names(tags: Sequence[str]) -> dict[str, str]:
    return {t: t for t in tags}


def _count(key: str, value: int, title: str = "Count") -> None:
    _init(key, value)
    st.number_input(title, min_value=1, max_value=MAX_COUNT, step=1, key=key)


def _header(
    editor: rv.EditorState, number: int, action: rv.ActionDraft, *, last: bool
) -> None:
    left, right = st.columns([4, 3], vertical_alignment="center")
    left.markdown(f"**{number} · {rv.KIND_TITLES[action.kind]}**")
    up, down, remove = right.columns(3)
    up.button(
        "",
        icon=":material/arrow_upward:",
        key=_key(editor, f"a{action.uid}_up"),
        help="Move up",
        disabled=number == 1,
        on_click=_edit,
        args=(lambda d, uid=action.uid: rv.move_action(d, uid, -1),),
    )
    down.button(
        "",
        icon=":material/arrow_downward:",
        key=_key(editor, f"a{action.uid}_down"),
        help="Move down",
        disabled=last,
        on_click=_edit,
        args=(lambda d, uid=action.uid: rv.move_action(d, uid, 1),),
    )
    remove.button(
        "Remove",
        key=_key(editor, f"a{action.uid}_remove"),
        on_click=_edit,
        args=(lambda d, uid=action.uid: rv.remove_action(d, uid),),
    )


def _swap_side(
    editor: rv.EditorState,
    action: rv.ConcreteSwapDraft,
    rows: tuple[rv.SwapRow, ...],
    options: Sequence[rv.CardOption],
    *,
    outs: bool,
) -> None:
    names = _card_names(options)
    st.caption("Cut (main-deck cards)" if outs else "Bring in (sideboard cards)")
    for row in rows:
        pick, count, drop = st.columns([5, 1.5, 1], vertical_alignment="bottom")
        with pick:
            _pick(
                "Card",
                _key(editor, f"r{row.uid}_card"),
                names,
                row.key,
                "Pick a card",
            )
        with count:
            _count(_key(editor, f"r{row.uid}_count"), row.count)
        drop.button(
            "",
            icon=":material/close:",
            key=_key(editor, f"r{row.uid}_remove"),
            help="Remove this card",
            on_click=_edit,
            args=(lambda d, a=action.uid, r=row.uid: rv.remove_swap_row(d, a, r),),
        )
    st.button(
        "+ card",
        key=_key(editor, f"a{action.uid}_add_{'out' if outs else 'in'}"),
        on_click=_edit,
        args=(lambda d, a=action.uid, o=outs: rv.add_swap_row(d, a, outs=o),),
    )


def _tag_swap_fields(
    editor: rv.EditorState, action: rv.TagSwapDraft, options: rv.EditorOptions
) -> None:
    prefix = f"a{action.uid}_"
    cut, add, count = st.columns(3)
    with cut:
        _pick(
            "Cut tagged",
            _key(editor, prefix + "cut"),
            _tag_names(options.cut_tags),
            action.cut_tag,
            "Pick a tag",
        )
    with add:
        _pick(
            "Add tagged",
            _key(editor, prefix + "add"),
            _tag_names(options.tags),
            action.add_tag,
            "Pick a tag",
        )
    with count:
        _count(_key(editor, prefix + "count"), action.count)
    concentrate = _key(editor, prefix + "concentrate")
    _init(concentrate, action.concentrate)
    st.checkbox("Concentrate (cut every copy of the top card first)", key=concentrate)


def _fields(
    editor: rv.EditorState, action: rv.ActionDraft, options: rv.EditorOptions
) -> None:
    """Draw the fields of one action kind (Board G)."""
    prefix = f"a{action.uid}_"
    match action:
        case rv.ConcreteSwapDraft():
            _swap_side(editor, action, action.outs, options.cut_cards, outs=True)
            _swap_side(editor, action, action.ins, options.add_cards, outs=False)
        case rv.TagSwapDraft():
            _tag_swap_fields(editor, action, options)
        case rv.AddCutDraft():
            names = _card_names(options.deck_cards)
            card, mode, copies = st.columns([4, 2, 1.5])
            with card:
                _pick(
                    "Card",
                    _key(editor, prefix + "card"),
                    names,
                    action.key,
                    "Pick a card",
                )
            mode_key = _key(editor, prefix + "mode")
            _init(mode_key, "Add" if action.add else "Cut")
            mode.radio("Add or cut", ["Add", "Cut"], key=mode_key, horizontal=True)
            with copies:
                _count(_key(editor, prefix + "copies"), action.copies, "Copies")
        case rv.ZoneDraft():
            zone, item = st.columns(2)
            zone_key = _key(editor, prefix + "zone")
            _init(zone_key, action.zone)
            zone.selectbox(
                "Zone",
                list(EquipZone),
                key=zone_key,
                format_func=lambda z: z.value.capitalize(),
            )
            names = _card_names(options.zone_items[action.zone])
            with item:
                _pick(
                    "Item",
                    _key(editor, prefix + f"item_{action.zone.value}"),
                    names,
                    action.item,
                    "Leave empty",
                )
        case rv.HandsDraft():
            names = _card_names(options.hands_items)
            first, second = st.columns(2)
            with first:
                _pick(
                    "Hand 1",
                    _key(editor, prefix + "hand1"),
                    names,
                    action.hand1,
                    "(empty)",
                )
            with second:
                _pick(
                    "Hand 2",
                    _key(editor, prefix + "hand2"),
                    names,
                    action.hand2,
                    "(empty)",
                )
        case rv.ModularDraft():
            names = _card_names(options.modular_items)
            item, mode, count = st.columns([4, 2, 1.5])
            with item:
                _pick(
                    "Item",
                    _key(editor, prefix + "item"),
                    names,
                    action.item,
                    "Pick an item",
                )
            mode_key = _key(editor, prefix + "mode")
            _init(mode_key, "Wear" if action.wear else "Remove")
            mode.radio(
                "Wear or remove", ["Wear", "Remove"], key=mode_key, horizontal=True
            )
            with count:
                _count(_key(editor, prefix + "count"), action.count)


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
    st.markdown("**Actions** (run in this order)")
    for number, action in enumerate(draft.actions, start=1):
        with st.container(border=True):
            _header(editor, number, action, last=number == len(draft.actions))
            _fields(editor, action, options)
    kind_key = _key(editor, "kind")
    _init(kind_key, rv.KIND_CONCRETE)
    kind_col, add_col = st.columns([3, 1], vertical_alignment="bottom")
    kind_col.selectbox(
        "Add an action",
        list(rv.KIND_TITLES),
        key=kind_key,
        format_func=lambda k: rv.KIND_TITLES[k],
    )
    add_col.button(
        "Add action",
        key=_key(editor, "add_action"),
        on_click=_add_action,
        args=(kind_key,),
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


def _add_action(kind_key: str) -> None:
    kind = str(st.session_state.get(kind_key, rv.KIND_CONCRETE))
    _edit(lambda d: rv.add_action(d, kind))


def draw(deck_id: int) -> None:
    """Draw the Rules tab of the open deck."""
    editor = state.rule_editor()
    if editor is None or editor.hero is not None:
        _list(deck_id)
    else:
        draw_editor(deck_id, editor)
