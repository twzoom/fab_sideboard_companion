"""The page of one matchup (#20): settings, result, flags, delete.

Widget keys of this page start with ``mu_`` (``state.MATCHUP_PAGE_PREFIX``); every
field saves at once through an ``on_change``/``on_click`` callback. Start values
are written into session state once per opened page, never passed as ``value=``,
and ``state.drop_matchup_page()`` pops them when the page closes.
"""

from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion.domain.enums import FlagLevel
from fab_sideboard_companion.store.plans import MatchupNotFoundError
from fab_sideboard_companion.store.repo import DeckNotFoundError
from fab_sideboard_companion.ui import matchup_views as mv
from fab_sideboard_companion.ui import services, state
from fab_sideboard_companion.ui.icons import svg
from fab_sideboard_companion.ui.screens.common import (
    alert,
    card_md,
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


def _save_short(deck_id: int, hero: str) -> None:
    text = str(st.session_state["mu_short"])
    _write(lambda: services.set_short_note(deck_id, hero, text))


def _save_full(deck_id: int, hero: str) -> None:
    text = str(st.session_state["mu_full"])
    _write(lambda: services.set_full_note(deck_id, hero, text))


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


def _delete(deck_id: int, hero: str) -> None:
    try:
        name = services.delete_matchup(deck_id, hero)
    except MatchupNotFoundError, DeckNotFoundError:
        name = hero
    _back()
    state.flash(Flash.TOAST, f"Deleted the matchup against {name}.")


# --- Settings ------------------------------------------------------------------------


def _settings(deck_id: int, view: mv.MatchupPageView) -> None:
    hero = view.hero
    _init("mu_turn", mv.turn_choice(view.turn_order))
    _init("mu_fat", view.fat_deck)
    _init("mu_short", view.short_note)
    _init("mu_full", view.full_note)
    default = view.deck_turn_default.value.capitalize()
    labels = {**_TURN_LABELS, mv.CHOICE_DEFAULT: f"Deck default ({default})"}
    st.radio(
        "Turn order",
        list(labels),
        format_func=labels.__getitem__,
        horizontal=True,
        key="mu_turn",
        on_change=_save_turn,
        args=(deck_id, hero),
    )
    st.checkbox(
        "Fat deck (more than 60 cards on purpose)",
        key="mu_fat",
        on_change=_save_fat,
        args=(deck_id, hero),
        help="Acknowledges the over-60 warning; the PDF prints the card count.",
    )
    st.text_input(
        "Short note (compact PDF)",
        key="mu_short",
        on_change=_save_short,
        args=(deck_id, hero),
    )
    st.text_area(
        "Full note (one-page PDF)",
        key="mu_full",
        on_change=_save_full,
        args=(deck_id, hero),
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
    if not (flags.open or flags.infos or flags.acknowledged):
        return
    st.subheader("Flags")
    for flag in (*flags.open, *flags.infos):
        _open_flag(deck_id, hero, flag)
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


def _delete_dialog(deck_id: int, hero: str) -> None:
    def body() -> None:
        try:
            impact = services.matchup_delete_impact(deck_id, hero)
        except MatchupNotFoundError, DeckNotFoundError:
            _close_delete()
            st.rerun()
        text = _impact_text(impact.hero_rules, impact.pairs)
        st.write(
            f"{text} {plain(hero)} goes back to Not started. This can't be undone."
        )
        delete_col, cancel_col, _ = st.columns([1, 1, 1])
        delete_col.button(
            "Delete matchup",
            type="primary",
            key="mu_del_confirm",
            on_click=_delete,
            args=(deck_id, hero),
        )
        cancel_col.button("Cancel", key="mu_del_cancel", on_click=_close_delete)

    title = f"Delete the matchup against {label(hero)}?"
    st.dialog(title, on_dismiss=_close_delete)(body)()


# --- Page ----------------------------------------------------------------------------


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
    st.title(label(view.title))
    if view.status is not None:
        st.markdown(status_badge(view.status))
    if view.reasons:
        st.write(f"Not Ready yet: {plain(', '.join(view.reasons))} (see Flags).")
    if view.message is not None:
        st.info(plain(view.message))
        return
    _settings(deck_id, view)
    if view.result is not None:
        _result(view.result)
    if view.flags is not None:
        _flags(deck_id, hero, view.flags)
    st.button("Delete matchup…", key="mu_delete", on_click=_ask_delete)
    if state.get(state.MATCHUP_DELETE):
        _delete_dialog(deck_id, hero)
