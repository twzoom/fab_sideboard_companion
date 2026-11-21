"""The split editor (boards 5 and 6): move copies between main and sideboard."""

from typing import TYPE_CHECKING

import pandas as pd
import streamlit as st

from fab_sideboard_companion.ui import services, state
from fab_sideboard_companion.ui.markup import pitch_image, plain

if TYPE_CHECKING:
    from fab_sideboard_companion.changes.sync import StagedSync
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.ui.models import Counts, SplitRow

_EDIT_TAG = "your edit"


def corrected(staged: StagedSync) -> DeckList:
    """Return the staged decklist with the user's split edits."""
    return services.with_side_edits(staged.decklist, state.side_edits())


def _version() -> int:
    return int(str(state.get(state.EDITOR_VERSION, 0)))


def _apply(pair: int, editor_key: str, shown: list[SplitRow], side: Counts) -> None:
    """Take the data editor's edits into the session's split edits."""
    edited = st.session_state.get(editor_key, {}).get("edited_rows", {})
    new_side = dict(side)
    problems: list[str] = []
    for row_index, change in edited.items():
        value = change.get("Sideboard")
        if value is None:
            continue
        row = shown[int(row_index)]
        wanted = int(value)
        clamped = min(max(wanted, 0), row.total)
        if clamped != wanted:
            problems.append(
                f"{row.key} has {row.total} cop{'y' if row.total == 1 else 'ies'}: "
                f"the sideboard can hold 0 to {row.total}, not {wanted}."
            )
        new_side[row.key] = clamped
    state.side_edits()[pair] = new_side
    if pair:
        state.drop_worn()
    state.put(state.SPLIT_CLAMP, problems)
    state.put(state.EDITOR_VERSION, _version() + 1)


def _reset() -> None:
    state.put(state.SIDE_EDITS, {})
    state.drop_worn()
    state.put(state.SPLIT_CLAMP, [])
    state.put(state.EDITOR_VERSION, _version() + 1)


def _pair_editor(
    pair: int, staged: StagedSync, decklist: DeckList, *, only_default: bool
) -> None:
    rows = services.split_rows(decklist, pair)
    staged_side = {r.key: r.side for r in services.split_rows(staged.decklist, pair)}
    filter_col, only_col = st.columns([2, 3], vertical_alignment="bottom")
    needle = filter_col.text_input(
        "Filter cards", placeholder="Card name", key=f"split_filter_{pair}"
    )
    only = only_col.checkbox(
        "Only cards with sideboard copies or edits",
        value=only_default,
        key=f"split_only_{pair}",
    )
    shown = [
        row
        for row in rows
        if needle.casefold() in str(row.key).casefold()
        and (not only or row.side or row.side != staged_side.get(row.key, 0))
    ]
    pitches = [pitch_image(row.key) for row in shown]
    with_pitch = state.dots_on() and any(pitches)
    first: dict[str, list[object]] = {
        "Card": [row.key.name if with_pitch else str(row.key) for row in shown]
    }
    if with_pitch:
        first["Pitch"] = list(pitches)
    if pair:
        first["Slot"] = [row.slot for row in shown]
    columns: dict[str, list[object]] = first | {
        "Total": [row.total for row in shown],
        "Main": [row.main for row in shown],
        "Sideboard": [row.side for row in shown],
        "Edit": [
            _EDIT_TAG if row.side != staged_side.get(row.key, 0) else ""
            for row in shown
        ],
    }
    editor_key = f"split_editor_{pair}_{_version()}"
    if shown:
        st.data_editor(
            pd.DataFrame(columns),
            key=editor_key,
            hide_index=True,
            width="stretch",
            disabled=[name for name in columns if name != "Sideboard"],
            column_config={
                "Pitch": st.column_config.ImageColumn("Pitch", width="small"),
                "Sideboard": st.column_config.NumberColumn(
                    "Sideboard", min_value=0, step=1, format="%d"
                ),
            },
            on_change=_apply,
            args=(pair, editor_key, shown, {r.key: r.side for r in rows}),
        )
    else:
        st.caption("No card matches the filter.")
    hidden = len(rows) - len(shown)
    if hidden:
        st.caption(f"{hidden} more cards are hidden by the filter.")


def draw(staged: StagedSync, decklist: DeckList, *, only_default: bool) -> None:
    """Draw both tabs, the totals line and the reset button."""
    counts = [len(services.split_rows(staged.decklist, pair)) for pair in (0, 1)]
    tabs = st.tabs(
        [f"{name} ({n})" for name, n in zip(services.SPLIT_PAIRS, counts, strict=True)]
    )
    for pair, tab in enumerate(tabs):
        with tab:
            _pair_editor(pair, staged, decklist, only_default=only_default)
            if pair:
                st.caption(
                    "Moving equipment here starts the Default loadout above over "
                    "from this split."
                )
    clamp = state.get(state.SPLIT_CLAMP)
    if isinstance(clamp, list):
        for problem in clamp:
            st.error(plain(str(problem)))
    st.caption(services.count_line(decklist))
    all_main = staged.is_new and staged.split_mode is None
    label = "Reset to all in main" if all_main else "Reset to the staged split"
    st.button(label, type="tertiary", on_click=_reset)
