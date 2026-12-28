"""The two parts of the scoring set, and what a generator may learn from.

About a fifth of the set is held back for final scores; everything that is tuned
or learned uses only the tuning part. The part is computed from a fixed seed, so
it is stored nowhere, and adding decks never moves a deck to the other part.
"""

import hashlib
from enum import StrEnum
from functools import cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fab_sideboard_companion.importers.scoring.folder import LoadedDeck

SPLIT_SEED = 312
"""Never change it: decks that were tuned on would move into the held-back part."""

_HELD_BACK_PERCENT = 20


class Part(StrEnum):
    """A part of the set."""

    TUNING = "tuning"
    HELD_BACK = "held-back"


def _group(deck: LoadedDeck) -> tuple[str, str]:
    """Return what keeps decks together: an author's decks of one hero.

    Those are often versions of one deck. A deck without an author is alone.
    """
    return deck.entry.author_key or deck.entry.file, deck.entry.hero.name


def part_of(deck: LoadedDeck) -> Part:
    """Return the part the deck belongs to."""
    return _part_of_group(*_group(deck))


@cache
def _part_of_group(author: str, hero: str) -> Part:
    text = "\n".join((str(SPLIT_SEED), author, hero))
    number = int.from_bytes(hashlib.sha256(text.encode()).digest()[:8])
    return Part.HELD_BACK if number % 100 < _HELD_BACK_PERCENT else Part.TUNING


def learning_pool(
    deck: LoadedDeck, decks: Iterable[LoadedDeck]
) -> tuple[LoadedDeck, ...]:
    """Return the decks a generator may learn from to plan for ``deck``.

    Only the tuning part, without the deck itself: its author's other decks of
    the hero and exact copies count as the same deck.
    """
    return tuple(
        other
        for other in decks
        if part_of(other) is Part.TUNING
        and _group(other) != _group(deck)
        and other.decklist != deck.decklist
    )
