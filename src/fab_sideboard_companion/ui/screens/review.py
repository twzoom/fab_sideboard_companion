"""The sync review: one page; asks for the split only when it matters.

A new deck has no review (``flow`` creates it at once); its failures show here.
"""

from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion import services
from fab_sideboard_companion.changes.sync_target import NEW_DECK
from fab_sideboard_companion.domain.enums import PdfSplitMode
from fab_sideboard_companion.ui import flow, state
from fab_sideboard_companion.ui.screens.common import (
    alert,
    label,
    message_md,
    pitch_md,
    plain,
)
from fab_sideboard_companion.ui.state import Page

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fab_sideboard_companion.changes.diff import DecklistDiff
    from fab_sideboard_companion.changes.sync_stage import StagedSync
    from fab_sideboard_companion.domain.decklist import DeckList

_SPLIT_TITLES = {
    PdfSplitMode.KEEP: "Keep my saved split",
    PdfSplitMode.INFER: "Use Fabrary's split",
}
_SPLIT_KEY = "review_split_mode"


def _chose_split_mode() -> None:
    mode = st.session_state.get(_SPLIT_KEY)
    if isinstance(mode, PdfSplitMode):
        flow.choose_split_mode(mode)


def _bullets(lines: Sequence[str]) -> None:
    st.markdown(
        "\n".join(f"- {pitch_md(plain(line))}" for line in lines),
        unsafe_allow_html=True,
    )


def _split(staged: StagedSync) -> None:
    """Draw the split choice, only when the two splits give different decklists."""
    other = staged.other_split
    mode = staged.split_mode
    if other is None or mode is None:
        if mode is not None and not staged.export.pdf_has_matchups:
            st.caption("The PDF has no matchups, so your saved split is kept.")
        return
    splits: dict[PdfSplitMode, DeckList] = {
        mode: staged.decklist,
        other.mode: other.decklist,
    }
    st.subheader("Main and sideboard split")
    modes = list(_SPLIT_TITLES)
    st.radio(
        "Main and sideboard split",
        modes,
        index=modes.index(mode),
        format_func=lambda m: _SPLIT_TITLES[m],
        captions=[services.option_caption(staged, splits[m]) for m in modes],
        key=_SPLIT_KEY,
        on_change=_chose_split_mode,
        label_visibility="collapsed",
    )
    differences = services.split_differences(
        splits[PdfSplitMode.KEEP], splits[PdfSplitMode.INFER]
    )
    cards = "card" if len(differences) == 1 else "cards"
    with st.container(border=True):
        st.markdown(f"**Differences between the two · {len(differences)} {cards}**")
        _bullets(differences)


def _import_log(staged: StagedSync) -> None:
    summary = services.export_diff(staged.decklist).human_summary()
    with st.expander(f"Import log · {len(summary)} lines: every card of the export"):
        _bullets(summary)


def _groups(diff: DecklistDiff) -> list[tuple[str, list[str]]]:
    """Slice ``human_summary()`` into its groups (empty groups dropped)."""
    summary = list(diff.human_summary())
    sizes = (
        ("Added", len(diff.added)),
        ("Cut", len(diff.cut)),
        ("Moved", len(diff.moves)),
        ("Count changes", len(diff.count_changed)),
        ("Other zone changes", len(diff.rezoned)),
    )
    groups: list[tuple[str, list[str]]] = []
    start = 0
    for title, size in sizes:
        if size:
            groups.append((title, summary[start : start + size]))
        start += size
    return groups


def _diff_lines(staged: StagedSync) -> None:
    groups = _groups(services.review_diff(staged, staged.decklist))
    if not groups:
        st.markdown("No changes to the decklist.")
    for title, group in groups:
        st.markdown(f"**{title} · {len(group)}**")
        _bullets(group)


def _has_text() -> bool:
    parsed = state.parsed()
    return parsed is not None and parsed.text is not None


def _sources(staged: StagedSync) -> str:
    if _has_text() and staged.split_mode is not None:
        return "Card list txt and decklist registration pdf"
    return "Card list txt only" if _has_text() else "Decklist registration pdf only"


def _notes(staged: StagedSync) -> None:
    for note in staged.export.split_notes:
        alert("warning", f"Split: {message_md(note.message)}")
    for warning in staged.export.warnings:
        alert("warning", f"Import: {message_md(warning)}")
    if staged.export.split_notes:
        st.caption("Correct this on the Deck tab after confirming.")


def _confirm_choice(staged: StagedSync) -> None:
    """Confirm, re-saving what the deck wears; an open pick stays open."""
    worn = services.initial_worn(staged.decklist, staged.kept_choice, staged.kept_zones)
    answer = services.loadout_answer(staged.decklist, worn, staged.kept_choice)
    flow.confirm(staged, answer.choice if answer.ready else None)


def _buttons(staged: StagedSync) -> None:
    error = state.text(state.REVIEW_ERROR)
    if error is not None:
        st.error(plain(error))
    go_col, cancel_col, hint_col = st.columns([1, 1, 3], vertical_alignment="center")
    if go_col.button("Confirm sync", type="primary"):
        _confirm_choice(staged)
        st.rerun()
    cancel_col.button("Cancel", on_click=flow.cancel)
    if staged.other_split is not None:
        hint_col.caption("Confirm saves your split choice. Cancel saves nothing.")
    else:
        hint_col.caption(
            "Confirm saves a new version of the deck and applies the name and link "
            "changes. Cancel saves nothing."
        )


def _stale(message: str) -> None:
    st.error(plain(message))
    st.write(
        "Nothing was saved. Stage again to rebuild the review from the same exports "
        "against the deck as it is now."
    )
    again_col, cancel_col, _ = st.columns([1, 1, 4])
    if again_col.button("Stage again", type="primary"):
        flow.stage_again()
        st.rerun()
    cancel_col.button("Cancel", on_click=flow.cancel)


def _stage_failed(message: str) -> None:
    new = state.chosen_target() == NEW_DECK
    st.title("Can't create the deck" if new else "Review the sync")
    st.error(plain(message))
    if st.button("Back to Import Deck"):
        state.go(Page.IMPORT)
        st.rerun()


def _title(staged: StagedSync) -> None:
    before = staged.before
    name = staged.name if before is None else before.name
    st.title(f"Review the sync into {label(name)}")
    st.caption(
        f"{_sources(staged)} · {label(str(staged.decklist.hero))} · "
        f"{services.format_name(staged.format)} · nothing is saved until you confirm"
    )


def _deck_changes(staged: StagedSync) -> None:
    changes = staged.deck_changes()
    if changes:
        st.markdown("\n".join(f"- {plain(line)}" for line in changes))
    if staged.fabrary_name_change is not None and staged.before is not None:
        st.caption(f'Your deck keeps its name "{label(staged.before.name)}".')
    if staged.link_warning is not None:
        st.warning(plain(staged.link_warning))


def _draw_no_changes(staged: StagedSync) -> None:
    st.success(
        "No changes. The exports match the deck's approved decklist, name, format "
        "and link. No new version will be added."
    )
    _notes(staged)
    _import_log(staged)
    error = state.text(state.REVIEW_ERROR)
    if error is not None:
        st.error(plain(error))
    done_col, _ = st.columns([1, 5])
    if done_col.button("Done", type="primary"):
        flow.confirm(staged, None)
        st.rerun()
    st.caption("Done records the card data version and returns to the deck.")


def _draw_sync(staged: StagedSync) -> None:
    _title(staged)
    stale = state.text(state.REVIEW_STALE)
    if stale is not None:
        _stale(stale)
        return
    if staged.is_empty and staged.other_split is None:
        _draw_no_changes(staged)
        return
    st.caption("If a matchup would change, you review it after confirming.")
    _deck_changes(staged)
    _split(staged)
    st.subheader("Decklist changes")
    _diff_lines(staged)
    if staged.export.split_notes or staged.export.warnings:
        st.subheader("Check these")
        _notes(staged)
    _import_log(staged)
    st.divider()
    _buttons(staged)


def draw() -> None:
    """Draw the review of the staged sync."""
    staged = state.staged()
    if staged is None:
        error = state.text(state.STAGE_ERROR)
        if error is None:
            flow.cancel()
            st.rerun()
        _stage_failed(error)
        return
    _draw_sync(staged)
