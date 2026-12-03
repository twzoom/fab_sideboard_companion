"""The Default loadout section (boards B to D): slot rows, sideboard equipment.

The deck page's editor draws it with buttons (wear, to sideboard, leave empty)
over the worn state in ``state.WORN``; the deck page otherwise draws the same
rows without buttons. A pending sync's open pick shows only the open groups.
"""

from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion.domain.loadout import or_list
from fab_sideboard_companion.ui import services, state
from fab_sideboard_companion.ui.icons import svg
from fab_sideboard_companion.ui.markup import label
from fab_sideboard_companion.ui.models import ChoiceNeeded
from fab_sideboard_companion.ui.screens.common import (
    alert,
    card_md,
    names_text,
    plain,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.loadout import LoadoutChoice
    from fab_sideboard_companion.ui.models import (
        ConflictView,
        EquipmentView,
        LoadoutAnswer,
        LoadoutView,
        SlotRow,
        WornState,
    )

LEAVE_EMPTY = "Leave empty"
"""The button that answers a pending group with nothing equipped."""
_ROW_WIDTHS = [4, 1, 2]


def current_worn(base: DeckList, kept_choice: LoadoutChoice | None) -> WornState:
    """Return the edit's worn state: the edited one, or the split's own."""
    return state.worn() or services.initial_worn(base, kept_choice)


def _wear(worn: WornState, key: CardKey, decklist: DeckList) -> None:
    state.put(state.REVIEW_ERROR, None)
    try:
        state.put(state.WORN, services.wear(worn, key, decklist))
    except ValueError as error:
        state.put(state.REVIEW_ERROR, str(error))


def _take_off(worn: WornState, key: CardKey) -> None:
    state.put(state.WORN, services.take_off(worn, key))


def _leave_empty(worn: WornState, subject: str) -> None:
    state.put(state.WORN, services.leave_empty(worn, subject))


def _or_names(keys: Iterable[CardKey]) -> str:
    return or_list(card_md(key) for key in keys)


def _item(row: SlotRow, index: int, worn: WornState | None) -> None:
    line = row.items[index]
    if line.key is None:
        return
    note = f" ({line.note})" if line.note else ""
    text = f"{svg(line.icon)}{card_md(line.key)}{note}"
    if worn is None:
        st.markdown(text, unsafe_allow_html=True)
        return
    text_col, button_col, _ = st.columns(_ROW_WIDTHS, vertical_alignment="center")
    text_col.markdown(text, unsafe_allow_html=True)
    button_col.button(
        "To sideboard",
        key=f"take_off_{row.group}_{line.key}_{index}",
        on_click=_take_off,
        args=(worn, line.key),
    )


def _pick_label(key: CardKey, keys: Sequence[CardKey]) -> str:
    """Return the button label: the name, with the pitch if a name repeats."""
    same = sum(other.name == key.name for other in keys) > 1
    return label(str(key) if same else key.name)


def _wear_buttons(
    prefix: str, keys: Sequence[CardKey], worn: WornState, decklist: DeckList
) -> None:
    for key in keys:
        st.button(
            _pick_label(key, keys),
            key=f"pick_{prefix}_{key}",
            on_click=_wear,
            args=(worn, key, decklist),
        )


def _pick(
    prefix: str,
    keys: Sequence[CardKey],
    worn: WornState | None,
    decklist: DeckList | None,
    *,
    subject: str | None,
) -> None:
    """Draw ``Pick one``, a wear button per candidate, then "Leave empty".

    Read-only views (``worn`` is ``None``) show the candidates as text.
    ``subject`` is what "Leave empty" answers (``None``: no such button).
    """
    text = "Pick one or more" if prefix == "modular" else "Pick one"
    if worn is None or decklist is None:
        st.markdown(f":orange[{text}:] {_or_names(keys)}", unsafe_allow_html=True)
        return
    with st.container(horizontal=True, vertical_alignment="center"):
        # Orange only while the group blocks Confirm (it has a "Leave empty").
        st.markdown(f":orange[{text}]" if subject is not None else text)
        _wear_buttons(prefix, keys, worn, decklist)
        if subject is not None:
            st.button(
                LEAVE_EMPTY,
                key=f"leave_empty_{prefix}",
                on_click=_leave_empty,
                args=(worn, subject),
            )


def _row(row: SlotRow, worn: WornState | None, decklist: DeckList | None) -> None:
    with st.container(border=True):
        st.markdown(f"**{row.group}**")
        for index in range(len(row.items)):
            _item(row, index, worn)
        if row.pick:
            _pick(row.group, row.pick, worn, decklist, subject=row.group.lower())
        elif not row.items:
            left = worn is not None and row.group.lower() in worn.left_empty
            st.markdown(
                svg(row.icon) + (":gray[left empty]" if left else ":gray[empty]"),
                unsafe_allow_html=True,
            )
            if row.options and worn is not None:
                _pick(row.group, row.options, worn, decklist, subject=None)
            elif row.empty_note:
                st.caption(plain(row.empty_note))


def _side_entries(
    view: EquipmentView, worn: WornState | None, decklist: DeckList | None
) -> None:
    st.markdown(f"**Sideboard equipment ({len(view.sideboard)})**")
    seen: dict[CardKey, int] = {}
    for entry in view.sideboard:
        copy = seen.get(entry.key, 0)
        seen[entry.key] = copy + 1
        text_col, button_col, _ = st.columns(_ROW_WIDTHS, vertical_alignment="center")
        reason = "" if entry.can_wear else f" :gray[{plain(entry.reason)}]"
        text_col.markdown(f"{card_md(entry.key)}{reason}", unsafe_allow_html=True)
        if worn is not None and decklist is not None and entry.can_wear:
            button_col.button(
                "Wear",
                key=f"wear_{entry.key}_{copy}",
                on_click=_wear,
                args=(worn, entry.key, decklist),
            )


def _modular_groups(worn: WornState | None, decklist: DeckList | None) -> None:
    """List the pending modular group: it has no slot row of its own."""
    if worn is None or decklist is None:
        return
    for group in services.unanswered(worn):
        if group.subject != "modular":
            continue
        with st.container(border=True):
            st.markdown(f"**{group.title}**")
            _pick(
                "modular",
                group.candidates,
                worn,
                decklist,
                subject=group.subject,
            )


def _section(
    view: EquipmentView, worn: WornState | None, decklist: DeckList | None
) -> None:
    for row in view.rows:
        _row(row, worn, decklist)
    _modular_groups(worn, decklist)
    _side_entries(view, worn, decklist)


def _wearable(
    group: ConflictView, worn: WornState, decklist: DeckList
) -> list[CardKey]:
    """Return the candidates with a main-deck copy that still fits the slots."""
    found: list[CardKey] = []
    for key in group.candidates:
        if worn.worn.get(key, 0) >= group.copies[key]:
            continue  # another copy would be a card move from the sideboard
        try:
            services.wear(worn, key, decklist)
        except ValueError:
            continue
        found.append(key)
    return found


def _picked(group: ConflictView, worn: WornState, decklist: DeckList) -> None:
    """Draw one pending group of an open pick; more items may fit after the first."""
    st.markdown(f"**{group.title}**")
    if group.subject in {g.subject for g in services.unanswered(worn)}:
        _pick(group.subject, group.candidates, worn, decklist, subject=group.subject)
        return
    keys = [key for key in group.candidates if worn.worn.get(key)]
    text = ", ".join(card_md(key) for key in keys) or "left empty"
    st.markdown(f"Picked: {text}", unsafe_allow_html=True)
    more = _wearable(group, worn, decklist)
    if keys and more:
        with st.container(horizontal=True, vertical_alignment="center"):
            st.markdown("Also wear")
            _wear_buttons(group.subject, more, worn, decklist)


def draw_pick(decklist: DeckList, worn: WornState) -> None:
    """Draw only the pending groups of ``worn``: candidates and "Leave empty".

    No card moves: the candidates are main-deck equipment.
    """
    for group in worn.pending:
        with st.container(border=True):
            _picked(group, worn, decklist)
    if len(services.unanswered(worn)) < len(worn.pending):
        st.button("Reset picks", type="tertiary", on_click=state.drop_worn)


def draw_edit(decklist: DeckList, worn: WornState, answer: LoadoutAnswer) -> None:
    """Draw the editable section (``decklist`` is the final one)."""
    st.subheader("Default loadout")
    st.caption(
        f"What {plain(str(decklist.hero))} wears with no sideboarding. Every "
        "equipment card and weapon of the deck is listed here."
    )
    _section(services.equipment_view(decklist, worn), worn, decklist)
    for problem in answer.problems.values():
        st.error(plain(problem))


def draw_saved(
    equipment: EquipmentView, loadout: LoadoutView | ChoiceNeeded | None, hero: str
) -> None:
    """Draw the saved deck's section: the stale warning, then the rows."""
    st.subheader("Default loadout")
    if isinstance(loadout, ChoiceNeeded):
        reason = (
            "and the saved choice no longer applies"
            if loadout.stale
            else "and no default was picked"
        )
        conflicts = "\n".join(
            f"- {c.title}: {names_text(c.candidates)}" for c in loadout.conflicts
        )
        alert(
            "warning",
            f"The main-deck equipment doesn't fit {plain(hero)}'s slots {reason}. "
            f"These can't be equipped together:\n\n{conflicts}",
        )
        slots = " and ".join(c.title.lower() for c in loadout.conflicts)
        st.caption(
            f'Pick your {plain(slots)} equipment with "Edit deck": matchups and the '
            "PDF need it."
        )
    _section(equipment, None, None)
