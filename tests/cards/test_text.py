"""Tests for the plain card text."""

import pytest

from fab_sideboard_companion.cards.text import plain_text


@pytest.mark.parametrize(
    ("textbox", "text"),
    [
        ("", ""),
        ("**Go again**", "Go again"),
        ("**Blood Debt **{br}Gain {r}.", "Blood Debt\nGain {r}."),
        (
            "**Dominate** _(Only 1 card can defend.)_{br}{br}Draw  a card.",
            "Dominate\nDraw a card.",
        ),
        ("First half.||Second half.", "First half.\nSecond half."),
        (
            "It can\N{RIGHT SINGLE QUOTATION MARK}t be defended.",
            "It can't be defended.",
        ),
        ("One line\nand another", "One line\nand another"),
    ],
)
def test_plain_text(textbox: str, text: str) -> None:
    assert plain_text(textbox) == text
