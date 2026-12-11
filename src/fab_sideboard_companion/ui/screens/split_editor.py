"""The split editor: move copies of deck cards between main and sideboard.

Deck cards only (equipment belongs to the Default loadout), one ``st.columns``
row per card; columns can't be tinted, so a changed row gets a "moved" badge.
"""

from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion import services
from fab_sideboard_companion.services.views import deck_views
from fab_sideboard_companion.services.views.models import SplitRow
from fab_sideboard_companion.ui import state
from fab_sideboard_companion.ui.markup import label
from fab_sideboard_companion.ui.screens.common import card_md

if TYPE_CHECKING:
    from fab_sideboard_companion.changes.sync_stage import StagedChange
    from fab_sideboard_companion.domain.decklist import DeckList

_ROW_WIDTHS = [5, 1.2, 1, 1, 1.2, 1]


def corrected(staged: StagedChange) -> DeckList:
    """Return the staged decklist with the user's split edits."""
    return services.with_side_edits(staged.decklist, state.side_edits())


def _set_side(row: SplitRow, side: int) -> None:
    state.side_edits()[row.key] = side


def _move(row: SplitRow, *, to_sideboard: bool) -> None:
    """Move one copy of ``row`` (a callback, so the counts are current on the rerun).

    The current sideboard copies come from the stored edits, not the drawn row,
    so quick double clicks are not lost.
    """
    current = state.side_edits().get(row.key, row.side)
    now = SplitRow(row.key, row.total, current, row.default_side)
    _set_side(row, deck_views.move_one_copy(now, to_sideboard=to_sideboard))


def _reset_row(row: SplitRow) -> None:
    _set_side(row, row.default_side)


def _reset() -> None:
    state.put(state.SIDE_EDITS, {})
    state.drop_worn()


def _row(row: SplitRow, *, disabled: bool) -> None:
    name, main, to_side, to_main, side, reset = st.columns(
        _ROW_WIDTHS, vertical_alignment="center"
    )
    moved = " :orange-badge[moved]" if row.differs else ""
    name.markdown(f"{card_md(row.key)}{moved}", unsafe_allow_html=True)
    main.markdown(f"{row.main}")
    key = str(row.key)
    to_side.button(
        "",
        icon=":material/arrow_forward:",
        key=f"split_side_{key}",
        help="Move one copy to the sideboard",
        disabled=disabled or not row.main,
        on_click=_move,
        args=(row,),
        kwargs={"to_sideboard": True},
    )
    to_main.button(
        "",
        icon=":material/arrow_back:",
        key=f"split_main_{key}",
        help="Move one copy to main",
        disabled=disabled or not row.side,
        on_click=_move,
        args=(row,),
        kwargs={"to_sideboard": False},
    )
    side.markdown(f"{row.side}")
    if row.differs and not disabled:
        reset.button(
            "",
            icon=":material/undo:",
            key=f"split_reset_{key}",
            help="Reset this row",
            on_click=_reset_row,
            args=(row,),
        )


def draw(staged: StagedChange, decklist: DeckList, *, disabled: bool = False) -> None:
    """Draw the counts heading, one row per deck card, the count line and the reset."""
    main, side = services.split_counts(decklist)
    st.markdown(f"#### Main {main} · Sideboard {side}")
    head = st.columns(_ROW_WIDTHS, vertical_alignment="center")
    for column, text in zip(
        head, ("Card", "Main", "Move", "", "Sideboard"), strict=False
    ):
        if text:
            column.caption(label(text))
    for row in services.split_rows(decklist, staged.decklist):
        _row(row, disabled=disabled)
    st.caption(services.count_line(decklist))
    st.button(
        "Reset all rows",
        type="tertiary",
        on_click=_reset,
        disabled=disabled,
        help="Back to the saved split",
    )
