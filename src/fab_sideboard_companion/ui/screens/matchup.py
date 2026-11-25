"""The page of one matchup (#20). Plan 4: the shell (title, badge, Back to deck).

Widget keys of this page start with ``mu_`` (``state.MATCHUP_PAGE_PREFIX``).
"""

import streamlit as st

from fab_sideboard_companion.store.plans import MatchupNotFoundError
from fab_sideboard_companion.store.repo import DeckNotFoundError
from fab_sideboard_companion.ui import services, state
from fab_sideboard_companion.ui.screens.common import label, plain, status_badge


def _back() -> None:
    state.drop_matchup_page()
    state.go(state.Page.HOME)


def draw(deck_id: int, hero: str) -> None:
    """Draw the matchup page; a matchup or deck that is gone goes back to the deck."""
    try:
        view = services.matchup_page(deck_id, hero)
    except DeckNotFoundError, MatchupNotFoundError:
        _back()
        st.rerun()
    st.button("Back to deck", key="mu_back", on_click=_back)
    if view is None:
        st.error("This matchup can't be shown: the decklist can't be read.")
        return
    st.title(label(view.title))
    if view.status is not None:
        st.markdown(status_badge(view.status))
    if view.message is not None:
        st.info(plain(view.message))
