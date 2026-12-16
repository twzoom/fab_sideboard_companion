"""Tests for the rule suggestion texts (``services/views/suggestion_views.py``)."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.rules import Condition, Line, Side
from fab_sideboard_companion.engine.suggestions import (
    MissingTag,
    RepeatedSwap,
    SharedCardTag,
    SharedOpponentTag,
)
from fab_sideboard_companion.services.views import suggestion_views
from tests.factories import tag_swap

if TYPE_CHECKING:
    from fab_sideboard_companion.engine.suggestions import Suggestion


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
        "Make it one rule?"
    )


def _repeated(side: Side, count: int, *heroes: CardKey) -> RepeatedSwap:
    card = CardKey("Sink Below", Pitch.RED)
    return RepeatedSwap(
        card=card,
        side=side,
        count=count,
        heroes=heroes,
        condition=Condition(heroes=frozenset(heroes)),
        lines=(Line.card(side, card, count),),
    )


def test_repeated_swap_text_names_the_matchups() -> None:
    heroes = tuple(CardKey(f"Hero {n}") for n in range(8))
    spans = suggestion_views.suggestion_text(_repeated(Side.ADD, 2, *heroes))
    assert "".join(s.text for s in spans) == (
        "You bring in 2 Sink Below (red) in 8 matchups. Make it one rule?"
    )
    cut = suggestion_views.suggestion_text(_repeated(Side.REMOVE, 1, *heroes[:6]))
    assert "".join(s.text for s in cut).startswith(
        "You take out 1 Sink Below (red) in 6"
    )


def test_suggestion_keys_follow_the_pattern() -> None:
    a, b, c = (CardKey(n) for n in "ABC")
    base = _repeated(Side.ADD, 2, a, b, c)
    key = suggestion_views.suggestion_key
    assert key(base) == key(_repeated(Side.ADD, 2, a, b, c))
    others = [
        _repeated(Side.ADD, 1, a, b, c),
        _repeated(Side.REMOVE, 2, a, b, c),
        _repeated(Side.ADD, 2, a, b),
        MissingTag(CardKey("Sink Below", Pitch.RED), (a, b, c)),
        MissingTag(CardKey("Sink Below", Pitch.BLUE), (a, b, c)),
    ]
    assert len({key(base), *(key(o) for o in others)}) == 1 + len(others)


def _rows(*found: Suggestion) -> tuple[suggestion_views.SuggestionRow, ...]:
    return tuple(
        suggestion_views.SuggestionRow(s, suggestion_views.suggestion_text(s), "A")
        for s in found
    )


def test_tag_and_rule_of_the_same_heroes_merge() -> None:
    heroes = tuple(CardKey(f"Hero {n}") for n in range(9))
    card = CardKey("Sink Below", Pitch.RED)
    tag, rule = _rows(MissingTag(card, heroes), _repeated(Side.ADD, 2, *heroes))

    (entry,) = suggestion_views.suggestion_entries((tag, rule))

    assert "".join(s.text for s in entry.text) == (
        "You bring in 2 Sink Below (red) in 9 matchups whose heroes share no tag."
    )
    assert [(o.row, o.dismiss_key) for o in entry.offers] == [
        (rule, rule.key),
        (tag, f"{tag.key}|2"),
    ]


def test_different_patterns_stay_separate() -> None:
    heroes = tuple(CardKey(f"Hero {n}") for n in range(4))
    card = CardKey("Sink Below", Pitch.RED)
    other = CardKey("Sink Below", Pitch.BLUE)
    rows = _rows(
        MissingTag(card, heroes),
        MissingTag(other, heroes[:3]),
        _repeated(Side.ADD, 2, *heroes[:3]),
        _repeated(Side.REMOVE, 2, *heroes),
    )

    entries = suggestion_views.suggestion_entries(rows)

    assert [(e.text, [o.row for o in e.offers]) for e in entries] == [
        (row.text, [row]) for row in rows
    ]
    assert all(o.dismiss_key == o.row.key for e in entries for o in e.offers)
