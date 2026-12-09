"""Tests for the rule suggestion texts (``ui/suggestion_views.py``)."""

from fab_sideboard_companion.domain.rules import Condition
from fab_sideboard_companion.engine.suggestions import SharedCardTag
from fab_sideboard_companion.ui import suggestion_views
from tests.factories import tag_swap


def test_shared_card_tag_text_shows_tag_labels() -> None:
    swap = tag_swap("red", "kw-conditional:go-again", 2)
    suggestion = SharedCardTag(
        tag="aggro",
        cut_tag="pitch:1",
        add_tag="kw-conditional:go-again",
        heroes=(),
        condition=Condition(opponent_tags=frozenset({"aggro"})),
        lines=swap,
    )
    text = suggestion_views.suggestion_text(suggestion, {"red"})
    assert "cuts **red (pitch:1)** and adds **go again (conditional)**" in text
    assert "(-2 red (pitch:1), +2 go again (conditional))" in text
