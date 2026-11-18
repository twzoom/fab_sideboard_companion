"""Loose card-name comparison, shared by name lookup and the legality lists."""

import re
import unicodedata

_QUOTES = re.compile(
    "[\"'`\N{LEFT SINGLE QUOTATION MARK}\N{RIGHT SINGLE QUOTATION MARK}"
    "\N{LEFT DOUBLE QUOTATION MARK}\N{RIGHT DOUBLE QUOTATION MARK}]"
)
_DASHES = re.compile("[-\N{HYPHEN}-\N{HORIZONTAL BAR}]")


def loose_name(name: str) -> str:
    """Return a card name compared loosely (owner decision 2026-11-15).

    Case, accents, quotes and apostrophes, hyphens and dashes (as spaces)
    and repeated spaces are ignored: ``"Olé"`` and ``"ole"`` match, as do
    ``"Bolt'n Shot"`` and ``"Bolt'n' Shot"``.
    """
    text = unicodedata.normalize("NFKD", name.casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = _DASHES.sub(" ", _QUOTES.sub("", text))
    return " ".join(text.split())
