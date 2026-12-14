"""The focal points of the heroes' art."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain import hero_focus
from fab_sideboard_companion.domain.hero_focus import (
    DEFAULT_FOCUS,
    HERO_FOCUS,
    focus_of,
    format_table,
    heroes_without_focus,
    parse_table,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase


def test_overrides_in_range() -> None:
    for name, (x, y) in HERO_FOCUS.items():
        assert 0 <= x <= 1, name
        assert 0 <= y <= 1, name
    assert 0 <= DEFAULT_FOCUS[0] <= 1
    assert 0 <= DEFAULT_FOCUS[1] <= 1


def test_default_for_unknown_hero() -> None:
    assert focus_of("Nobody, Not A Hero") == DEFAULT_FOCUS


def test_override_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(hero_focus.HERO_FOCUS, "Kano, Dracai of Aether", (0.2, 0.7))
    assert focus_of("Kano, Dracai of Aether") == (0.2, 0.7)


def test_heroes_without_focus(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(hero_focus.HERO_FOCUS, "Kano, Dracai of Aether", (0.2, 0.7))
    monkeypatch.delitem(hero_focus.HERO_FOCUS, "Dorinthea")
    assert heroes_without_focus(["Dorinthea", "Kano, Dracai of Aether"]) == [
        "Dorinthea"
    ]


def test_table_round_trips() -> None:
    table = {"Dorinthea": (0.45, 0.29), "Azalea, Ace of Spades": (0.26, 0.15)}
    text = format_table(table)
    assert text.splitlines()[0].startswith("    'Azalea")  # sorted by name
    assert parse_table(text) == table
    assert parse_table("{" + text + "}") == table


@pytest.mark.parametrize(
    "text",
    ["nonsense", "{'A': (1.5, 0.2)}", "{'A': (0.2,)}", "{1: (0.2, 0.2)}"],
)
def test_bad_table_is_refused(text: str) -> None:
    with pytest.raises(ValueError, match="not a"):
        parse_table(text)


@pytest.mark.slow
def test_overrides_name_real_heroes(pinned_card_db: CardDatabase) -> None:
    heroes = {
        card.key.name
        for card in pinned_card_db
        if (card.is_hero or card.is_demi_hero) and not card.is_back_face
    }
    assert set(HERO_FOCUS) <= heroes
