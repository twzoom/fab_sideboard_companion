"""Small helpers the screens share: escaping with the run's pitch setting, alerts.

Everything that reaches Markdown rendered with ``unsafe_allow_html=True``
goes through ``ui/markup.py`` first (``plain`` escapes HTML and Markdown), so
card names, deck names and export text can't inject markup.
"""

from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion.domain.enums import MatchupStatus
from fab_sideboard_companion.ui import markup, state

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from streamlit.delta_generator import DeltaGenerator

    from fab_sideboard_companion.domain.cards import CardKey

FABRARY_DECK_URL = "https://fabrary.net/decks/"

plain = markup.plain
cap = markup.cap
label = markup.label


_STATUS_BADGES = {
    MatchupStatus.READY: ":green-badge[Ready]",
    MatchupStatus.NEEDS_ATTENTION: ":orange-badge[Needs attention]",
    MatchupStatus.ARCHIVED: ":gray-badge[Archived]",
}


def status_badge(status: MatchupStatus) -> str:
    """Return the Streamlit badge Markdown of a matchup status."""
    return _STATUS_BADGES[status]


def deck_url(link: str) -> str:
    """Return the Fabrary page of a deck id (ids are checked Crockford base32)."""
    return FABRARY_DECK_URL + link


def pitch_md(escaped: str) -> str:
    """Return escaped text with pitch words as dots when that setting is on."""
    return markup.pitch_md(escaped, dots=state.dots_on())


def card_md(key: CardKey) -> str:
    """Return a card key as escaped Markdown, honoring the pitch setting."""
    return markup.card_md(key, dots=state.dots_on())


def card_label(key: CardKey) -> str:
    """Return a card key where no HTML renders (radio options): pitch as text."""
    return markup.label(str(key))


def message_md(message: str) -> str:
    """Return a library message escaped and capitalized; pitch stays words."""
    return markup.message_md(message)


def lines(items: Iterable[str]) -> str:
    """Return messages as an escaped Markdown bullet list (pitch as words)."""
    return markup.bullets(items)


def names(keys: Iterable[CardKey]) -> str:
    """Return card keys as a comma-separated, escaped list (pitch setting)."""
    return ", ".join(card_md(key) for key in keys)


def names_text(keys: Iterable[CardKey]) -> str:
    """Return card keys as an escaped list with pitch words (for messages)."""
    return ", ".join(plain(str(key)) for key in keys)


def dialog_button(
    column: DeltaGenerator,
    label: str,
    action: Callable[[], object],
    *,
    key: str,
    primary: bool = False,
) -> None:
    """Draw a button that ends an ``st.dialog``: run ``action``, rerun the app.

    A click inside a dialog reruns only the dialog (it is a fragment), which
    would draw it again, so closing it takes an app-scoped rerun.
    """
    if column.button(label, key=key, type="primary" if primary else "secondary"):
        action()
        st.rerun()


def alert(kind: str, body: str) -> None:
    """Show escaped Markdown ``body`` with ``st.error``/``warning``/``info``.

    Alerts can't hold HTML, and messages keep their pitch words with the dots
    setting on too (owner decision 2026-11-14), so ``body`` never has dots.
    """
    getattr(st, kind)(body)
