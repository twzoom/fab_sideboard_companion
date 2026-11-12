"""Tests for hero slot exceptions (Kayo's one weapon zone, Bolfar's no weapons)."""

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.hero_slots import (
    DEFAULT_SLOT_RULES,
    HERO_SLOT_EXCEPTIONS,
    SlotRules,
    slot_rules,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase

PINNED_DIR = Path(__file__).parents[2] / "data" / "cards"
SAMPLE = Path(__file__).parents[1] / "fixtures" / "cards_sample.json"

# Hero text that may change the loadout slots: every hero whose text matches
# must be in HERO_SLOT_EXCEPTIONS (or be reviewed and listed here as an
# in-game effect that does not change the loadout).
_SLOT_TEXT = re.compile(r"weapon zone|can't equip|equipment zone", re.IGNORECASE)
_REVIEWED_NOT_LOADOUT: frozenset[str] = frozenset()


def _pinned_card_json() -> Path | None:
    version_file = PINNED_DIR / "VERSION"
    if not version_file.exists():
        return None
    path = PINNED_DIR / version_file.read_text(encoding="utf-8").strip() / "card.json"
    return path if path.exists() else None


def _hero_texts(path: Path) -> dict[str, str]:
    """Map hero names to functional text, reading card.json as plain data."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return {
        card["name"]: card.get("functional_text", "")
        for card in data
        if "Hero" in card["types"]
    }


def test_fixture_heroes(card_db: CardDatabase) -> None:
    """Kayo and Bolfar get their exceptions; other heroes get the default."""
    texts = _hero_texts(SAMPLE)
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
    path = _pinned_card_json()
    if path is None:
        pytest.skip("pinned card.json not downloaded (scripts/fetch_cards.py)")
    heroes = _hero_texts(path)
    for name, rules in HERO_SLOT_EXCEPTIONS.items():
        assert name in heroes, name
        assert rules.phrase in heroes[name], name
    matching = {name for name, text in heroes.items() if _SLOT_TEXT.search(text)}
    assert matching <= HERO_SLOT_EXCEPTIONS.keys() | _REVIEWED_NOT_LOADOUT
