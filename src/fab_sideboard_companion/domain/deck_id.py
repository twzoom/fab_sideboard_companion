"""Fabrary deck ids: the 26-character ULID at the end of a deck link.

The canonical form is upper case (Crockford base32: digits and letters
without I, L, O and U). The importer returns ids in this form and the store
accepts only this form, so one deck link has one spelling.
"""

import re

_DECK_ID = re.compile(r"[0-9A-HJKMNP-TV-Z]{26}")


def is_deck_id(value: str) -> bool:
    """Whether ``value`` is a canonical (upper-case, unpadded) Fabrary deck id."""
    return _DECK_ID.fullmatch(value) is not None
