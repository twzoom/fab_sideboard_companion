"""The startup errors (board 8): the app is blocked, with no sidebar."""

from typing import NoReturn

import streamlit as st

from fab_sideboard_companion.ui.screens.common import plain

_TITLE = "FaB Sideboard Companion"


def draw_db_error(error: Exception) -> NoReturn:
    """Show why the deck library can't be opened, then stop the app."""
    st.title(_TITLE)
    st.error(f"**The deck library can't be opened.**\n\n{plain(str(error))}")
    backup = getattr(error, "backup", None)
    if backup is not None:
        st.caption("Backup file")
        st.code(str(backup), language=None)
        st.write(
            "The app stops here so nothing can write to the library. Keep the "
            "backup file. Close this tab, then start the app again after the "
            "problem is fixed."
        )
    else:
        st.write(
            "The app stops here so nothing can write to the library. Close this "
            "tab, then start the app again after the problem is fixed."
        )
    st.stop()


def draw_card_data_error(error: Exception) -> NoReturn:
    """Show why the pinned card data can't be loaded, then stop the app."""
    st.title(_TITLE)
    st.error(f"**The card data can't be loaded.**\n\n{plain(str(error))}")
    st.write(
        "Decks can't be read or imported without it. Run the command named above, "
        "then start the app again."
    )
    st.stop()
