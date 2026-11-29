"""The deck page's Matchups tab (#20): the matchup list and the heroes without one.

Those are in the "Not started" list (released heroes) and the "Unreleased" list
(drawn only when the view has unreleased heroes).

Keys: ``mlist_export``, ``mlist_open_<hero>``, ``mlist_create_<hero>``,
``mlist_filter``.
"""

import streamlit as st

from fab_sideboard_companion.domain.enums import MatchupStatus
from fab_sideboard_companion.ui import matchup_views, services, state
from fab_sideboard_companion.ui.markup import line_label
from fab_sideboard_companion.ui.screens.common import label, plain, status_badge

FILTER_KEY = state.MATCHUP_FILTER


def _create(deck_id: int, hero: str) -> None:
    try:
        services.create_matchup(deck_id, hero)
    except ValueError as error:
        st.error(plain(str(error)))
        return
    state.open_matchup(hero)
    st.rerun()


def _row(row: matchup_views.MatchupRowView) -> None:
    with st.container(border=True):
        hero_col, turn_col, changes_col, note_col, open_col = st.columns(
            [3, 2, 2, 3, 1.5], vertical_alignment="center"
        )
        hero_col.markdown(f"**{label(row.label)}** {status_badge(row.status)}")
        if row.reasons:
            hero_col.caption(label(", ".join(row.reasons)))
        turn_col.caption("Turn order")
        turn_col.write(label(row.turn_order))
        changes_col.caption("Changes")
        changes_col.write(line_label(row.changes))
        note_col.caption("Notes")
        note_col.write(line_label(row.note))
        if open_col.button("Open", key=f"mlist_open_{row.hero}"):
            state.open_matchup(row.hero)
            st.rerun()


def _not_started(deck_id: int, heroes: tuple[matchup_views.HeroEntry, ...]) -> None:
    with st.expander(f"Not started ({len(heroes)})", expanded=False):
        if not heroes:
            st.caption("Every released hero has a matchup.")
            return
        text = st.text_input("Filter heroes", key=FILTER_KEY)
        shown = matchup_views.filter_heroes(heroes, text)
        if not shown:
            st.caption("No hero matches the filter.")
        for entry in shown:
            name_col, button_col = st.columns([6, 1], vertical_alignment="center")
            name_col.write(line_label(entry.label))
            if button_col.button("Create", key=f"mlist_create_{entry.hero}"):
                _create(deck_id, entry.hero)


def _unreleased(deck_id: int, heroes: tuple[matchup_views.UnreleasedHero, ...]) -> None:
    with st.expander(f"Unreleased ({len(heroes)})", expanded=False):
        for row in heroes:
            name_col, date_col, button_col = st.columns(
                [4, 2, 1], vertical_alignment="center"
            )
            name_col.write(line_label(row.label))
            date_col.caption(row.date_text)
            if button_col.button("Create", key=f"mlist_create_{row.hero}"):
                _create(deck_id, row.hero)


def draw(deck_id: int) -> None:
    """Draw the Matchups tab of the open deck."""
    view = services.matchups_tab(deck_id)
    if view is None:
        st.info("The matchups can't be shown: the decklist can't be read.")
        return
    if view.message is not None:
        st.info(plain(view.message))
        return
    counts = view.counts
    ready = counts[MatchupStatus.READY]
    attention = counts[MatchupStatus.NEEDS_ATTENTION]
    title_col, export_col = st.columns([5, 1], vertical_alignment="center")
    title_col.subheader(f"Matchups ({len(view.rows)})")
    export_col.button(
        "Export PDF",
        key="mlist_export",
        disabled=not view.rows,
        help=None if view.rows else "Create a matchup first.",
        on_click=state.open_export,
    )
    st.caption(f"{ready} ready · {attention} need attention")
    if not view.rows:
        st.caption("No matchups yet. Create one below.")
    for row in view.rows:
        _row(row)
    _not_started(deck_id, view.not_started)
    if view.unreleased:
        _unreleased(deck_id, view.unreleased)
