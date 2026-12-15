"""The hero naming tables and labels against the downloaded card data."""

import datetime as dt
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.enums import Format
from fab_sideboard_companion.domain.hero_names import (
    DEFAULT_ALIASES,
    DEFAULT_HERO_ALIASES,
    HERO_SPELLINGS,
    SHORT_NAME_EXCEPTIONS,
    HeroAliases,
    HeroNamer,
    canonical_hero,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card

pytestmark = pytest.mark.slow


def _all_heroes(cards: CardDatabase) -> list[Card]:
    return [card for card in cards if card.is_hero and not card.is_back_face]


def test_tables_name_heroes_of_the_data(pinned_card_db: CardDatabase) -> None:
    names = {card.key.name for card in _all_heroes(pinned_card_db)}
    expected = {*SHORT_NAME_EXCEPTIONS, *DEFAULT_ALIASES, *HERO_SPELLINGS.values()}
    assert expected <= names


def test_default_aliases_are_accepted(pinned_card_db: CardDatabase) -> None:
    names = [card.key.name for card in _all_heroes(pinned_card_db)]
    aliases = HeroAliases({})
    for hero, alias in DEFAULT_ALIASES.items():
        aliases = aliases.with_alias(hero, alias, names).with_selected(hero, alias)
    assert aliases == DEFAULT_HERO_ALIASES


@pytest.mark.parametrize("fmt", list(Format))
def test_labels_are_unique(pinned_card_db: CardDatabase, fmt: Format) -> None:
    """A released and an unreleased hero may share a label (owner decision)."""
    today = dt.datetime.now(tz=dt.UTC).date()
    heroes = pinned_card_db.heroes(fmt)
    namer = HeroNamer(heroes, DEFAULT_HERO_ALIASES, today)
    for released in (True, False):
        names = {
            canonical_hero(card.key.name)
            for card in heroes
            if card.released_by(today) is released
        }
        labels = [namer.label(name).casefold() for name in names]
        assert len(labels) == len(set(labels)), sorted(labels)


def test_no_card_name_reads_as_a_target(pinned_card_db: CardDatabase) -> None:
    """Matchup targets are keys whose name starts with "@" (``domain.targets``)."""
    assert not [card.key for card in pinned_card_db if card.key.name.startswith("@")]
