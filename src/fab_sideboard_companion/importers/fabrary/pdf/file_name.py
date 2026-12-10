"""Fabrary's deck name, read from a decklist registration pdf's file name.

Fabrary saves the sheet as "<deck name> deck list.pdf". The match is lenient
(owner decision): any case, spaces, underscores or hyphens around "deck list",
and a browser's duplicate marker (" (1)") right after it. A marker without the
suffix may be part of the deck's name and stays.
"""

import re

__all__ = ["deck_name_from_file_name"]

_EXTENSION = re.compile(r"\.pdf$", re.IGNORECASE)
_SUFFIX = re.compile(r"(?:^|[\s_-]+)deck[\s_-]+list(?:\s*\(\d+\))?$", re.IGNORECASE)


def deck_name_from_file_name(file_name: str) -> str | None:
    """Return the deck name a registration pdf's file name gives, else ``None``.

    Drops any folder, a ``.pdf`` extension and Fabrary's " deck list" suffix
    (with a duplicate marker after it); ``None`` when nothing is left.
    """
    stem = _EXTENSION.sub("", re.split(r"[/\\]", file_name)[-1]).strip()
    return _SUFFIX.sub("", stem).strip() or None
