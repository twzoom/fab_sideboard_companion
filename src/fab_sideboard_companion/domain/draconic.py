"""Cards that want to be Draconic, so they use Fealty tokens (owner decision).

Fealty reads "Destroy this: The next card you play this turn is Draconic". A
non-Draconic card whose text checks "if it is Draconic" wants that, so it gets
``token-uses:fealty`` (``engine/tags.py``). Only that self-check counts: cards
that reward an earlier Draconic attack or count Draconic chain links don't
(owner decision). ``WANTS_DRACONIC`` lists them by exact name with the phrase
the decision rests on; the slow test ``tests/domain/test_draconic.py`` checks
the phrase against the downloaded card data and that no such card is missing.
"""

from types import MappingProxyType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fab_sideboard_companion.domain.cards import Card

FEALTY = "fealty"
"""The slug of the Fealty token."""

DRACONIC_PHRASE = "if it is Draconic"
"""The text that makes a card want to be Draconic."""

WANTS_DRACONIC: Mapping[str, str] = MappingProxyType(
    dict.fromkeys(
        (
            "Art of the Dragon: Blood",
            "Art of the Dragon: Claw",
            "Art of the Dragon: Fire",
            "Art of the Dragon: Scale",
            "Dragon Power",
            "Silver Talons",
        ),
        DRACONIC_PHRASE,
    )
)
"""Card name to the phrase of its text that wants it to be Draconic."""


def wants_draconic(card: Card) -> bool:
    """Return whether the card wants to be Draconic (any pitch)."""
    return card.key.name in WANTS_DRACONIC
