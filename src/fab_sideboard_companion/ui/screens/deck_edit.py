"""The Deck tab's always-live editor: default loadout and split.

Nothing is saved until "Save". The edit's stage is made afresh on each run
while nothing differs from the saved deck (so an undone change leaves no
state behind) and kept once something does. A pending sync whose loadout is
open is edited in the same editor and saved with it; while a matchup review
is pending the editor is drawn disabled.
"""

from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion import services
from fab_sideboard_companion.changes.sync_stage import SyncError
from fab_sideboard_companion.services.views import deck_views
from fab_sideboard_companion.ui import flow, state
from fab_sideboard_companion.ui.screens import change_review, loadout, split_editor
from fab_sideboard_companion.ui.screens.common import alert, message_md, plain

if TYPE_CHECKING:
    from fab_sideboard_companion.changes.sync_stage import StagedChange
    from fab_sideboard_companion.services.views.models import (
        DeckView,
        LoadoutAnswer,
        WornState,
    )

_EDIT = "edit"
_PICK = "pick"
PICK_INTRO = (
    "The synced decklist doesn't fit the slots; it isn't applied until you save."
)


def _error(key: str) -> None:
    error = state.text(key)
    if error is not None:
        st.error(plain(error))


def _initial(staged: StagedChange) -> WornState:
    return services.initial_worn(staged.decklist, staged.kept_choice, staged.kept_zones)


def _edited(staged: StagedChange) -> bool:
    """Whether the user changed anything on ``staged``."""
    if split_editor.corrected(staged) != staged.decklist:
        return True
    worn = state.worn()
    return worn is not None and not services.same_worn(worn, _initial(staged))


def _kept_stage(deck_id: int) -> StagedChange | None:
    """Return the stage the user's changes were made on, if there are any."""
    kept = state.deck_edit()
    before = None if kept is None else kept.before
    if kept is None or before is None or before.deck_id != deck_id:
        return None
    return kept if _edited(kept) else None


def _stage(deck_id: int, pick: StagedChange | None) -> StagedChange:
    """Return the stage to draw, dropping what no longer belongs to it."""
    mode = _PICK if pick is not None else _EDIT
    if state.get(state.DECK_EDIT_MODE) not in {None, mode}:
        state.drop_deck_edit()
    kept = _kept_stage(deck_id)
    if kept is None:
        state.drop_edit_changes()
    staged = pick or kept or services.stage_edit(deck_id)
    state.put(state.DECK_EDIT, staged)
    state.put(state.DECK_EDIT_MODE, mode)
    return staged


def _bar(
    deck_id: int, staged: StagedChange, answer: LoadoutAnswer, *, pick: bool
) -> None:
    """Draw Save and Cancel (or "Discard sync") once there is something to save."""
    if not (pick or staged.left_out or _edited(staged)):
        state.put(state.DECK_EDIT_ERROR, None)  # a refused Save was undone
        return
    with st.container(border=True):
        save_col, other_col, hint_col = st.columns(
            [1, 1.3, 4], vertical_alignment="center"
        )
        if save_col.button(
            "Save",
            key="cr_pick_save" if pick else "deck_edit_save",
            type="primary",
            disabled=not answer.ready or (pick and answer.choice is None),
        ):
            if pick:
                flow.save_pick(deck_id, staged, answer)
            else:
                flow.save_edit(staged, answer)
            st.rerun()
        if pick:
            if other_col.button("Discard sync", key="cr_pick_discard"):
                state.put(state.CHANGE_REVIEW_DISCARD, "yes")
                st.rerun()
        else:
            other_col.button(
                "Cancel", key="deck_edit_cancel", on_click=state.drop_deck_edit
            )
        if answer.missing:
            missing = ", ".join(title.lower() for title in answer.missing)
            hint_col.caption(f"Pick {plain(missing)} to save.")
        else:
            hint_col.caption(
                "Saves your changes. If a matchup would change, you review it first."
            )


def _split(staged: StagedChange, answer: LoadoutAnswer, *, disabled: bool) -> None:
    st.subheader("Main and sideboard")
    st.caption(
        "Move copies one at a time. Deck cards only; equipment follows the default "
        "loadout."
    )
    split_editor.draw(staged, answer.decklist, disabled=disabled)


def _locked(view: DeckView) -> None:
    """Draw the saved deck disabled: a matchup review is pending."""
    state.drop_deck_edit()
    staged = services.stage_edit(view.deck_id)
    worn = _initial(staged)
    answer = services.loadout_answer(staged.decklist, worn, staged.kept_choice)
    loadout.draw_heading(view.hero)
    st.info("Review pending. Finish or discard it before editing.")
    loadout.draw_rows(services.equipment_view(staged.decklist, worn), None, None)
    _split(staged, answer, disabled=True)


def _intro(view: DeckView, *, pick: bool) -> str:
    if pick:
        return PICK_INTRO
    return (
        f"The main-deck equipment doesn't fit {plain(view.hero)}'s slots "
        f"{deck_views.pick_reason(view.loadout_pick)}: matchups and the PDF need the pick."
    )


def _live(view: DeckView, pick: StagedChange | None) -> None:
    staged = _stage(view.deck_id, pick)
    base = split_editor.corrected(staged)
    worn = loadout.current_worn(_initial(staged))
    # One decklist rule: ``answer.decklist`` (``base`` with the worn items in
    # main) feeds the split editor, ``answer`` (choice, zones) feeds Save.
    answer = services.loadout_answer(base, worn, staged.kept_choice)
    loadout.draw_heading(view.hero)
    for card in staged.left_out:
        problem = card.problem(staged.card_db_version)
        alert("warning", message_md(f"{card.key}: will be dropped on save, {problem}"))
    shown = services.equipment_view(answer.decklist, worn)
    loadout.draw_warning(_intro(view, pick=pick is not None), shown.open_groups, worn)
    if pick is not None and state.text(state.CHANGE_REVIEW_DISCARD) is not None:
        change_review.draw_discard(view.deck_id)
        return
    loadout.draw_rows(shown, worn, answer.decklist)
    _split(staged, answer, disabled=False)
    # Last, with its hints and errors: nothing below it to shift when it appears.
    _bar(view.deck_id, staged, answer, pick=pick is not None)
    _error(state.DECK_EDIT_ERROR)
    _error(state.REVIEW_ERROR)
    for problem in answer.problems.values():
        if _edited(staged):
            st.error(plain(problem))


def draw(view: DeckView, pick: StagedChange | None) -> None:
    """Draw the deck's loadout and split; ``pick`` is a pending open loadout."""
    try:
        if view.review_pending and pick is None:
            _locked(view)
        else:
            _live(view, pick)
    except SyncError as error:
        st.error(plain(str(error)))
