"""The page of one matchup (#20): settings, result, flags, delete.

Widget keys of this page start with ``mu_`` (``state.MATCHUP_PAGE_PREFIX``); every
field saves at once through an ``on_change``/``on_click`` callback. Start values
are written into session state once per opened page, never passed as ``value=``,
and ``state.drop_matchup_page()`` pops them when the page closes.
"""

from contextlib import suppress
from functools import partial
from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion.domain.enums import FlagLevel
from fab_sideboard_companion.store.plans import MatchupNotFoundError, RuleNotFoundError
from fab_sideboard_companion.store.repo import DeckNotFoundError
from fab_sideboard_companion.ui import matchup_views as mv
from fab_sideboard_companion.ui import rule_views, services, state
from fab_sideboard_companion.ui.icons import svg
from fab_sideboard_companion.ui.screens import new_cards, rules, suggestions
from fab_sideboard_companion.ui.screens.common import (
    alert,
    card_md,
    dialog_button,
    label,
    message_md,
    plain,
    status_badge,
)
from fab_sideboard_companion.ui.state import Flash

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.ui.models import ZoneList

_FLAG_COLUMNS = [4, 1]
_LEVEL_KINDS = {
    FlagLevel.ERROR: "error",
    FlagLevel.WARNING: "warning",
    FlagLevel.INFO: "info",
}
_PAIR_CAPTION = "Quiet in every matchup where these two rules overlap."
_RULE_COLUMNS = [1, 0.5, 4, 3.2]
_TURN_LABELS = {mv.CHOICE_DEFAULT: "", "first": "Go first", "second": "Go second"}


def _back() -> None:
    state.drop_matchup_page()
    state.go(state.Page.HOME)


def _init(key: str, value: object) -> None:
    """Write a widget's start value once (never pass ``value=``: it would reset)."""
    if key not in st.session_state:
        st.session_state[key] = value


def _write(call: Callable[[], object]) -> None:
    """Run a service write; a refused one shows a one-time error, no traceback."""
    try:
        call()
    except (ValueError, MatchupNotFoundError, DeckNotFoundError) as error:
        state.put(state.MATCHUP_ERROR_KEY, str(error))


# --- Callbacks -----------------------------------------------------------------------


def _save_turn(deck_id: int, hero: str) -> None:
    order = mv.turn_order_from_choice(str(st.session_state["mu_turn"]))
    _write(lambda: services.set_matchup_turn_order(deck_id, hero, order))


def _save_fat(deck_id: int, hero: str) -> None:
    fat = bool(st.session_state["mu_fat"])
    _write(lambda: services.set_fat_deck(deck_id, hero, fat=fat))


def _save_note(deck_id: int, hero: str) -> None:
    text = str(st.session_state["mu_note"])
    _write(lambda: services.set_note(deck_id, hero, text))


def _mark_fat(deck_id: int, hero: str) -> None:
    _write(lambda: services.set_fat_deck(deck_id, hero, fat=True))
    st.session_state["mu_fat"] = True


def _acknowledge(deck_id: int, hero: str, fingerprint: str) -> None:
    _write(lambda: services.acknowledge(deck_id, hero, fingerprint))


def _withdraw(deck_id: int, hero: str, fingerprint: str) -> None:
    _write(lambda: services.withdraw_acknowledgment(deck_id, hero, fingerprint))


def _acknowledge_pair(deck_id: int, first: str, second: str) -> None:
    _write(lambda: services.acknowledge_pair(deck_id, first, second))


def _withdraw_pair(deck_id: int, first: str, second: str) -> None:
    _write(lambda: services.withdraw_pair(deck_id, first, second))


def _ask_delete() -> None:
    st.session_state[state.MATCHUP_DELETE] = True


def _close_delete() -> None:
    st.session_state.pop(state.MATCHUP_DELETE, None)


def _delete(deck_id: int, hero: str, shown: str) -> None:
    with suppress(MatchupNotFoundError, DeckNotFoundError):
        services.delete_matchup(deck_id, hero)
    _back()
    state.flash(Flash.TOAST, f"Deleted the matchup against {shown}.")


# --- Settings ------------------------------------------------------------------------


def _settings(deck_id: int, view: mv.MatchupPageView) -> None:
    hero = view.hero
    _init("mu_turn", mv.turn_choice(view.turn_order))
    _init("mu_note", view.note)
    labels = {
        **_TURN_LABELS,
        mv.CHOICE_DEFAULT: mv.automatic_label(
            view.deck_turn_default, view.tag_turn_order
        ),
    }
    st.radio(
        "Turn order",
        list(labels),
        format_func=labels.__getitem__,
        horizontal=True,
        key="mu_turn",
        on_change=_save_turn,
        args=(deck_id, hero),
    )
    if view.fat_deck_option:
        _init("mu_fat", view.fat_deck)
        st.checkbox(
            "Fat deck (more than 60 cards on purpose)",
            key="mu_fat",
            on_change=_save_fat,
            args=(deck_id, hero),
            help="Acknowledges the over-60 warning; the PDF prints the card count.",
        )
    st.text_area(
        "Notes",
        key="mu_note",
        on_change=_save_note,
        args=(deck_id, hero),
        help="Printed on the PDF as typed. Optional.",
    )
    if view.fabrary_name:
        st.caption(f'Imported from Fabrary as "{label(view.fabrary_name)}".')


# --- Result --------------------------------------------------------------------------


def _counted(items: Iterable[tuple[int, CardKey]]) -> str:
    return "  \n".join(f"{n}x {card_md(key)}" for n, key in items)


def _zone_md(zone: ZoneList) -> str:
    return "  \n".join(
        f"{line.count} {svg(line.icon) if line.icon else ''}{card_md(line.key)}"
        for line in zone.lines
    )


def _loadout(rows: tuple[mv.LoadoutRow, ...]) -> None:
    st.markdown("**Loadout**")
    for row in rows:
        line = row.line
        icon = svg(line.icon)
        if line.key is None:
            text = f"{icon}:gray[empty]"
        else:
            note = f" ({plain(line.note)})" if line.note else ""
            text = f"{icon}{card_md(line.key)}{note}"
        if row.changed:
            text += " :orange[changed]"
            if row.replaced is not None:
                text += f" :gray[instead of {plain(str(row.replaced))}]"
        st.markdown(text, unsafe_allow_html=True)


def _result(result: mv.ResultView) -> None:
    st.subheader("Result")
    st.caption(f"Match deck {result.match_deck_count} · {plain(result.turn_order)}")
    outs = sum(n for n, _ in result.outs)
    ins = sum(n for n, _ in result.ins)
    changed = any(row.changed for row in result.loadout)
    if not (outs or ins or changed):
        st.write("Plays the main deck and default loadout.")
    else:
        out_col, in_col = st.columns(2)
        out_col.markdown(f"**Out ({outs})**")
        out_col.markdown(_counted(result.outs) or ":gray[none]", unsafe_allow_html=True)
        in_col.markdown(f"**In ({ins})**")
        in_col.markdown(_counted(result.ins) or ":gray[none]", unsafe_allow_html=True)
        _loadout(result.loadout)
    with st.expander(f"Full match deck ({result.match_deck_count})"):
        for zone in result.full_deck:
            st.markdown(f"**{zone.label} ({zone.total})**")
            st.markdown(_zone_md(zone), unsafe_allow_html=True)


# --- Flags ---------------------------------------------------------------------------


def _open_flag(deck_id: int, hero: str, flag: mv.FlagView) -> None:
    text, button = st.columns(_FLAG_COLUMNS, vertical_alignment="center")
    with text:
        alert(_LEVEL_KINDS[flag.level], message_md(flag.message))
    if flag.kind == mv.KIND_WARNING:
        button.button(
            "Acknowledge",
            key=f"mu_ack_{flag.fingerprint}",
            on_click=_acknowledge,
            args=(deck_id, hero, flag.fingerprint),
        )
    elif flag.kind == mv.KIND_STACKING and flag.pair is not None:
        pair = flag.pair
        button.button(
            "Acknowledge pair",
            key=f"mu_pair_{pair.first}_{pair.second}",
            on_click=_acknowledge_pair,
            args=(deck_id, pair.first, pair.second),
        )
        button.caption(_PAIR_CAPTION)
    elif flag.kind == mv.KIND_FAT_DECK:
        button.button(
            "Mark as fat deck",
            key="mu_fat_flag",
            on_click=_mark_fat,
            args=(deck_id, hero),
        )


def _acknowledged(deck_id: int, hero: str, flag: mv.FlagView) -> None:
    text, button = st.columns(_FLAG_COLUMNS, vertical_alignment="center")
    if flag.kind == mv.KIND_STACKING and flag.pair is not None:
        pair = flag.pair
        text.markdown(f"Stacking: {message_md(flag.message)} (pair, every matchup)")
        button.button(
            "Withdraw",
            key=f"mu_unpair_{pair.first}_{pair.second}",
            on_click=_withdraw_pair,
            args=(deck_id, pair.first, pair.second),
        )
        return
    text.markdown(message_md(flag.message))
    button.button(
        "Withdraw",
        key=f"mu_withdraw_{flag.fingerprint}",
        on_click=_withdraw,
        args=(deck_id, hero, flag.fingerprint),
    )


def _flags(deck_id: int, hero: str, flags: mv.FlagsView) -> None:
    suggested = suggestions.matchup_rows(deck_id, hero)
    added = new_cards.matchup_cards(deck_id, hero)
    if not (flags.open or flags.infos or flags.acknowledged or suggested or added):
        return
    st.subheader("Flags")
    for flag in (*flags.open, *flags.infos):
        _open_flag(deck_id, hero, flag)
    new_cards.draw_flags(deck_id, hero, added)
    suggestions.draw_flags(deck_id, hero, suggested)
    if flags.acknowledged:
        with st.expander(f"Acknowledged ({len(flags.acknowledged)})"):
            for flag in flags.acknowledged:
                _acknowledged(deck_id, hero, flag)


# --- Delete --------------------------------------------------------------------------


def _impact_text(hero_rules: int, pairs: int) -> str:
    text = "Its notes, turn order, toggles and acknowledgments go with it"
    if hero_rules:
        rules = "1 hero rule" if hero_rules == 1 else f"{hero_rules} hero rules"
        text += f", and so do its {rules}"
    text += "."
    if pairs:
        what = (
            "1 acknowledged stacking warning"
            if pairs == 1
            else f"{pairs} acknowledged stacking warnings"
        )
        text += f" {what} of those rules go too."
    return text


def _delete_dialog(deck_id: int, hero: str, shown: str) -> None:
    def body() -> None:
        try:
            impact = services.matchup_delete_impact(deck_id, hero)
        except MatchupNotFoundError, DeckNotFoundError:
            _close_delete()
            st.rerun()
        text = _impact_text(impact.hero_rules, impact.pairs)
        target = "Unreleased" if impact.unreleased else "Not started"
        st.write(f"{text} {plain(shown)} goes back to {target}. This can't be undone.")
        delete_col, cancel_col, _ = st.columns([1, 1, 1])
        dialog_button(
            delete_col,
            "Delete matchup",
            partial(_delete, deck_id, hero, shown),
            key="mu_del_confirm",
            primary=True,
        )
        dialog_button(cancel_col, "Cancel", _close_delete, key="mu_del_cancel")

    title = f"Delete the matchup against {label(shown)}?"
    st.dialog(title, on_dismiss=_close_delete)(body)()


# --- Rules ---------------------------------------------------------------------------


def _toggle_rule(deck_id: int, hero: str, rule_id: str) -> None:
    on = bool(st.session_state[f"mu_rule_on_{rule_id}"])
    with suppress(RuleNotFoundError):  # deleted elsewhere: the row goes away
        _write(lambda: services.set_rule_enabled(deck_id, hero, rule_id, enabled=on))


def _move_hero_rule(deck_id: int, hero: str, rule_id: str, step: int) -> None:
    with suppress(RuleNotFoundError, DeckNotFoundError):
        services.move_rule(deck_id, rule_id, step, hero=hero)


def _ask_delete_rule(rule_id: str) -> None:
    state.put(state.RULE_DELETE, rule_id)


def _cancel_delete_rule() -> None:
    st.session_state.pop(state.RULE_DELETE, None)


def _delete_rule(deck_id: int, rule_id: str) -> None:
    with suppress(RuleNotFoundError, DeckNotFoundError):
        services.delete_rule(deck_id, rule_id)
    st.session_state.pop(state.RULE_DELETE, None)
    state.flash(Flash.TOAST, "Deleted the rule")


def _rule_delete_dialog(deck_id: int, row: mv.MatchupRuleRow) -> None:
    def body() -> None:
        try:
            impact = services.rule_delete_impact(deck_id, row.rule_id)
        except RuleNotFoundError, DeckNotFoundError:
            _cancel_delete_rule()
            st.rerun()
        st.write(rule_views.hero_impact_text(impact.pairs))
        delete_col, cancel_col, _ = st.columns([1, 1, 1])
        dialog_button(
            delete_col,
            "Delete rule",
            partial(_delete_rule, deck_id, row.rule_id),
            key="mu_rule_del_confirm",
            primary=True,
        )
        dialog_button(
            cancel_col, "Cancel", _cancel_delete_rule, key="mu_rule_del_cancel"
        )

    st.dialog(f'Delete "{label(row.title)}"?', on_dismiss=_cancel_delete_rule)(body)()


def _rule_row(
    deck_id: int, hero: str, row: mv.MatchupRuleRow, *, index: int, last: int
) -> None:
    """Draw one rule row; hero rules (``row.number is None``) also get buttons."""
    on_col, number, title, rest = st.columns(_RULE_COLUMNS, vertical_alignment="center")
    toggle_key = f"mu_rule_on_{row.rule_id}"
    st.session_state[toggle_key] = row.enabled
    on_col.toggle(
        "On",
        key=toggle_key,
        label_visibility="collapsed",
        on_change=_toggle_rule,
        args=(deck_id, hero, row.rule_id),
    )
    hero_rule = row.number is None
    number.markdown(str(index + 1 if hero_rule else row.number))
    title.markdown(f"**{label(row.title)}**")
    if row.caption:
        title.caption(label(row.caption))
    if not hero_rule:
        rest.markdown(label(row.condition))
        return
    up, down, edit, delete = rest.columns(4)
    up.button(
        "",
        icon=":material/arrow_upward:",
        key=f"mu_rule_up_{row.rule_id}",
        help="Move up",
        disabled=index == 0,
        on_click=_move_hero_rule,
        args=(deck_id, hero, row.rule_id, -1),
    )
    down.button(
        "",
        icon=":material/arrow_downward:",
        key=f"mu_rule_down_{row.rule_id}",
        help="Move down",
        disabled=index == last,
        on_click=_move_hero_rule,
        args=(deck_id, hero, row.rule_id, 1),
    )
    edit.button(
        "",
        icon=":material/edit:",
        key=f"mu_rule_edit_{row.rule_id}",
        help="Edit",
        on_click=rules.open_editor,
        args=(deck_id, row.rule_id, hero),
    )
    delete.button(
        "",
        icon=":material/delete:",
        key=f"mu_rule_del_{row.rule_id}",
        help="Delete",
        on_click=_ask_delete_rule,
        args=(row.rule_id,),
    )


def _rules_section(deck_id: int, hero: str, shown: str) -> None:
    editor = state.rule_editor()
    if editor is not None and editor.hero is not None:
        rules.draw_editor(deck_id, editor)
        return
    try:
        view = services.matchup_rules(deck_id, hero)
    except MatchupNotFoundError, DeckNotFoundError:
        return
    title_col, new_col = st.columns([5, 1], vertical_alignment="center")
    title_col.subheader(f"{label(shown)} rules ({len(view.hero_rules)})")
    new_col.button(
        "New hero rule",
        type="primary",
        key="mu_rule_new",
        on_click=rules.open_editor,
        args=(deck_id, None, hero),
    )
    if not view.hero_rules:
        st.caption("No rules for this hero yet.")
    for index, row in enumerate(view.hero_rules):
        _rule_row(deck_id, hero, row, index=index, last=len(view.hero_rules) - 1)
    st.subheader(
        f"General rules for {label(shown)} ({len(view.general)} of {view.general_total})"
    )
    st.caption(
        "Edit general rules on the deck's Rules tab. Switching one off here only affects this matchup."
    )
    for index, row in enumerate(view.general):
        _rule_row(deck_id, hero, row, index=index, last=0)
    pending = state.get(state.RULE_DELETE)
    for row in view.hero_rules:
        if row.rule_id == pending:
            _rule_delete_dialog(deck_id, row)


# --- Page ----------------------------------------------------------------------------


def _title(view: mv.MatchupPageView) -> None:
    """Draw the title and, under a shortened or nicknamed hero, the full name."""
    st.title(label(view.title))
    if view.full_name is not None:
        st.caption(label(view.full_name))


def _status_notes(view: mv.MatchupPageView) -> None:
    """Draw why the matchup is archived, or why it is not Ready yet."""
    if view.archived_reason is not None:
        st.write(f"Archived: {plain(view.archived_reason)}.")
    if view.reasons:
        st.write(f"Not Ready yet: {plain(', '.join(view.reasons))} (see Flags).")


def draw(deck_id: int, hero: str) -> None:
    """Draw the matchup page; a matchup or deck that is gone goes back to the deck."""
    try:
        view = services.matchup_page(deck_id, hero)
    except DeckNotFoundError, MatchupNotFoundError:
        _back()
        st.rerun()
    st.button("Back to deck", key="mu_back", on_click=_back)
    error = st.session_state.pop(state.MATCHUP_ERROR_KEY, None)
    if error is not None:
        st.error(plain(str(error)))
    if view is None:
        st.error("This matchup can't be shown: the decklist can't be read.")
        return
    _title(view)
    if view.status is not None:
        st.markdown(status_badge(view.status))
    _status_notes(view)
    if view.message is not None:
        st.info(plain(view.message))
        return
    _settings(deck_id, view)
    if view.result is not None:
        _result(view.result)
    if view.flags is not None:
        _flags(deck_id, hero, view.flags)
    _rules_section(deck_id, hero, view.label)
    st.button("Delete matchup…", key="mu_delete", on_click=_ask_delete)
    if state.get(state.MATCHUP_DELETE):
        _delete_dialog(deck_id, hero, view.label)
