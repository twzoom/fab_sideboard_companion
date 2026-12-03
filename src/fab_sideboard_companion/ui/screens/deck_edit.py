"""The deck page's editor and a pending sync's open loadout pick (#127)."""

from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion.ui import flow, services, state
from fab_sideboard_companion.ui.screens import change_review, loadout, split_editor
from fab_sideboard_companion.ui.screens.common import alert, message_md, plain

if TYPE_CHECKING:
    from fab_sideboard_companion.changes.sync_stage import StagedSync
    from fab_sideboard_companion.ui.models import LoadoutAnswer


def _error(key: str) -> None:
    error = state.text(key)
    if error is not None:
        st.error(plain(error))


def _changed(staged: StagedSync, answer: LoadoutAnswer) -> bool:
    """Whether saving ``answer`` would differ from the untouched edit."""
    worn = services.initial_worn(staged.decklist, staged.kept_choice)
    untouched = services.loadout_answer(staged.decklist, worn, staged.kept_choice)
    return (
        answer.decklist != staged.decklist
        or answer.choice != untouched.choice
        or bool(staged.left_out)
    )


def _buttons(staged: StagedSync, answer: LoadoutAnswer) -> None:
    _error(state.DECK_EDIT_ERROR)
    save_col, cancel_col, hint_col = st.columns([1, 1, 3], vertical_alignment="center")
    if save_col.button(
        "Save",
        key="deck_edit_save",
        type="primary",
        disabled=not (answer.ready and _changed(staged, answer)),
    ):
        flow.save_edit(staged, answer)
        st.rerun()
    cancel_col.button("Cancel", key="deck_edit_cancel", on_click=state.drop_deck_edit)
    if answer.missing:
        missing = ", ".join(title.lower() for title in answer.missing)
        hint_col.caption(f"Pick {missing} to save.")
    else:
        hint_col.caption(
            "Saves a new version. If a matchup would change, you review it first."
        )


def draw(staged: StagedSync) -> None:
    """Draw the editor of ``staged`` (a deck page edit): loadout, split, Save."""
    base = split_editor.corrected(staged)
    worn = loadout.current_worn(base, staged.kept_choice)
    answer = services.loadout_answer(base, worn, staged.kept_choice)
    for card in staged.left_out:
        problem = card.problem(staged.card_db_version)
        alert("warning", message_md(f"{card.key}: will be dropped on save, {problem}"))
    loadout.draw_edit(answer.decklist, worn, answer)
    _error(state.REVIEW_ERROR)
    st.subheader("Main and sideboard")
    st.caption(
        "Move copies one at a time. Deck cards only; equipment follows the default "
        "loadout."
    )
    split_editor.draw(staged, answer.decklist)
    st.divider()
    _buttons(staged, answer)


def draw_pick(deck_id: int, staged: StagedSync) -> None:
    """Draw the open loadout pick of the deck's pending change."""
    st.subheader("Pick the default loadout of the pending change")
    worn = loadout.current_worn(staged.decklist, staged.kept_choice)
    answer = services.loadout_answer(staged.decklist, worn, staged.kept_choice)
    loadout.draw_pick(staged.decklist, worn)
    for problem in answer.problems.values():
        st.error(plain(problem))
    _error(state.REVIEW_ERROR)
    if state.text(state.CHANGE_REVIEW_DISCARD) is not None:
        change_review.draw_discard(deck_id)
        return
    save_col, discard_col, _ = st.columns([1, 1, 4])
    choice = answer.choice
    if save_col.button(
        "Save pick",
        key="cr_pick_save",
        type="primary",
        disabled=not answer.ready or choice is None,
    ):
        if choice is not None:
            flow.save_pick(deck_id, choice)
        st.rerun()
    if discard_col.button("Discard", key="cr_pick_discard"):
        state.put(state.CHANGE_REVIEW_DISCARD, "yes")
        st.rerun()
    st.divider()
