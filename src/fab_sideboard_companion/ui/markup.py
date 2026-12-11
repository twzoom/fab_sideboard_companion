"""Markdown and HTML for the screens: escaping and pitch dots (no Streamlit).

Screens render most text with ``unsafe_allow_html=True`` (pitch dots and
icons are HTML), so every card name, deck name, message and export text goes
through ``plain`` first: it HTML-escapes the text, then backslash-escapes the
Markdown characters, so a name can never inject markup. Widget labels, radio
options, titles and captions render no HTML and take ``label``. ``selectbox``
options and ``st.data_editor`` cells are plain text: no escaping, no HTML.

Pitch dots (owner decision): with the "dots" setting, a pitch written as
" (red)" etc. becomes colored dots: 1 red, 2 yellow, 3 blue, 4 purple; a
pitchless (white) card has no pitch text, so no dots. Places where no HTML
renders (radio options) keep the text form.
Dots are only for card listings (decklist, review changes, loadout lines):
messages (errors, warnings, deck checks, import problems, split notes) always
keep the pitch words (owner decision), so ``message_md`` and
``bullets`` take no dots setting.
"""

import html
import re
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import DOT_COLORS, Pitch

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.services.views.suggestion_views import Span

_MARKDOWN = re.compile(r"([\\`*_\[\]<>#|~$])")
_BLOCK_START = re.compile(r"^(\d{1,9}(?=[.)])|(?=[-+]))([-+.)])")
_PITCH_TEXT = re.compile(r" \((red|yellow|blue|purple)\)")
_CODE_COLON = re.compile(r":(?=[\w+\\-]+(?::|\\?\[)|material/)")
"""A colon that opens a Streamlit code: ``:fire:``, ``:smile_cat:`` (its ``_``
is backslash-escaped by then), ``:material/home:``, ``:red[`` and
``:blue-background[`` (the bracket maybe escaped)."""
WORD_JOINER = chr(0x2060)
r"""An invisible, zero-width character put after a colon that opens a code.

Streamlit's Markdown turns ``:fire:`` into an emoji, ``:material/home:`` into
an icon and ``:red[...]`` into colored text. A backslash before the colon or
the entity ``&#58;`` does not stop the emoji and icon plugins: they run on the
parsed text, where both are a plain colon again. A word joiner after the
colon breaks the code and shows nothing. Other colons (a Windows path,
``10:30``, ``https://``) stay as they are, so copied text has no hidden
character.
"""

_DOT_OUTLINE = "rgba(0,0,0,.6)"
"""A thin dark outline: keeps the yellow dot visible on white (and on dark)."""
_DOT = "●"
_DOT_STYLE = (
    "color:{color};letter-spacing:1px;"
    f"text-shadow:0 0 1px {_DOT_OUTLINE},0 0 1px {_DOT_OUTLINE}"
)


def plain(text: str) -> str:
    """Return ``text`` safe for Markdown rendered with HTML allowed.

    HTML special characters become entities (``<`` is ``&lt;``) and Markdown
    characters are backslash-escaped, so the text shows exactly as written; a
    colon that opens an emoji, icon or color code gets a ``WORD_JOINER``.
    """
    return _no_codes(_MARKDOWN.sub(r"\\\1", html.escape(text, quote=False)))


def label(text: str) -> str:
    """Return ``text`` for a widget label or radio option (Markdown, no HTML).

    Only the Markdown characters are escaped: these places never render HTML,
    so an entity would show as typed. Colons as in ``plain``.
    """
    return _no_codes(_MARKDOWN.sub(r"\\\1", text))


def line_label(text: str) -> str:
    """Return one line of ``text`` shown as typed where it starts a Markdown block.

    ``label``, plus a backslash that keeps a leading "-", "+", "1." or "1)"
    from becoming a list or a rule (``label`` already covers "#" and ">").
    """
    return _BLOCK_START.sub(r"\1\\\2", label(text))


def _no_codes(text: str) -> str:
    return _CODE_COLON.sub(":" + WORD_JOINER, text)


def cap(message: str) -> str:
    """Return a library message with its first letter capitalized."""
    return message[:1].upper() + message[1:]


def dots_html(pitch: Pitch) -> str:
    """Return the HTML dots of ``pitch`` ("" for white: pitchless cards)."""
    color = DOT_COLORS.get(pitch)
    if color is None:
        return ""
    style = _DOT_STYLE.format(color=color)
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
    if not dots or key.pitch not in DOT_COLORS:
        return plain(str(key))
    return f"{plain(key.name)} {dots_html(key.pitch)}"


def message_md(message: str) -> str:
    """Return a library message escaped and capitalized; pitch stays words."""
    return plain(cap(message))


def spans_md(spans: Iterable[Span]) -> str:
    """Return a view's plain spans as Markdown: each ``label``-escaped, strong ones bold."""
    return "".join(
        f"**{label(span.text)}**" if span.strong else label(span.text) for span in spans
    )


def bullets(items: Iterable[str]) -> str:
    """Return messages as an escaped Markdown bullet list (pitch as words)."""
    return "\n".join(f"- {plain(item)}" for item in items)
