"""Tests for hero deckbuilding restrictions (Emperor: only red cards)."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.hero_restrictions import (
    HERO_RESTRICTIONS,
    restriction_violated,
)
from tests.factories import SAMPLE_CARDS_CSV, downloaded_card_csv, hero_texts

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase

EMPEROR = CardKey("Emperor, Dracai of Aesir")


def test_emperor_restriction(card_db: CardDatabase) -> None:
    emperor = card_db.get(EMPEROR)
    red = card_db.get(CardKey("Aether Flare", Pitch.RED))
    blue = card_db.get(CardKey("Cosmic Awakening", Pitch.BLUE))
    pitchless = card_db.get(CardKey("Goldfin Harpoon"))
    equipment = card_db.get(CardKey("Alluvion Constellas"))
    evo = card_db.get(CardKey("Evo Battery Pack", Pitch.YELLOW))
    flip = card_db.get(CardKey("Singularity", Pitch.RED))
    assert evo.is_deck_equipment
    assert flip.flips_to_demi_hero
    assert restriction_violated(emperor, evo) is HERO_RESTRICTIONS[EMPEROR.name]
    assert restriction_violated(emperor, flip) is None
    assert restriction_violated(emperor, red) is None
    assert restriction_violated(emperor, equipment) is None
    assert restriction_violated(emperor, blue) is HERO_RESTRICTIONS[EMPEROR.name]
    assert restriction_violated(emperor, pitchless) is not None
    other = card_db.get(CardKey("Dorinthea Ironsong"))
    assert restriction_violated(other, blue) is None


def test_fixture_text_has_phrase() -> None:
    texts = hero_texts(SAMPLE_CARDS_CSV)
    for name, restriction in HERO_RESTRICTIONS.items():
        assert restriction.phrase in texts[name]


@pytest.mark.slow
def test_restrictions_match_pinned_hero_text() -> None:
    """Each phrase is still on its hero in the pinned card data."""
    path = downloaded_card_csv()
    if path is None:
        pytest.skip("card data not downloaded (scripts/fetch_cards.py)")
    texts = hero_texts(path)
    for name, restriction in HERO_RESTRICTIONS.items():
        assert name in texts, name
        assert restriction.phrase in texts[name], name
