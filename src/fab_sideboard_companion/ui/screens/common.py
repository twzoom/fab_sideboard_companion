"""Small helpers the screens share: escaping with the run's pitch setting, alerts.

Everything that reaches Markdown rendered with ``unsafe_allow_html=True``
goes through ``ui/markup.py`` first (``plain`` escapes HTML and Markdown), so
card names, deck names and export text can't inject markup.
"""

from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion.ui import markup, state

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fab_sideboard_companion.domain.cards import CardKey

FABRARY_DECK_URL = "https://fabrary.net/decks/"

plain = markup.plain
cap = markup.cap
label = markup.label

_ALERT_BACKGROUNDS = {
    "error": "rgba(255, 43, 43, 0.09)",
    "warning": "rgba(255, 227, 18, 0.1)",
    "info": "rgba(28, 131, 225, 0.1)",
    "success": "rgba(33, 195, 84, 0.1)",
}
"""Translucent like Streamlit's alerts, so they suit light and dark themes."""


def deck_url(link: str) -> str:
    """Return the Fabrary page of a deck id (ids are checked Crockford base32)."""
    return FABRARY_DECK_URL + link


def pitch_md(escaped: str) -> str:
    """Return escaped text with pitch words as dots when that setting is on."""
    return markup.pitch_md(escaped, dots=state.dots_on())


def card_md(key: CardKey) -> str:
    """Return a card key as escaped Markdown, honouring the pitch setting."""
    return markup.card_md(key, dots=state.dots_on())


def card_label(key: CardKey) -> str:
    """Return a card key where no HTML renders (radio options): pitch as text."""
    return markup.label(str(key))


def message_md(message: str) -> str:
    """Return a library message escaped and capitalised, pitch as the setting."""
    return markup.message_md(message, dots=state.dots_on())


def lines(items: Iterable[str]) -> str:
    """Return messages as an escaped Markdown bullet list (pitch setting)."""
    return markup.bullets(items, dots=state.dots_on())


def names(keys: Iterable[CardKey]) -> str:
    """Return card keys as a comma-separated, escaped list (pitch setting)."""
    return ", ".join(card_md(key) for key in keys)


def alert(kind: str, body: str) -> None:
    """Show escaped Markdown ``body`` like ``st.error``/``warning``/``info``.

    A body with HTML (pitch dots) can't go in Streamlit's alerts, so it gets
    a look-alike box drawn with HTML; any other body uses the real alert.
    """
    if "<span" not in body:
        getattr(st, kind)(body)
        return
    style = (
        f"background:{_ALERT_BACKGROUNDS[kind]};border-radius:0.5rem;"
        "padding:16px;margin-bottom:1rem"
    )
    st.markdown(f'<div style="{style}">\n\n{body}\n\n</div>', unsafe_allow_html=True)
