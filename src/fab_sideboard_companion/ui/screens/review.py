"""The review (boards 5 and 6): the staged sync or new deck, then Confirm."""

from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion.changes.sync_stage import SPLIT_MODE_TITLES
from fab_sideboard_companion.domain.enums import PdfSplitMode
from fab_sideboard_companion.ui import flow, services, state
from fab_sideboard_companion.ui.matchup_views import order_words
from fab_sideboard_companion.ui.screens import loadout, split_editor
from fab_sideboard_companion.ui.screens.common import (
    alert,
    deck_url,
    label,
    message_md,
    pitch_md,
    plain,
)
from fab_sideboard_companion.ui.state import Page

if TYPE_CHECKING:
    from fab_sideboard_companion.changes.diff import DecklistDiff
    from fab_sideboard_companion.changes.sync_stage import StagedSync
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.ui.models import LoadoutAnswer, WornState

_INTERIM = (
    "Check every change below before you confirm. Once confirmed, this decklist "
    "becomes the deck's approved version and every plan follows it. A "
    "matchup-by-matchup review of syncs comes in a later version."
)
_EDIT_TAG = " :orange-badge[your edit]"
_TURN_ORDER = "**Turn order default:** Second :gray[each matchup can set its own later]"
_SPLIT_CAPTIONS = {
    PdfSplitMode.INFER: (
        "Main and sideboard come from the PDF's matchups. To set the split by hand, "
        'choose "Keep my saved split".'
    ),
    PdfSplitMode.KEEP: (
        "You set main and sideboard yourself, starting from the PDF's split. Later "
        "syncs keep it: added copies go to main, removed copies come out of the "
        "sideboard first."
    ),
}
_NO_PDF_MODE = "Only decklist registration pdf imports use this."
_SPLIT_KEY = "review_split_mode"


def _inferred(staged: StagedSync) -> bool:
    """Return whether the split comes from the PDF's matchups (no split pane)."""
    return staged.split_mode is PdfSplitMode.INFER


def _chose_split_mode() -> None:
    mode = st.session_state.get(_SPLIT_KEY)
    if isinstance(mode, PdfSplitMode):
        flow.choose_split_mode(mode)


def _deck_settings(staged: StagedSync) -> None:
    """Draw the Deck settings expander: the PDF split mode, applied in this review only."""
    stored = (
        PdfSplitMode.INFER if staged.before is None else staged.before.pdf_split_mode
    )
    shown = staged.split_mode or stored
    modes = list(SPLIT_MODE_TITLES)
    with st.expander("Deck settings", expanded=True):
        st.radio(
            "PDF split mode",
            modes,
            index=modes.index(shown),
            format_func=lambda mode: SPLIT_MODE_TITLES[mode],
            captions=[_SPLIT_CAPTIONS[mode] for mode in modes],
            key=_SPLIT_KEY,
            disabled=staged.split_mode is None,
            on_change=_chose_split_mode,
        )
        if staged.split_mode is None:
            st.caption(_NO_PDF_MODE)


def _import_log(staged: StagedSync, decklist: DeckList) -> None:
    staged_lines = set(services.export_diff(staged.decklist).human_summary())
    summary = services.export_diff(decklist).human_summary()
    with st.expander(f"Import log · {len(summary)} lines: every card of the export"):
        st.markdown(
            "\n".join(_line(text, staged_lines) for text in summary),
            unsafe_allow_html=True,
        )


def _groups(diff: DecklistDiff) -> list[tuple[str, list[str]]]:
    """Slice ``human_summary()`` into its groups (empty groups dropped)."""
    summary = list(diff.human_summary())
    sizes = (
        ("Hero", 1 if diff.hero_changed is not None else 0),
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


def _line(text: str, staged_lines: set[str]) -> str:
    return f"- {pitch_md(plain(text))}" + ("" if text in staged_lines else _EDIT_TAG)


def _diff_lines(staged: StagedSync, decklist: DeckList) -> None:
    diff = services.review_diff(staged, decklist)
    staged_lines = set(services.review_diff(staged, staged.decklist).human_summary())
    for title, group in _groups(diff):
        st.markdown(f"**{title} · {len(group)}**")
        st.markdown(
            "\n".join(_line(text, staged_lines) for text in group),
            unsafe_allow_html=True,
        )


def _has_text() -> bool:
    parsed = state.parsed()
    return parsed is not None and parsed.text is not None


def _has_pdf(staged: StagedSync) -> bool:
    return staged.split_mode is not None


def _sources(staged: StagedSync) -> str:
    if _has_text() and _has_pdf(staged):
        return "Card list txt and decklist registration pdf"
    return "Card list txt only" if _has_text() else "Decklist registration pdf only"


def _name_source() -> str:
    return "from the card list txt" if _has_text() else "from the hero"


def _notes(staged: StagedSync) -> None:
    for note in staged.split_notes:
        alert("warning", f"Split: {message_md(note.message)}")
    for warning in staged.warnings:
        alert("warning", f"Import: {message_md(warning)}")


def _review_answer(staged: StagedSync) -> tuple[WornState, LoadoutAnswer]:
    """Return the worn state and the loadout answer of the review.

    ``answer.decklist`` is the review's one decklist: the split editor's
    corrected decklist plus the worn items moved to main. The diff, the
    counts, the split editor, the decklist and Confirm all use it.
    """
    base = split_editor.corrected(staged)
    worn = loadout.current_worn(base, staged.kept_choice)
    return worn, services.loadout_answer(base, worn, staged.kept_choice)


def _buttons(staged: StagedSync, answer: LoadoutAnswer, button: str) -> None:
    error = state.text(state.REVIEW_ERROR)
    if error is not None:
        st.error(plain(error))
    decklist = answer.decklist
    edited = decklist != staged.decklist
    go_col, cancel_col, hint_col = st.columns([1, 1, 3], vertical_alignment="center")
    if go_col.button(button, type="primary", disabled=not answer.ready):
        flow.confirm(staged, decklist if edited else None, answer.choice)
        st.rerun()
    cancel_col.button("Cancel", on_click=flow.cancel)
    if answer.missing:
        hint_col.caption(
            f"Pick {', '.join(s.lower() for s in answer.missing)} to continue."
        )
    elif answer.problems:
        hint_col.caption("See the Default loadout section above.")
    elif staged.is_new:
        hint_col.caption("Nothing is saved until you create the deck.")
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
    st.title("Review the sync")
    st.error(plain(message))
    if st.button("Back to Import Deck"):
        state.go(Page.IMPORT)
        st.rerun()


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
    if staged.is_new:
        _draw_new(staged)
    else:
        _draw_sync(staged)


def _draw_sync(staged: StagedSync) -> None:
    before = staged.before
    name = staged.name if before is None else before.name
    st.title(f"Review the sync into {label(name)}")
    st.caption(
        f"{_sources(staged)} · {label(str(staged.decklist.hero))} · "
        f"{services.format_name(staged.format)} · nothing is saved until you confirm"
    )
    stale = state.text(state.REVIEW_STALE)
    if stale is not None:
        _stale(stale)
        return
    worn, answer = _review_answer(staged)
    decklist = answer.decklist
    if services.is_unchanged(staged, decklist):
        _draw_no_changes(staged, decklist, worn)
        return
    st.warning(_INTERIM)
    _deck_section(staged, decklist)
    loadout.draw_review(decklist, worn, answer)
    st.subheader("Decklist changes")
    if _has_pdf(staged):
        st.markdown(f"**{plain(staged.split_label)}**")
        if _inferred(staged):
            if staged.pdf_has_matchups:
                st.caption(
                    "Moves come from the PDF's matchups. To set them by hand, choose "
                    "Keep my saved split in Deck settings above."
                )
            else:
                st.caption(
                    "The PDF has no matchups, so your saved split is kept. To set it "
                    "by hand, choose Keep my saved split in Deck settings above."
                )
        else:
            st.caption(
                "This deck's PDF split mode, set in Deck settings. Moves are "
                'proposals: change them in "Main and sideboard" below.'
            )
    _diff_lines(staged, decklist)
    if staged.split_notes or staged.warnings:
        st.subheader("Check these")
        _notes(staged)
    if not _inferred(staged):
        st.subheader("Main and sideboard")
        st.caption(
            "Move copies one at a time. The cards and their totals come from the "
            "export and can't change here."
        )
        split_editor.draw(staged, decklist)
    st.divider()
    _buttons(staged, answer, "Confirm sync")


def _deck_section(staged: StagedSync, decklist: DeckList) -> None:
    changes = staged.deck_changes()
    st.subheader("Deck")
    _deck_settings(staged)
    if changes:
        st.markdown("\n".join(f"- {plain(line)}" for line in changes))
    if staged.fabrary_name_change is not None and staged.before is not None:
        st.caption(f'Your deck keeps its name "{label(staged.before.name)}".')
    if staged.link_warning is not None:
        st.warning(plain(staged.link_warning))
    _import_log(staged, decklist)


def _draw_no_changes(staged: StagedSync, decklist: DeckList, worn: WornState) -> None:
    st.success(
        "No changes. The exports match the deck's approved decklist, name, format "
        "and link. No new version will be added."
    )
    _notes(staged)
    st.subheader("Deck")
    _deck_settings(staged)
    _import_log(staged, decklist)
    loadout.draw_read_only(decklist, worn)
    if not _inferred(staged):
        with st.expander("Main and sideboard"):
            split_editor.draw(staged, decklist)
    error = state.text(state.REVIEW_ERROR)
    if error is not None:
        st.error(plain(error))
    done_col, _ = st.columns([1, 5])
    if done_col.button("Done", type="primary"):
        flow.confirm(staged, None, None)
        st.rerun()
    st.caption("Done records the card data version and returns to the deck.")


def _turn_order(staged: StagedSync) -> str:
    counts = staged.copy_counts
    if counts is None:
        return _TURN_ORDER
    return (
        f"**Turn order default:** {order_words(counts.turn_order).capitalize()} "
        ":gray[copied; each matchup can set its own later]"
    )


def _copied(staged: StagedSync) -> None:
    """Say which deck's plan the new deck copies (nothing is saved yet)."""
    counts = staged.copy_counts
    if counts is None:
        return
    st.info(
        f"Plan copied from {plain(staged.copy_source_name or '')} when you create the "
        f"deck. Role tags: {counts.role_tags}, rules: {counts.rules}, "
        f"matchups: {counts.matchups}, opponent tags: {counts.opponent_tags}. Matchups "
        "from the PDF fill only the heroes the copy lacks. Some warnings about rules "
        "must be acknowledged again."
    )


def _draw_new(staged: StagedSync) -> None:
    st.title("Review the new deck")
    st.caption(f"{_sources(staged)} · nothing is saved until you create the deck")
    stale = state.text(state.REVIEW_STALE)
    if stale is not None:
        _stale(stale)
        return
    worn, answer = _review_answer(staged)
    decklist = answer.decklist
    st.subheader("Deck")
    _deck_settings(staged)
    if _inferred(staged):
        st.markdown(f"**{plain(staged.split_label)}**")
        _notes(staged)
    link = staged.deck_link
    shown_link = "none" if link is None else f"[{link}]({deck_url(link)})"
    chosen = " (you chose it)" if staged.format_options else ""
    st.markdown(
        "  \n".join(
            (
                f"**Name:** {plain(staged.name)} :gray[{_name_source()}]",
                f"**Hero:** {plain(str(staged.decklist.hero))}",
                f"**Format:** {services.format_name(staged.format)}{chosen}",
                _turn_order(staged),
                f"**Fabrary link:** {shown_link}",
            )
        )
    )
    _copied(staged)
    _import_log(staged, decklist)
    loadout.draw_review(decklist, worn, answer)
    if not _inferred(staged):
        st.subheader("Main and sideboard")
        if _has_pdf(staged):
            st.markdown(f"**{plain(staged.split_label)}**")
        else:
            st.info(
                "No decklist registration pdf, so every card starts in main. Mark the sideboard cards "
                "here, or cancel and read the decklist registration pdf too: its matchups give the split."
            )
        _notes(staged)
        split_editor.draw(staged, decklist)
    st.divider()
    _buttons(staged, answer, "Create deck")
