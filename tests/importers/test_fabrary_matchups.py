"""Tests for mapping Fabrary matchup names to heroes."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format, Pitch
from fab_sideboard_companion.importers.fabrary.matchups import (
    HeroMapping,
    map_matchup_names,
)
from tests.factories import make_card

if TYPE_CHECKING:
    from pathlib import Path

    from fab_sideboard_companion.cards.database import CardDatabase
    from tests.importers.conftest import PdfExport

HERO_NAMES = (
    "Betsy, Skin in the Game",
    "Dorinthea Ironsong",
    "Arakni, Huntsman",
    "Arakni, Marionette",
    "Kayo, Armed and Dangerous",
    "Olé, the Matador",
)
HEROES = tuple(make_card(name, Pitch.WHITE) for name in HERO_NAMES)


def key(name: str) -> CardKey:
    return CardKey(name)


def test_full_name_maps() -> None:
    mapping = map_matchup_names(
        ["Dorinthea Ironsong", "Arakni, Huntsman", "Betsy, Skin in the Game"], HEROES
    )
    assert mapping == HeroMapping(
        mapped=(
            (0, key("Dorinthea Ironsong")),
            (1, key("Arakni, Huntsman")),
            (2, key("Betsy, Skin in the Game")),
        ),
    )


def test_unique_moniker_maps() -> None:
    mapping = map_matchup_names(["Betsy", "Kayo"], HEROES)
    assert mapping.mapped == (
        (0, key("Betsy, Skin in the Game")),
        (1, key("Kayo, Armed and Dangerous")),
    )
    assert mapping.unmapped == ()


def test_shared_moniker_asked() -> None:
    """Two heroes are "Arakni"; "Dorinthea" is no moniker (a comma-less name is whole)."""
    mapping = map_matchup_names(["Arakni", "Dorinthea", "Betsy"], HEROES)
    assert mapping.mapped == ((2, key("Betsy, Skin in the Game")),)
    assert mapping.unmapped == (0, 1)


def test_archetype_and_custom_asked() -> None:
    names = ["Aggro", "Aggro???", "Fai and Cindra, Draconic"]
    assert map_matchup_names(names, HEROES) == HeroMapping(unmapped=(0, 1, 2))


@pytest.mark.parametrize(
    "names",
    [
        ["Betsy", "Betsy, Skin in the Game"],
        ["Betsy", "Betsy"],
        ["Kayo", "kayo"],
    ],
)
def test_two_names_one_hero_both_asked(names: list[str]) -> None:
    mapping = map_matchup_names(["Dorinthea Ironsong", *names], HEROES)
    assert mapping == HeroMapping(
        mapped=((0, key("Dorinthea Ironsong")),), unmapped=(1, 2)
    )


def test_loose_name_match() -> None:
    """Case, accents, quotes and dashes don't matter, for full names and monikers."""
    names = ["dorinthea-ironsong", "OLE", "'Betsy'", "arakni,  HUNTSMAN"]
    assert map_matchup_names(names, HEROES).mapped == (
        (0, key("Dorinthea Ironsong")),
        (1, key("Olé, the Matador")),
        (2, key("Betsy, Skin in the Game")),
        (3, key("Arakni, Huntsman")),
    )


def test_no_heroes_maps_nothing() -> None:
    assert map_matchup_names(["Betsy"], ()) == HeroMapping(unmapped=(0,))


ASKED = frozenset(
    {
        "Aggro",
        "Fai and Cindra, Draconic",
        "Cindra First",
        "Cindra 2nd",
        # Current rule: a comma-less hero name is used whole, never its first word.
        "Zyggy",
        "Jarl",
        "Lyath",
        "Kassai",
        "Dash IO",
        # A Living Legend: not CC legal.
        "Arakni, Marionette",
    }
)
MAPPED = {
    "Arakni, Huntsman": "Arakni, Huntsman",
    "Betsy": "Betsy, Skin in the Game",
    "Fang": "Fang, Dracai of Blades",
    "Gravy Bones": "Gravy Bones, Shipwrecked Looter",
    "Hala": "Hala, Bladesaint of the Vow",
    "Ira": "Ira, Scarlet Revenger",
    "Katsu": "Katsu, the Wanderer",
    "Marlynn": "Marlynn, Treasure Hunter",
    "Oscilio": "Oscilio, Forked Continuum",
    "Rhinar": "Rhinar, Reckless Rampage",
    "Valda": "Valda, Seismic Impact",
    "Vynnset": "Vynnset, Iron Maiden",
}
"""Deck 1's names that map against the card data of 2026-11-15."""


@pytest.mark.slow
def test_deck1_mapping(
    pdf_card_db: CardDatabase, pdf_export: PdfExport, deck1_pdf_path: Path
) -> None:
    names = [matchup.name for matchup in pdf_export(deck1_pdf_path).matchups]
    assert ASKED | MAPPED.keys() <= set(names)
    heroes = pdf_card_db.heroes(Format.CC)
    mapping = map_matchup_names(names, heroes)
    asked = {names[index] for index in mapping.unmapped}
    mapped = {names[index]: hero.name for index, hero in mapping.mapped}
    assert asked >= ASKED
    # A mapped hero may leave CC (a Living Legend) and be asked; never another hero.
    assert {name: hero for name, hero in MAPPED.items() if name in mapped} == mapped
    still_legal = {hero.key.name for hero in heroes}
    assert {name for name, hero in MAPPED.items() if hero in still_legal} <= set(mapped)
    assert set(mapped) | asked == set(names)
