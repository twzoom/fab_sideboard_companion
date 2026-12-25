"""Sync target: the deck a sync goes into, or a new deck.

Staging is ``sync_stage``, confirming ``sync_confirm``. ``stage_sync`` refuses a
target with another hero: a deck's hero never changes.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fab_sideboard_companion.store.models import Deck


@dataclass(frozen=True)
class SyncTarget:
    """Where a sync goes: the deck ``deck_id``, or a new deck when ``None``."""

    deck_id: int | None = None


NEW_DECK = SyncTarget()
"""The target of a sync that creates a deck."""


def deck_id_of(deck: Deck) -> int:
    """Return the saved deck's id; ``ValueError`` before it is flushed."""
    if deck.id is None:
        msg = "The deck must be saved (flushed) first"
        raise ValueError(msg)
    return deck.id
