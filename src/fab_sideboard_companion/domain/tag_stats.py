"""The tags a deck prints match-deck statistics for: labels and list edits.

The list is an ordered tuple of distinct, trimmed strings, in the user's own
order. An entry's text alone decides its kind: ``core`` (exactly), inferred
(starts with ``<prefix>:`` for a prefix in ``domain.tags.PREFIXES``), else a
role tag. Arcane barrier and spellvoid (``TOTAL_STATS``) are loadout totals;
their numbered forms are never offered.
"""

from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.tags import (
    CORE,
    COST,
    DEFENSE,
    KEYWORD,
    KEYWORD_CONDITIONAL,
    KEYWORD_UNCONDITIONAL,
    MAKES,
    PITCH,
    POWER,
    PREFIXES,
    TYPE,
    USES,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

TOTAL_KEYWORDS: frozenset[str] = frozenset({"arcane-barrier", "spellvoid"})
"""Keyword slugs whose statistic is a total of their values."""

TOTAL_STATS: frozenset[str] = frozenset(f"{KEYWORD}:{k}" for k in TOTAL_KEYWORDS)
"""The statistic tags printed as a total, without a percentage."""

_PITCH_LABELS = {
    "0": "no pitch",
    "1": "red",
    "2": "yellow",
    "3": "blue",
    "4": "purple",
}
_TYPE_LABELS = {"demi-hero": "Demi-Hero", "off-hand": "off-hand"}
"""Type values printed as the card text writes them."""

_WAY_LABELS = {
    KEYWORD_UNCONDITIONAL: "unconditional",
    KEYWORD_CONDITIONAL: "conditional",
}
"""Keyword way prefixes and the word their labels end with."""

_TOKEN_LABELS = {MAKES: "makes", USES: "uses"}
"""Token prefixes and the word their labels start with (``makes gold``)."""


def _is_inferred(tag: str) -> bool:
    return any(tag.startswith(f"{prefix}:") for prefix in PREFIXES)


def is_role_stat(tag: str) -> bool:
    """Return whether ``tag`` is a role tag: neither ``core`` nor inferred-shaped."""
    return tag != CORE and not _is_inferred(tag)


def stat_label(tag: str) -> str:
    """Return the printed label of ``tag``; ``core`` and role tags are unchanged."""
    if not _is_inferred(tag):
        return tag
    prefix, _, value = tag.partition(":")
    if prefix == PITCH and value in _PITCH_LABELS:
        return _PITCH_LABELS[value]
    if prefix == DEFENSE and value == "none":
        return "no defense"
    if prefix in {PITCH, COST, POWER, DEFENSE}:
        return f"{prefix} {value}"
    if prefix == TYPE and value in _TYPE_LABELS:
        return _TYPE_LABELS[value]
    words = value.split("-")
    if prefix == KEYWORD and words[-1] == "x":
        words[-1] = "X"
    if prefix in _TOKEN_LABELS:
        words.insert(0, _TOKEN_LABELS[prefix])
    way = f" ({_WAY_LABELS[prefix]})" if prefix in _WAY_LABELS else ""
    return " ".join(words) + way


def tag_label(tag: str, role_names: Collection[str] = ()) -> str:
    """Return how the app shows ``tag``: its label (``stat_label``).

    An inferred tag whose label equals one of ``role_names`` (the deck's role
    tags) adds its raw tag, ``red (pitch:1)``, so the two never read alike.
    """
    shown = stat_label(tag)
    if shown != tag and shown in role_names:
        return f"{shown} ({tag})"
    return shown


def is_total_stat(tag: str) -> bool:
    """Return whether ``tag`` prints as a total (``TOTAL_STATS``)."""
    return tag in TOTAL_STATS


def is_offered_stat(tag: str) -> bool:
    """Return False only for a numbered form of a total keyword.

    ``kw:arcane-barrier-1`` and ``kw:spellvoid-x`` are not offered; every other
    tag is, numbered forms of other keywords (``kw:ward-x``) included.
    """
    stem, _, last = tag.rpartition("-")
    numbered = last == "x" or (last.isascii() and last.isdigit())
    return not (numbered and stem in TOTAL_STATS)


def check_stat_tags(tags: Sequence[str]) -> tuple[str, ...]:
    """Return ``tags`` as a tuple, each without outer whitespace.

    Raises:
        TypeError: an entry is not a str.
        ValueError: an entry is blank, listed twice (after trimming) or not
            offered (``is_offered_stat``).

    """
    checked: dict[str, None] = {}
    for tag in tags:
        if not isinstance(tag, str):
            msg = f"Statistic tag must be a str, got {tag!r}"
            raise TypeError(msg)
        trimmed = tag.strip()
        if not trimmed:
            msg = "Statistic tag must not be blank"
            raise ValueError(msg)
        if trimmed in checked:
            msg = f"Statistic tag {trimmed!r} is listed twice"
            raise ValueError(msg)
        if not is_offered_stat(trimmed):
            msg = f"{trimmed!r} is not offered as a statistic (pick the total)"
            raise ValueError(msg)
        checked[trimmed] = None
    return tuple(checked)


def add_stat(tags: tuple[str, ...], tag: str) -> tuple[str, ...]:
    """Return ``tags`` with ``tag`` at the bottom.

    Raises like ``check_stat_tags``: ``ValueError`` when ``tag`` is already
    listed, blank or not offered.
    """
    return check_stat_tags((*tags, tag))


def remove_stat(tags: tuple[str, ...], tag: str) -> tuple[str, ...]:
    """Return ``tags`` without ``tag`` (no-op if absent)."""
    return tuple(t for t in tags if t != tag)


def move_stat(tags: tuple[str, ...], tag: str, index: int) -> tuple[str, ...]:
    """Return ``tags`` with ``tag`` moved so that it ends at ``index``.

    ``index`` is zero-based within ``0..len(tags) - 1``. Raises ``ValueError``
    if ``tag`` is not listed and ``IndexError`` if ``index`` is out of range.
    """
    if tag not in tags:
        msg = f"{tag!r} is not in the statistic list"
        raise ValueError(msg)
    if not 0 <= index < len(tags):
        msg = f"Index {index} is outside 0..{len(tags) - 1}"
        raise IndexError(msg)
    rest = [t for t in tags if t != tag]
    rest.insert(index, tag)
    return tuple(rest)


def rename_stat(tags: tuple[str, ...], old: str, new: str) -> tuple[str, ...]:
    """Return ``tags`` with ``old`` replaced by ``new`` in the same position.

    No-op when ``old`` is absent. Raises like ``check_stat_tags`` when the
    result is not a valid list (``new`` already listed).
    """
    if old not in tags:
        return tags
    return check_stat_tags(tuple(new if t == old else t for t in tags))


def prune_stats(tags: tuple[str, ...], role_names: frozenset[str]) -> tuple[str, ...]:
    """Return ``tags`` without the role tags not in ``role_names``, order kept.

    ``core`` and inferred entries always stay.
    """
    return tuple(t for t in tags if not is_role_stat(t) or t in role_names)
