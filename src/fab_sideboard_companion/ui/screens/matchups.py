"""The deck page's Matchups tab: the matchup list and the heroes without one.

Those are in the "Not started" list (released heroes) and the "Unreleased" list
(drawn only when the view has unreleased heroes).

Keys: ``mlist_export``, ``mlist_open_<plan>``, ``mlist_create_<hero>``,
``mlist_variant_<hero>``, ``mlist_filter``, ``mlist_target`` (the "new class/tag
matchup" dialog, ``screens/targets.py``); ``<plan>`` is ``str(PlanKey)``, the
hero name for a plain matchup. The new sideboard card box is
``screens/new_cards.py``, the "Variant…" dialog ``screens/variants.py``.
Rows show a hero's ``label``; keys, state and services take its full name.
"""

from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion import services
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import MatchupStatus
from fab_sideboard_companion.domain.matchup import PlanKey
from fab_sideboard_companion.services.views import matchup_views
from fab_sideboard_companion.ui import state
from fab_sideboard_companion.ui.markup import line_label
from fab_sideboard_companion.ui.screens import (
    new_cards,
    targets,
    variants,
)
from fab_sideboard_companion.ui.screens.common import label, plain, status_badge

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator

FILTER_KEY = state.MATCHUP_FILTER


def _create(deck_id: int, hero: str) -> None:
    try:
        services.create_matchup(deck_id, hero)
    except ValueError as error:
        st.error(plain(str(error)))
        return
    state.open_matchup(PlanKey(CardKey(hero)))
    st.rerun()


def _suggestion(deck_id: int, heroes: tuple[matchup_views.HeroEntry, ...]) -> None:
    with st.container(border=True):
        st.markdown("**New heroes**")
        st.caption("The last card data update added heroes. Create their matchups?")
        picked = [
            entry.hero
            for entry in heroes
            if st.checkbox(
                label(entry.label), value=True, key=f"mlist_suggest_{entry.hero}"
            )
        ]
        create_col, skip_col, _ = st.columns([2, 1, 5])
        if create_col.button(
            f"Create selected ({len(picked)})",
            key="mlist_suggest_create",
            type="primary",
            disabled=not picked,
        ):
            try:
                services.create_selected(deck_id, picked)
            except ValueError as error:
                st.error(plain(str(error)))
                return
            st.rerun()
        if skip_col.button("Skip", key="mlist_suggest_skip"):
            services.skip_suggestion(deck_id)
            st.rerun()


def _bullets(lines: tuple[str, ...]) -> str:
    return "\n".join(f"- {line_label(line)}" for line in lines)


def _notices(deck_id: int, view: matchup_views.MatchupsTabView) -> None:
    if not (view.archive_notices or view.restore_notices):
        return
    with st.container(border=True):
        if view.archive_notices:
            st.markdown("**Archived by the card data update**")
            st.markdown(_bullets(view.archive_notices))
        if view.restore_notices:
            st.markdown("**Restored**")
            st.markdown(_bullets(view.restore_notices))
        if st.button("Dismiss", key="mlist_notice_dismiss"):
            services.dismiss_matchup_notices(deck_id)
            st.rerun()


def _delete_archived(plan: PlanKey) -> None:
    """Open the matchup page with its delete dialog (the confirmation) showing."""
    state.open_matchup(plan)
    st.session_state[state.MATCHUP_DELETE] = True
    st.rerun()


def _archived(rows: tuple[matchup_views.ArchivedRow, ...]) -> None:
    with st.expander(f"Archived ({len(rows)})", expanded=False):
        if not rows:
            st.caption("No matchup is archived.")
        for row in rows:
            name_col, open_col, delete_col = st.columns(
                [6, 1, 1], vertical_alignment="center"
            )
            name_col.markdown(f"**{label(row.label)}** {label(row.reason)}")
            if open_col.button("Open", key=f"mlist_archived_open_{row.plan}"):
                state.open_matchup(row.plan)
                st.rerun()
            if delete_col.button("Delete", key=f"mlist_archived_delete_{row.plan}"):
                _delete_archived(row.plan)


def _row(row: matchup_views.MatchupRowView) -> None:
    with st.container(border=True):
        hero_col, turn_col, size_col, changes_col, note_col, open_col = st.columns(
            [3, 2, 1.2, 2, 3, 1.5], vertical_alignment="center"
        )
        marker = f" :gray-badge[{row.marker}]" if row.marker else ""
        hero_col.markdown(f"**{label(row.label)}**{marker} {status_badge(row.status)}")
        found = (*row.reasons, row.covers) if row.covers else row.reasons
        if found:
            hero_col.caption(label(", ".join(found)))
        turn_col.caption("Turn order")
        turn_col.write(label(row.turn_order))
        if row.preferred:
            turn_col.caption(label(row.preferred))
        size_col.caption("Deck size")
        size_col.write(str(row.deck_size))
        changes_col.caption("Changes")
        changes_col.write(line_label(row.changes))
        note_col.caption("Notes")
        note_col.write(line_label(row.note))
        if open_col.button("Open", key=f"mlist_open_{row.plan}"):
            state.open_matchup(row.plan)
            st.rerun()


def _variant_button(column: DeltaGenerator, hero: str) -> None:
    column.button(
        "Variant…",
        key=f"mlist_variant_{hero}",
        on_click=state.open_variant,
        args=(hero,),
    )


def _not_started(deck_id: int, view: matchup_views.MatchupsTabView) -> None:
    heroes = view.not_started
    with st.expander(f"Not started ({len(heroes)})", expanded=False):
        if not heroes:
            st.caption(view.all_started_text)
            return
        text = st.text_input("Filter heroes", key=FILTER_KEY)
        shown = matchup_views.filter_heroes(heroes, text)
        if not shown:
            st.caption("No hero matches the filter.")
        for entry in shown:
            name_col, button_col, more_col = st.columns(
                [5, 1, 1], vertical_alignment="center"
            )
            name_col.write(line_label(entry.label))
            if button_col.button("Create", key=f"mlist_create_{entry.hero}"):
                _create(deck_id, entry.hero)
            _variant_button(more_col, entry.hero)


def _covered(deck_id: int, heroes: tuple[matchup_views.CoveredHero, ...]) -> None:
    with st.expander(f"Covered ({len(heroes)})", expanded=False):
        st.caption(
            "Heroes without a matchup of their own that a class or tag matchup covers."
        )
        for row in heroes:
            name_col, by_col, button_col, more_col = st.columns(
                [3, 2, 1, 1], vertical_alignment="center"
            )
            name_col.write(line_label(row.label))
            by_col.caption(label(f"covered by {row.by}"))
            if button_col.button("Create", key=f"mlist_create_{row.hero}"):
                _create(deck_id, row.hero)
            _variant_button(more_col, row.hero)


def _unreleased(deck_id: int, heroes: tuple[matchup_views.UnreleasedHero, ...]) -> None:
    with st.expander(f"Unreleased ({len(heroes)})", expanded=False):
        for row in heroes:
            name_col, date_col, button_col, more_col = st.columns(
                [3, 2, 1, 1], vertical_alignment="center"
            )
            name_col.write(line_label(row.label))
            date_col.caption(row.date_text)
            if button_col.button("Create", key=f"mlist_create_{row.hero}"):
                _create(deck_id, row.hero)
            _variant_button(more_col, row.hero)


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
    title_col, target_col, export_col = st.columns(
        [4, 2, 1], vertical_alignment="center"
    )
    title_col.subheader(f"Matchups ({len(view.rows)})")
    target_col.button(
        "New class/tag matchup…", key="mlist_target", on_click=state.open_target
    )
    export_col.button(
        "Export PDF",
        key="mlist_export",
        disabled=not view.rows,
        help=None if view.rows else "Create a matchup first.",
        on_click=state.open_export,
    )
    st.caption(f"{ready} ready · {attention} need attention")
    _notices(deck_id, view)
    new_cards.draw_box(deck_id)
    if not view.rows:
        st.caption("No matchups yet. Create one below.")
    for row in view.rows:
        _row(row)
    if view.suggested:
        _suggestion(deck_id, view.suggested)
    _not_started(deck_id, view)
    if view.covered:
        _covered(deck_id, view.covered)
    if view.unreleased:
        _unreleased(deck_id, view.unreleased)
    _archived(view.archived)
    variants.draw_dialog(deck_id)
    targets.draw_dialog(deck_id)
