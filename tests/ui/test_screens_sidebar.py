"""Tests of the sidebar's texts."""

from fab_sideboard_companion.domain.enums import Format
from fab_sideboard_companion.services.views.models import DeckSummary
from fab_sideboard_companion.ui.screens.common import label
from fab_sideboard_companion.ui.screens.sidebar import deck_caption


def test_deck_caption_has_modified_at() -> None:
    summary = DeckSummary(1, "Kano Aggro", "Kano", Format.CC, "today, 14:05")
    assert (
        deck_caption(summary) == "Kano · Classic Constructed  \nmodified today, 14:05"
    )


def test_deck_caption_is_escaped_whole() -> None:
    # The badge code is escaped too and shows as text (owner decision: kept as is).
    summary = DeckSummary(1, "D", "K_1", Format.CC, "today, 14:05", review_pending=True)
    assert label(deck_caption(summary)) == (
        "K\\_1 · Classic Constructed  \nmodified today, 14:05  \n"
        ":\u2060orange-badge\\[review pending\\]"
    )
