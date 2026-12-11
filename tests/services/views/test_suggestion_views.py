"""Tests for the rule suggestion texts (``services/views/suggestion_views.py``)."""

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.rules import Condition
from fab_sideboard_companion.engine.suggestions import SharedCardTag, SharedOpponentTag
from fab_sideboard_companion.services.views import suggestion_views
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
    spans = suggestion_views.suggestion_text(suggestion, {"red"})
    strong = [span.text for span in spans if span.strong]
    assert strong == ["aggro", "red (pitch:1)", "go again (conditional)"]
    text = "".join(span.text for span in spans)
    assert "(-2 red (pitch:1), +2 go again (conditional))" in text


def test_suggestion_text_is_plain() -> None:
    suggestion = SharedOpponentTag(
        card=CardKey("Sink Below", Pitch.RED),
        tag="slow_*",
        heroes=(CardKey("A"), CardKey("B")),
        condition=Condition(opponent_tags=frozenset({"slow_*"})),
        lines=(),
    )
    spans = suggestion_views.suggestion_text(suggestion)
    assert [s.text for s in spans if s.strong] == ["Sink Below (red)", "slow_*"]
    assert "".join(s.text for s in spans) == (
        "You bring in Sink Below (red) against all 2 heroes tagged slow_*. "
        "Make it a general rule?"
    )
