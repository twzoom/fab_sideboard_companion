"""Deckbuilding restrictions printed on a hero card.

``HERO_RESTRICTIONS`` lists the heroes whose text limits which deck cards they
may have, keyed by the exact hero name, together with the phrase of the card text
each entry is based on (the slow test ``tests/domain/test_hero_restrictions.py``
checks the phrase against the pinned ``card.json``, so a card-data update that
rewords a hero fails loudly).

Only the Emperor is modelled. ``Emperor, Dracai of Aesir`` says "You may only
have red cards in your deck." Interpretation:

* "in your deck" means deck cards: the cards that count in the match deck
  (``Card.counts_in_match_deck``), in the main deck and in the sideboard (a
  sideboarded card may be swapped into the deck). Equipment, weapons and
  Demi-Heroes are not in the deck and are not restricted; the hero and tokens
  are never in the deck.
* "red" is the printed pitch color (``Pitch.RED``). A card without a color
  (pitchless, e.g. an Arrow attack action) is not red and is not allowed.

Other restrictive heroes (Shiyana, Brutus, The Librarian, Brevant, Ruu'di) are
deliberately not handled: they are not relevant to SAGE (owner decision).
"""

from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import Pitch

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fab_sideboard_companion.domain.cards import Card


@dataclass(frozen=True, slots=True)
class HeroRestriction:
    """A hero's limit on the pitch color of its deck cards.

    ``phrase`` is the hero text the restriction comes from; messages quote it.
    """

    allowed_pitches: frozenset[Pitch]
    phrase: str


HERO_RESTRICTIONS: Mapping[str, HeroRestriction] = MappingProxyType(
    {
        "Emperor, Dracai of Aesir": HeroRestriction(
            allowed_pitches=frozenset({Pitch.RED}),
            phrase="You may only have red cards in your deck.",
        ),
    }
)
"""Heroes with a deckbuilding restriction, by exact hero name (card.json v8.2.0)."""


def restriction_violated(hero: Card, card: Card) -> HeroRestriction | None:
    """Return the restriction of ``hero`` that ``card`` breaks, else None."""
    restriction = HERO_RESTRICTIONS.get(hero.key.name)
    if restriction is None or not card.counts_in_match_deck:
        return None
    if card.key.pitch in restriction.allowed_pitches:
        return None
    return restriction
