"""The startup errors: the app is blocked, with no sidebar."""

from typing import TYPE_CHECKING, NoReturn

import streamlit as st

from fab_sideboard_companion.cards.legality import OverrideError
from fab_sideboard_companion.ui.screens.common import plain

if TYPE_CHECKING:
    from pathlib import Path

_TITLE = "FaB Sideboard Companion"

TEST_DB_BANNER = "Test database: emptied every time the app starts."


COPY_DB_BANNER = "Copy of your database: changes are thrown away when the app stops."
"""Not ``TEST_DB_BANNER``: the screenshot script refuses an app that shows this."""


def draw_test_db_banner(path: Path | None, note: str | None = None) -> None:
    """Show, on every page, that the app runs on a throwaway test database.

    ``path`` is ``None`` when the test database couldn't be made; ``note`` says
    why a review app has an empty database instead of a copy.
    """
    where = "" if path is None else f" File: {plain(str(path))}"
    why = "" if note is None else f" {plain(note)}"
    st.warning(
        f"**{TEST_DB_BANNER}** Nothing here touches your deck library.{why}{where}",
        icon=":material/science:",
    )


def draw_copy_db_banner(path: Path) -> None:
    """Show, on every page, that the review app runs on a copy of the owner's data."""
    st.warning(
        f"**{COPY_DB_BANNER}** Your own database is not changed. "
        f"File: {plain(str(path))}",
        icon=":material/content_copy:",
    )


def draw_test_db_error(error: OSError) -> NoReturn:
    """Show why the test database couldn't be made (temp folder), then stop."""
    st.title(_TITLE)
    st.error(
        "**The test database can't be created.**\n\n"
        f"{plain(str(error))}\n\nCheck that the temp folder exists and can be "
        "written (the TEMP or TMPDIR environment variable), then start the app "
        "again."
    )
    st.stop()


def draw_usage_error(error: Exception) -> NoReturn:
    """Show an unknown command-line argument, then stop the app."""
    st.title(_TITLE)
    st.error(f"**The app can't start.**\n\n{plain(str(error))}")
    st.stop()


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


def _backup_info(backup: Path) -> None:
    st.info(
        "The deck library was upgraded. A backup of the old file was kept: "
        f"{plain(str(backup))}"
    )


def draw_card_data_error(error: Exception, backup: Path | None = None) -> NoReturn:
    """Show why the card data can't be loaded, then stop the app.

    ``backup`` is the file this start's database upgrade kept, if any: the
    usual one-time toast never comes on a blocked start, so it is named here.
    """
    st.title(_TITLE)
    st.error(f"**The card data can't be loaded.**\n\n{plain(str(error))}")
    fix = (
        "Fix or remove the override file named above"
        if isinstance(error, OverrideError)
        else "Run the command named above"
    )
    st.write(
        f"Decks can't be read or imported without it. {fix}, then start the app again."
    )
    if backup is not None:
        _backup_info(backup)
    st.stop()


def draw_card_update_error(error: Exception, backup: Path | None = None) -> NoReturn:
    """Show why the decks can't be moved to the new card data, then stop the app.

    ``backup`` as in ``draw_card_data_error``.
    """
    st.title(_TITLE)
    st.error(
        f"**Your decks can't be updated to the new card data.**\n\n{plain(str(error))}"
    )
    st.write(
        "The app stops here. Your decks keep their last card data. Close this tab, "
        "then start the app again after the problem is fixed."
    )
    if backup is not None:
        _backup_info(backup)
    st.stop()
