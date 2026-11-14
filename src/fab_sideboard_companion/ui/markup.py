"""Markdown and HTML for the screens: escaping and pitch dots (no Streamlit).

Screens render most text with ``unsafe_allow_html=True`` (pitch dots and
icons are HTML), so every card name, deck name, message and export text goes
through ``plain`` first: it HTML-escapes the text, then backslash-escapes the
Markdown characters, so a name can never inject markup.

Pitch dots (owner decision): with the "dots" setting, a pitch written as
" (red)" etc. becomes coloured dots: 1 red, 2 yellow, 3 blue, 4 purple; a
pitchless (white) card has no pitch text, so no dots. Places where no HTML
renders (radio options, the split editor's cells) keep the text form, and the
split editor's Pitch column shows the dots as an SVG image (``pitch_image``).
Dots are only for card listings (decklist, review changes, loadout lines):
messages (errors, warnings, deck checks, import problems, split notes) always
keep the pitch words (owner decision 2026-11-14), so ``message_md`` and
``bullets`` take no dots setting.
"""

import base64
import html
import re
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import Pitch

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fab_sideboard_companion.domain.cards import CardKey

_MARKDOWN = re.compile(r"([\\`*_\[\]<>#|~$])")
_PITCH_TEXT = re.compile(r" \((red|yellow|blue|purple)\)")
_CODE_COLON = re.compile(r":(?=[\w+\\-]+(?::|\\?\[)|material/)")
"""A colon that opens a Streamlit code: ``:fire:``, ``:smile_cat:`` (its ``_``
is backslash-escaped by then), ``:material/home:``, ``:red[`` and
``:blue-background[`` (the bracket maybe escaped)."""
WORD_JOINER = chr(0x2060)
r"""An invisible, zero-width character put after a colon that opens a code.

Streamlit's Markdown turns ``:fire:`` into an emoji, ``:material/home:`` into
an icon and ``:red[...]`` into coloured text. A backslash before the colon or
the entity ``&#58;`` does not stop the emoji and icon plugins: they run on the
parsed text, where both are a plain colon again. A word joiner after the
colon breaks the code and shows nothing. Other colons (a Windows path,
``10:30``, ``https://``) stay as they are, so copied text has no hidden
character.
"""

DOT_COLOURS: dict[Pitch, str] = {
    Pitch.RED: "#d01007",
    Pitch.YELLOW: "#fff000",
    Pitch.BLUE: "#1887b9",
    Pitch.PURPLE: "#be95be",
}
"""The pitch dot colours (owner's choice); a pitch's dot count is its value."""

_DOT_OUTLINE = "rgba(0,0,0,.6)"
"""A thin dark outline: keeps the yellow dot visible on white (and on dark)."""
_DOT = "●"
_DOT_STYLE = (
    "color:{colour};letter-spacing:1px;"
    f"text-shadow:0 0 1px {_DOT_OUTLINE},0 0 1px {_DOT_OUTLINE}"
)


def plain(text: str) -> str:
    """Return ``text`` safe for Markdown rendered with HTML allowed.

    HTML special characters become entities (``<`` is ``&lt;``) and Markdown
    characters are backslash-escaped, so the text shows exactly as written; a
    colon that opens an emoji, icon or colour code gets a ``WORD_JOINER``.
    """
    return _no_codes(_MARKDOWN.sub(r"\\\1", html.escape(text, quote=False)))


def label(text: str) -> str:
    """Return ``text`` for a widget label or radio option (Markdown, no HTML).

    Only the Markdown characters are escaped: these places never render HTML,
    so an entity would show as typed. Colons as in ``plain``.
    """
    return _no_codes(_MARKDOWN.sub(r"\\\1", text))


def _no_codes(text: str) -> str:
    return _CODE_COLON.sub(":" + WORD_JOINER, text)


def cap(message: str) -> str:
    """Return a library message with its first letter capitalised."""
    return message[:1].upper() + message[1:]


def dots_html(pitch: Pitch) -> str:
    """Return the HTML dots of ``pitch`` ("" for white: pitchless cards)."""
    colour = DOT_COLOURS.get(pitch)
    if colour is None:
        return ""
    style = _DOT_STYLE.format(colour=colour)
    return f'<span style="{style}">{_DOT * pitch.value}</span>'


def _dots(match: re.Match[str]) -> str:
    return " " + dots_html(Pitch[match[1].upper()])


def pitch_md(text: str, *, dots: bool) -> str:
    """Return escaped ``text`` with " (red)" etc. as dots when ``dots`` is on.

    ``text`` must already be escaped (``plain``): only the pitch words are
    replaced, by HTML spans. Render with ``unsafe_allow_html=True``.
    """
    return _PITCH_TEXT.sub(_dots, text) if dots else text


def card_md(key: CardKey, *, dots: bool) -> str:
    """Return a card key as escaped Markdown: "Name (red)" or "Name" + dots."""
    if not dots or key.pitch not in DOT_COLOURS:
        return plain(str(key))
    return f"{plain(key.name)} {dots_html(key.pitch)}"


def message_md(message: str) -> str:
    """Return a library message escaped and capitalised; pitch stays words."""
    return plain(cap(message))


def bullets(items: Iterable[str]) -> str:
    """Return messages as an escaped Markdown bullet list (pitch as words)."""
    return "\n".join(f"- {plain(item)}" for item in items)


def pitch_image(key: CardKey) -> str | None:
    """Return the key's pitch dots as an SVG data URI (a table image column).

    ``None`` for a pitchless card. The dots are drawn half size on a 14 px
    high canvas (the owner's choice for the split editor).
    """
    colour = DOT_COLOURS.get(key.pitch)
    if colour is None:
        return None
    count = key.pitch.value
    circles = "".join(
        f'<circle cx="{3.5 + 5.5 * index}" cy="7" r="2.25" fill="{colour}" '
        'stroke="#000" stroke-opacity=".6" stroke-width=".5"/>'
        for index in range(count)
    )
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{5.5 * count + 1.5}" '
        f'height="14">{circles}</svg>'
    )
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()
