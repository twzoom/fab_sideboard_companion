"""Tests for escaping and pitch dots (``ui/markup.py``)."""

import base64
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.ui.markup import (
    DOT_COLOURS,
    WORD_JOINER,
    bullets,
    cap,
    card_md,
    dots_html,
    label,
    message_md,
    pitch_image,
    pitch_md,
    plain,
)

if TYPE_CHECKING:
    from collections.abc import Callable

DOT = "●"


def test_plain_escapes_html_and_markdown() -> None:
    text = plain("<script>alert(1)</script> *bold* [x](y) `c` $m$ #h a&b")
    assert "<" not in text
    assert ">" not in text
    assert "&lt;script&gt;" in text
    assert r"\*bold\*" in text
    assert r"\[x\]" in text
    assert r"\`c\`" in text
    assert r"\$m\$" in text
    assert r"\#h" in text
    assert "a&amp;b" in text


def test_plain_keeps_quotes_readable() -> None:
    assert plain('Fyendal\'s "Spring" Tunic') == 'Fyendal\'s "Spring" Tunic'


def test_label_escapes_markdown_only() -> None:
    assert label("A <b> *deck*") == r"A \<b\> \*deck\*"


def test_cap() -> None:
    assert cap("decklist has 79 cards") == "Decklist has 79 cards"
    assert cap("") == ""


@pytest.mark.parametrize(
    ("pitch", "colour"),
    [
        (Pitch.RED, "#d01007"),
        (Pitch.YELLOW, "#fff000"),
        (Pitch.BLUE, "#1887b9"),
        (Pitch.PURPLE, "#be95be"),
    ],
)
def test_dots_count_and_colour(pitch: Pitch, colour: str) -> None:
    """1 red, 2 yellow, 3 blue, 4 purple, in the owner's colours, outlined."""
    found = dots_html(pitch)
    assert found.count(DOT) == pitch.value
    assert f"color:{colour}" in found
    assert "text-shadow" in found
    assert DOT_COLOURS[pitch] == colour


def test_white_has_no_dots() -> None:
    assert dots_html(Pitch.WHITE) == ""
    assert card_md(CardKey("Talishar"), dots=True) == "Talishar"
    assert pitch_image(CardKey("Talishar")) is None


def test_card_md_follows_the_setting() -> None:
    key = CardKey("Sink Below", Pitch.RED)
    assert card_md(key, dots=False) == "Sink Below (red)"
    dotted = card_md(key, dots=True)
    assert dotted.startswith("Sink Below <span")
    assert "(red)" not in dotted
    assert dotted.count(DOT) == 1


def test_card_name_is_escaped_before_the_dots() -> None:
    key = CardKey("<img src=x onerror=alert(1)>", Pitch.BLUE)
    for dots in (False, True):
        found = card_md(key, dots=dots)
        assert "<img" not in found
        assert "&lt;img" in found


def test_messages_keep_pitch_words() -> None:
    """Owner decision: messages never get dots, whatever the setting."""
    message = "3 copies of Sink Below (red), <b>at most</b> 2 allowed"
    text = message_md(message)
    assert text == plain(message)
    assert "Sink Below (red)" in text
    assert "<b>" not in text
    assert DOT not in text
    assert pitch_md("Purple (purple)", dots=True).count(DOT) == 4
    assert pitch_md("Purple (purple)", dots=False) == "Purple (purple)"


def test_bullets() -> None:
    found = bullets(["line 1: A (yellow)", "x_y"])
    assert found == "- line 1: A (yellow)\n- x\\_y"
    assert DOT not in bullets(["A (yellow)"])


def test_pitch_image_is_an_svg_of_the_dots() -> None:
    uri = pitch_image(CardKey("Cosmic Duality", Pitch.BLUE))
    assert uri is not None
    prefix = "data:image/svg+xml;base64,"
    assert uri.startswith(prefix)
    svg = base64.b64decode(uri.removeprefix(prefix)).decode()
    assert svg.count("<circle") == 3
    assert "#1887b9" in svg
    assert 'height="14"' in svg


@pytest.mark.parametrize(
    "text",
    [
        ":fire:",
        "a:fire:b",
        ":smile_cat:",
        ":material/home:",
        ":red[x]",
        ":blue-background[x]",
    ],
)
@pytest.mark.parametrize("escape", [plain, label])
def test_emoji_icon_and_colour_codes_are_broken(
    text: str, escape: Callable[[str], str]
) -> None:
    """Streamlit codes in a name must show as typed (a word joiner breaks them)."""
    found = escape(text)
    assert ":" + WORD_JOINER in found
    assert found.replace(WORD_JOINER, "").replace("\\", "") == text


@pytest.mark.parametrize(
    "text",
    [
        "Art of the Dragon: Blood",
        "line 6: unknown card",
        "C:\\dev\\x",
        "10:30",
        "https://example.invalid",
    ],
)
@pytest.mark.parametrize("escape", [plain, label])
def test_other_colons_get_no_hidden_character(
    text: str, escape: Callable[[str], str]
) -> None:
    """Paths, times and URLs copy out unchanged (review round 2)."""
    assert WORD_JOINER not in escape(text)
