"""Tests for reading a scoring set opponent from a matchup name."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format, TurnOrder
from fab_sideboard_companion.domain.hero_names import HeroAliases
from fab_sideboard_companion.importers.scoring.reading import read_opponent
from tests.importers.scoring_helpers import DORINTHEA, GRAVY

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase


@pytest.mark.parametrize(
    ("name", "key", "turn_order"),
    [
        ("Gravy Bones, Shipwrecked Looter", GRAVY, None),
        ("Gravy 2nd", GRAVY, TurnOrder.SECOND),
        ("Gravy going first", GRAVY, TurnOrder.FIRST),
        ("Gravy: Jane Doe", GRAVY, None),
        ("Looter", GRAVY, None),
        ("Mirror", DORINTHEA, None),
        ("Wizard", CardKey("@class:wizard"), None),
        ("Royal", CardKey("@talent:royal"), None),
        ("Aggro???", CardKey("@tag:aggro"), None),
        ("go wide", CardKey("@tag:go-wide"), None),
    ],
)
def test_read_opponent(
    scoring_db: CardDatabase, name: str, key: CardKey, turn_order: TurnOrder | None
) -> None:
    aliases = HeroAliases({GRAVY.name: ("Looter",)})
    heroes = scoring_db.heroes(Format.CC)
    found = read_opponent(name, heroes, aliases=aliases, mirror=DORINTHEA)
    assert found == (key, turn_order)


@pytest.mark.parametrize("name", ["Jane Doe", "Gravy and Kano", "Aggro Jane", "", "?"])
def test_unclear_names(scoring_db: CardDatabase, name: str) -> None:
    heroes = scoring_db.heroes(Format.CC)
    aliases = HeroAliases({})
    assert read_opponent(name, heroes, aliases=aliases, mirror=DORINTHEA) is None
