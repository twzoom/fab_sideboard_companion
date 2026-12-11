"""The change review page: breaks with fixes, causes with Apply/Ignore.

Drawing only: ``review_views.ReviewView`` (built by ``services.review_view``)
says what to show. Every click saves at once through an ``on_change`` or
``on_click`` callback (the choices live in the store, so the page survives a
reload). Each run rewrites the radios' state from the view, so "Apply all"
updates the per-matchup radios. Widget keys start with ``cr_``
(``state.CHANGE_REVIEW_PREFIX``); ``state.drop_change_review_page()`` pops them.
"""

from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion import services
from fab_sideboard_companion.changes.sync_stage import SyncError
from fab_sideboard_companion.domain.enums import Choice
from fab_sideboard_companion.services.views.review_views import CHOICE_TITLES
from fab_sideboard_companion.store.repo import DeckNotFoundError
from fab_sideboard_companion.ui import flow, markup, state
from fab_sideboard_companion.ui.screens.common import alert, label, plain

if TYPE_CHECKING:
    from collections.abc import Callable

    from fab_sideboard_companion.domain.matchup import PlanKey
    from fab_sideboard_companion.services.views.review_views import (
        BreakView,
        CauseView,
        FixOption,
        MatchupRow,
        ReviewView,
    )

_NO_FIX = "No fix (the rule stays broken)"


def _saved(action: Callable[..., object], *args: object) -> None:
    """Run a writer; a refusal shows once, a deck deleted elsewhere the next draw."""
    try:
        action(*args)
    except DeckNotFoundError:
        return
    except (SyncError, ValueError) as error:
        state.put(state.CHANGE_REVIEW_ERROR, str(error))


def _choose_row(deck_id: int, ref: str, plan: PlanKey, key: str) -> None:
    chosen = Choice(st.session_state[key])
    _saved(services.choose_matchup, deck_id, ref, plan, chosen)


def _choose_all(deck_id: int, ref: str, choice: Choice) -> None:
    _saved(services.choose_all, deck_id, ref, choice)


def _choose_fix(deck_id: int, found: BreakView, key: str) -> None:
    picked = st.session_state[key]
    option = next((o for o in found.fixes if o.text == picked), None)
    if option is None:
        _saved(services.choose_fix, deck_id, found.rule_id, found.card, None)
    else:
        _saved(
            services.choose_fix,
            deck_id,
            found.rule_id,
            found.card,
            option.kind,
            option.card,
        )


def _fix_key(found: BreakView) -> str:
    return f"cr_fix_{found.rule_id}_{found.card}"


def _row_key(ref: str, row: MatchupRow) -> str:
    return f"cr_m_{ref}_{row.plan}"


def _draw_break(deck_id: int, found: BreakView) -> None:
    st.markdown(f"**{markup.label(found.text)}**")
    if found.heroes:
        st.caption(f"Used in: {label(', '.join(found.heroes))}")
    options: list[FixOption | None] = [*found.fixes, None]
    texts = [_NO_FIX if o is None else o.text for o in options]
    key = _fix_key(found)
    chosen = found.chosen
    st.session_state[key] = _NO_FIX if chosen is None else chosen.text
    st.radio(
        "Fix",
        texts,
        key=key,
        label_visibility="collapsed",
        format_func=label,
        on_change=_choose_fix,
        args=(deck_id, found, key),
    )


def _draw_row(deck_id: int, cause: CauseView, row: MatchupRow) -> None:
    key = _row_key(cause.ref, row)
    name_col, radio_col = st.columns([3, 2], vertical_alignment="center")
    with name_col:
        st.markdown(f"**{label(row.label)}**")
        text = markup.pitch_md(markup.plain(row.change), dots=state.dots_on())
        st.caption(f"Apply: {text}", unsafe_allow_html=True)
    with radio_col:
        st.session_state[key] = row.chosen.value
        st.radio(
            "Choice",
            [choice.value for choice in row.offered],
            key=key,
            horizontal=True,
            label_visibility="collapsed",
            format_func=lambda value: CHOICE_TITLES[Choice(value)],
            on_change=_choose_row,
            args=(deck_id, cause.ref, row.plan, key),
        )
        if row.follow_only:
            st.caption(
                "Ignore is not offered: the old result needs a card the deck can't give."
            )
    if row.error is not None:
        alert(
            "error",
            plain(
                f"Ignore can't keep this matchup's old deck ({row.error}). "
                "Switch it to Apply to finish the review."
            ),
        )


def _draw_cause(deck_id: int, cause: CauseView) -> None:
    default = CHOICE_TITLES[cause.default].lower()
    with st.expander(f"{label(cause.title)} · default {default}", expanded=True):
        follow_col, preserve_col, _ = st.columns([1, 1, 4])
        follow_col.button(
            "Apply all",
            key=f"cr_all_follow_{cause.ref}",
            on_click=_choose_all,
            args=(deck_id, cause.ref, Choice.FOLLOW),
        )
        preserve_col.button(
            "Ignore all",
            key=f"cr_all_preserve_{cause.ref}",
            disabled=not cause.can_preserve_all,
            on_click=_choose_all,
            args=(deck_id, cause.ref, Choice.PRESERVE),
        )
        for row in cause.rows:
            _draw_row(deck_id, cause, row)


def _footer(view: ReviewView) -> None:
    st.caption(
        f"{view.matchups} matchups change when you finish: {view.preserving} keep "
        f"their old deck (at least one cause ignored), the rest apply the changes"
    )
    apply_col, discard_col, _ = st.columns([1, 1, 4])
    if apply_col.button(
        "Finish review",
        key="cr_apply",
        type="primary",
        disabled=not view.can_apply,
        help=None if view.can_apply else "Switch the matchups with an error to Apply.",
    ):
        flow.apply_change_review(view.deck_id)
        st.rerun()
    if discard_col.button("Discard review", key="cr_discard"):
        state.put(state.CHANGE_REVIEW_DISCARD, "yes")
        st.rerun()


def draw_discard(deck_id: int) -> None:
    """Ask before the pending change of ``deck_id`` is dropped."""
    st.warning(
        "Discard this review? The pending change is dropped: the deck, matchups and "
        "rules stay as they are. Import or edit again to redo it."
    )
    yes_col, keep_col, _ = st.columns([1, 1, 4])
    if yes_col.button("Yes, discard", key="cr_discard_yes"):
        flow.discard_change_review(deck_id)
        st.rerun()
    if keep_col.button("Keep reviewing", key="cr_discard_keep"):
        st.session_state.pop(state.CHANGE_REVIEW_DISCARD, None)
        st.rerun()


def _back() -> None:
    state.drop_change_review_page()
    state.go(state.Page.HOME)


def draw(deck_id: int) -> None:
    """Draw the pending review of ``deck_id``; without one show the deck page."""
    try:
        view = services.review_view(deck_id)
    except DeckNotFoundError:
        _back()
        st.rerun()
    if view is None:
        _back()
        st.rerun()
    st.button("Back to deck", key="cr_back", on_click=_back)
    st.title(f"Review: {label(view.name)}")
    error = st.session_state.pop(state.CHANGE_REVIEW_ERROR, None)
    if isinstance(error, str):
        alert("error", plain(error))
    if view.problem is not None:
        alert("error", plain(view.problem))
        draw_discard(deck_id)
        return
    st.caption(
        "Nothing is saved to the deck until you finish the review. Matchups and the PDF keep the last approved state."
    )
    if view.changes:
        st.markdown(markup.bullets(view.changes))
    if view.breaks:
        st.subheader(f"Rules this sync breaks ({len(view.breaks)})")
        for found in view.breaks:
            _draw_break(deck_id, found)
    st.subheader(f"Causes ({len(view.causes)})")
    st.caption(
        "**Apply** lets the deck change flow through your rules. "
        "**Ignore** keeps the matchup as it was."
    )
    for cause in view.causes:
        _draw_cause(deck_id, cause)
    if state.text(state.CHANGE_REVIEW_DISCARD) is not None:
        draw_discard(deck_id)
    else:
        _footer(view)
