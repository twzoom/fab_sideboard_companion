"""New sideboard card suggestions: Matchups tab box and matchup page flags.

Keys: ``nc_dismiss_<card>``, ``nc_add_<card>_<plan>``, on the matchup page
``mu_nc_add_<card>`` and ``mu_nc_dismiss_<card>``.
"""

from contextlib import suppress
from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion import services
from fab_sideboard_companion.services.views import new_card_views as nv
from fab_sideboard_companion.services.views import rule_views
from fab_sideboard_companion.store.repo import DeckNotFoundError
from fab_sideboard_companion.ui import state
from fab_sideboard_companion.ui.screens import rules
from fab_sideboard_companion.ui.screens.common import alert, card_md, label, plain

if TYPE_CHECKING:
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.matchup import PlanKey


def _add(deck_id: int, suggestion: nv.MatchupSuggestion) -> None:
    """Open the matchup with a new hero rule started from the suggestion."""
    # The page first: opening it drops a hero editor.
    state.open_matchup(suggestion.plan)
    start = rule_views.draft_from_lines(suggestion.lines)
    rules.open_editor(deck_id, None, suggestion.plan, start=start)


def _dismiss(deck_id: int, key: CardKey) -> None:
    with suppress(DeckNotFoundError):  # deleted elsewhere: the page leaves it
        services.dismiss_new_card(deck_id, key)


def _dismiss_here(deck_id: int, key: CardKey, plan: PlanKey) -> None:
    with suppress(DeckNotFoundError):
        services.dismiss_new_card_for_matchup(deck_id, key, plan)


def draw_box(deck_id: int) -> None:
    """Draw the Matchups tab's "New sideboard cards (n)" box; nothing without any."""
    found = services.new_card_suggestions(deck_id)
    if not found:
        return
    with st.container(border=True):
        st.markdown(f"**New sideboard cards ({len(found)})**")
        for card in found:
            with st.container(border=True):
                name, dismiss = st.columns([6, 1], vertical_alignment="center")
                name.markdown(f"**{card_md(card.key)}**", unsafe_allow_html=True)
                dismiss.button(
                    "Dismiss",
                    key=f"nc_dismiss_{card.key}",
                    on_click=_dismiss,
                    args=(deck_id, card.key),
                )
                for suggestion in card.matchups:
                    text, add = st.columns([6, 1], vertical_alignment="center")
                    text.write(label(suggestion.label))
                    for reason in suggestion.reasons:
                        text.caption(label(reason))
                    add.button(
                        "Add rule",
                        key=f"nc_add_{card.key}_{suggestion.plan}",
                        type="primary",
                        on_click=_add,
                        args=(deck_id, suggestion),
                    )


def matchup_cards(deck_id: int, plan: PlanKey) -> tuple[nv.NewCardView, ...]:
    """Return the new cards the matchup page of ``plan`` shows as info flags.

    None while a hero rule is edited there: "Add rule" would drop the draft.
    """
    editor = state.rule_editor()
    if editor is not None and editor.hero is not None:
        return ()
    return services.new_card_suggestions(deck_id, plan)


def draw_flags(deck_id: int, plan: PlanKey, found: tuple[nv.NewCardView, ...]) -> None:
    """Draw a matchup's new cards as info flags with "Add rule" and "Dismiss"."""
    for card in found:
        (suggestion,) = card.matchups
        text, add, dismiss = st.columns([6, 1, 1], vertical_alignment="center")
        with text:
            alert("info", plain(nv.flag_text(card.key, suggestion)))
        add.button(
            "Add rule",
            key=f"mu_nc_add_{card.key}",
            type="primary",
            on_click=_add,
            args=(deck_id, suggestion),
        )
        dismiss.button(
            "Dismiss",
            key=f"mu_nc_dismiss_{card.key}",
            on_click=_dismiss_here,
            args=(deck_id, card.key, plan),
        )
