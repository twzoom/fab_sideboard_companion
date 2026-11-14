"""The default-loadout picker (boards 5 and 6) and the loadout's description."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion.ui import services
from fab_sideboard_companion.ui.icons import svg
from fab_sideboard_companion.ui.models import ChoiceNeeded, LoadoutView
from fab_sideboard_companion.ui.screens.common import (
    alert,
    card_label,
    card_md,
    label,
    message_md,
    names,
    names_text,
    plain,
)

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.loadout import LoadoutChoice
    from fab_sideboard_companion.ui.models import ConflictView, Counts


@dataclass(frozen=True)
class Picked:
    """The picker's answer: whether Confirm may go on, and the choice to pass."""

    answered: bool
    choice: Counts | None = None
    missing: tuple[str, ...] = field(default=())


def slots_markdown(loadout: LoadoutView) -> str:
    """Return a loadout's lines (icon, then card) and spares as Markdown/HTML.

    Hands come first; an empty slot shows its zone icon and "empty". Render
    with ``unsafe_allow_html=True`` (the icons are inline SVGs).
    """
    rows: list[str] = []
    for line in loadout.lines:
        if line.key is None:
            rows.append(f"{svg(line.icon)}:gray[{line.group}: empty]")
            continue
        note = f" ({line.note})" if line.note else ""
        rows.append(f"{svg(line.icon)}{card_md(line.key)}{note}")
    if loadout.spares:
        rows.append(
            f"**Not equipped:** {names(loadout.spares)} (count as sideboard equipment)"
        )
    return "  \n".join(rows)


LEAVE_EMPTY = "Leave empty"
"""The radio option (or checkbox) that answers a group with nothing equipped."""


def _signature(conflict: ConflictView) -> str:
    return "|".join(f"{key}:{n}" for key, n in sorted(conflict.copies.items()))


def _leave_empty_label(conflict: ConflictView) -> str:
    if conflict.subject == "hands":
        return f"{LEAVE_EMPTY} (no weapon or off-hand)"
    return LEAVE_EMPTY


def _option_label(option: CardKey | str) -> str:
    return option if isinstance(option, str) else card_label(option)


def _numbers(
    conflict: ConflictView, signature: str, picked: Counts, empty: set[str]
) -> None:
    left_empty = st.checkbox(
        _leave_empty_label(conflict), key=f"pick_{signature}_empty"
    )
    if left_empty:
        empty.add(conflict.subject)
    for key in conflict.candidates:
        copies = conflict.copies[key]
        label_col, input_col = st.columns([3, 1], vertical_alignment="center")
        label_col.markdown(f"{card_md(key)} (of {copies})", unsafe_allow_html=True)
        count = input_col.number_input(
            f"{card_label(key)} (of {copies})",
            min_value=0,
            max_value=copies,
            value=0,
            step=1,
            key=f"pick_{signature}_{key}",
            label_visibility="collapsed",
            disabled=left_empty,
        )
        if count:
            picked[key] = count


def _conflict(
    conflict: ConflictView, picks: dict[str, Counts], empty: set[str]
) -> DeltaGenerator:
    signature = _signature(conflict)
    picked: Counts = {}
    with st.container(border=True):
        st.markdown(f"**{conflict.title}**")
        st.caption(message_md(conflict.message), unsafe_allow_html=True)
        if conflict.uses_numbers:
            _numbers(conflict, signature, picked, empty)
        else:
            options: list[CardKey | str] = [
                *conflict.candidates,
                _leave_empty_label(conflict),
            ]
            answer = st.radio(
                label(conflict.title),
                options,
                index=None,
                format_func=_option_label,
                key=f"pick_{signature}",
                label_visibility="collapsed",
            )
            if isinstance(answer, str):
                empty.add(conflict.subject)
            elif answer is not None:
                picked[answer] = 1
        picks[conflict.subject] = picked
        return st.empty()


def draw(decklist: DeckList, kept_choice: LoadoutChoice | None) -> Picked:
    """Draw the picker when the main-deck equipment overflows the slots."""
    needed = services.loadout_choice_needed(decklist, kept_choice)
    if needed is None:
        return Picked(answered=True)
    st.subheader("Default loadout")
    st.write(
        f"The main-deck equipment doesn't fit {label(str(decklist.hero))}'s slots. "
        "Pick what is equipped by default, or leave a group empty; the rest stays "
        "available as sideboard equipment."
    )
    if needed.fixed:
        st.markdown(
            f"**Always equipped:** {names(needed.fixed)}", unsafe_allow_html=True
        )
    picks: dict[str, Counts] = {}
    empty: set[str] = set()
    slots = {c.subject: _conflict(c, picks, empty) for c in needed.conflicts}
    result = services.check_loadout_picks(decklist, needed, picks, empty)
    for subject, slot in slots.items():
        if subject in result.problems:
            slot.error(plain(result.problems[subject]))
        elif subject in result.fits:
            slot.caption(result.fits[subject])
        elif subject in result.unanswered:
            slot.caption(":orange[Not picked yet]")
    other = [text for subject, text in result.problems.items() if subject not in slots]
    for problem in other:
        st.error(plain(problem))
    titles = {c.subject: c.title for c in needed.conflicts}
    if result.loadout is not None and result.choice is not None:
        with st.container(border=True):
            st.markdown(slots_markdown(result.loadout), unsafe_allow_html=True)
        return Picked(answered=True, choice=result.choice)
    missing = tuple(
        titles.get(s, "a default loadout")
        for s in (*result.unanswered, *result.problems)
    )
    return Picked(answered=False, missing=missing)


def describe(loadout: LoadoutView | ChoiceNeeded, hero: str) -> None:
    """Draw the deck page's default loadout (board 7)."""
    if isinstance(loadout, LoadoutView):
        st.markdown(slots_markdown(loadout), unsafe_allow_html=True)
        if loadout.from_choice:
            st.caption(
                "Your pick from the last sync. The main-deck equipment overflows "
                "the slots, so it was chosen in the review."
            )
        return
    conflicts = "\n".join(
        f"- {c.title}: {names_text(c.candidates)}" for c in loadout.conflicts
    )
    reason = (
        "and the saved choice no longer applies"
        if loadout.stale
        else "and no default was picked"
    )
    alert(
        "warning",
        f"The main-deck equipment doesn't fit {plain(hero)}'s slots {reason}. These "
        f"can't be equipped together:\n\n{conflicts}",
    )
    if loadout.fixed:
        st.markdown(f"**Equipped:** {names(loadout.fixed)}", unsafe_allow_html=True)
    st.caption("The next sync's review asks for a new pick.")
