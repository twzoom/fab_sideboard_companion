"""Tests for hero slot exceptions (Kayo's one weapon zone, Bolfar's no weapons)."""

import re
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.hero_slots import (
    DEFAULT_SLOT_RULES,
    HERO_SLOT_EXCEPTIONS,
    SlotRules,
    slot_rules,
)
from tests.factories import SAMPLE_CARDS_CSV, downloaded_card_csv, hero_texts

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase


# Hero text that may change the loadout slots: every hero whose text matches
# must be in HERO_SLOT_EXCEPTIONS (or be reviewed and listed here as an
# in-game effect that does not change the loadout).
_SLOT_TEXT = re.compile(r"weapon zone|can't equip|equipment zone", re.IGNORECASE)
_REVIEWED_NOT_LOADOUT: frozenset[str] = frozenset()


def test_fixture_heroes(card_db: CardDatabase) -> None:
    """Kayo and Bolfar get their exceptions; other heroes get the default."""
    texts = hero_texts(SAMPLE_CARDS_CSV)
    kayo = slot_rules(card_db.get(CardKey("Kayo, Armed and Dangerous")))
    assert kayo == SlotRules(weapon_zones=1, phrase="You have 1 weapon zone.")
    assert kayo.phrase in texts["Kayo, Armed and Dangerous"]
    bolfar = slot_rules(card_db.get(CardKey("Bolfar, Bear Hands")))
    assert not bolfar.weapons_allowed
    assert bolfar.weapon_zones == DEFAULT_SLOT_RULES.weapon_zones
    assert bolfar.phrase in texts["Bolfar, Bear Hands"]
    # Gravy Bones has no slot text: the general hand rules apply.
    gravy = card_db.get(CardKey("Gravy Bones, Shipwrecked Looter"))
    assert slot_rules(gravy) is DEFAULT_SLOT_RULES
    assert not _SLOT_TEXT.search(texts[gravy.key.name])


def test_non_hero_rejected(card_db: CardDatabase) -> None:
    """Only heroes have slot rules."""
    with pytest.raises(ValueError, match="is not a hero"):
        slot_rules(card_db.get(CardKey("Anothos")))


@pytest.mark.slow
def test_exceptions_match_pinned_hero_text() -> None:
    """Each exception's phrase is still on its hero; no slot text is unreviewed."""
    path = downloaded_card_csv()
    if path is None:
        pytest.skip("card data not downloaded (scripts/fetch_cards.py)")
    heroes = hero_texts(path)
    for name, rules in HERO_SLOT_EXCEPTIONS.items():
        assert name in heroes, name
        assert rules.phrase in heroes[name], name
    matching = {name for name, text in heroes.items() if _SLOT_TEXT.search(text)}
    assert matching <= HERO_SLOT_EXCEPTIONS.keys() | _REVIEWED_NOT_LOADOUT
