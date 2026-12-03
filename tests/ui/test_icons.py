"""Tests for the equipment and weapon icons (``ui/icons.py``)."""

import re
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.icons import ART_DIR
from fab_sideboard_companion.ui.icons import (
    CREDIT,
    EQUIPMENT_ICONS,
    ICONS,
    UNKNOWN,
    WEAPON_ICONS,
    icon_for,
    slot_label,
    svg,
    weapon_subtypes,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase


ART_FILE = re.compile(
    r'<svg xmlns="http://www\.w3\.org/2000/svg" viewBox="0 0 512 512">'
    r'<path fill="#000" d="([^"<>]+)"/></svg>\s*'
)
"""The template of a game-icons.net file: one filled path, nothing else."""


@pytest.mark.parametrize(
    ("name", "icon", "slot"),
    [
        ("Teklo Base Head", "head", "head"),
        ("Aether Ironweave", "chest", "chest"),
        ("Aether Bindings of the Third Age", "arms", "arms"),
        ("Achilles Accelerator", "legs", "legs"),
        ("Arcane Lantern", "off-hand", "off-hand"),
        ("Driftwood Quiver", "quiver", "quiver"),
        ("Polly Cranka", "companion", "off-hand (companion)"),
        ("Adaptive Plating", "modular", "modular"),
        ("Anothos", "hammer", "2H weapon"),
        ("Ball Breaker", "flail", "1H weapon"),
        ("Dreadbore", "bow", "2H weapon"),
        ("Parry Blade", "sword", "1H weapon"),
        ("Talishar, the Lost Prince", "sword", "2H weapon"),
        ("Teklo Blaster", "gun", "2H weapon"),
    ],
)
def test_icon_and_slot_from_card_data(
    card_db: CardDatabase, name: str, icon: str, slot: str
) -> None:
    card = card_db.get(CardKey(name))
    assert icon_for(card) == icon
    assert slot_label(card) == slot


def test_deck_cards_get_the_fallback(card_db: CardDatabase) -> None:
    card = card_db.get(CardKey("Sink Below", Pitch.RED))
    assert icon_for(card) == UNKNOWN
    assert slot_label(card) == ""
    assert weapon_subtypes(card) == frozenset()


def test_weapon_subtypes_leave_out_hands_and_classes(card_db: CardDatabase) -> None:
    assert weapon_subtypes(card_db.get(CardKey("Talishar, the Lost Prince"))) == {
        "sword"
    }


def test_svg_is_filled_in_the_text_color() -> None:
    found = svg("bow")
    assert found.startswith('<svg width="24" height="24" viewBox="0 0 512 512"')
    assert 'fill="currentColor"' in found
    assert ICONS["bow"] in found


def test_unknown_name_draws_the_fallback() -> None:
    assert ICONS[UNKNOWN] in svg("no-such-icon")


def test_icon_sets() -> None:
    """Zones, hand items, companion, modular, empty hands, fallback; 24 weapons."""
    assert set(EQUIPMENT_ICONS) == {
        "head",
        "chest",
        "arms",
        "legs",
        "off-hand",
        "quiver",
        "companion",
        "modular",
        "hands",
        UNKNOWN,
    }
    assert len(WEAPON_ICONS) == 25


def test_one_art_file_per_icon() -> None:
    assert {file.stem for file in ART_DIR.glob("*.svg")} == set(ICONS)
    assert {file.name for file in ART_DIR.iterdir() if file.suffix != ".svg"} == {
        "ATTRIBUTION.md",
        "LICENSE.txt",
    }


@pytest.mark.parametrize("name", sorted(ICONS))
def test_art_file_is_one_filled_path(name: str) -> None:
    """The renderers read just ``d``: anything else in a file would be dropped."""
    found = ART_FILE.fullmatch((ART_DIR / f"{name}.svg").read_text(encoding="utf-8"))
    assert found
    assert ICONS[name] == found[1]


def test_every_icon_and_artist_is_credited() -> None:
    attribution = (ART_DIR / "ATTRIBUTION.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| (\S+)\.svg \| .* \| (\S+) \|$", attribution, re.MULTILINE)
    assert {name for name, _ in rows} == set(ICONS)
    credit = CREDIT.lower().replace(" ", "-")
    assert [artist for _, artist in rows if artist not in credit] == []
    assert "creativecommons.org/licenses/by/3.0" in CREDIT


@pytest.mark.slow
def test_every_weapon_subtype_in_the_pinned_data_has_an_icon(
    pinned_card_db: CardDatabase,
) -> None:
    """A new subtype in new card data needs an icon (or a deliberate fallback)."""
    subtypes = {
        subtype
        for card in pinned_card_db
        if card.is_weapon and card.counts_toward_decklist
        for subtype in weapon_subtypes(card)
    }
    assert subtypes - WEAPON_ICONS.keys() == set()
    assert set(WEAPON_ICONS) == subtypes


@pytest.mark.slow
def test_every_loadout_card_in_the_pinned_data_has_an_icon(
    pinned_card_db: CardDatabase,
) -> None:
    missing = [
        str(card.key)
        for card in pinned_card_db
        if card.counts_toward_decklist
        and (card.is_equipment or card.is_weapon)
        and icon_for(card) == UNKNOWN
    ]
    assert missing == []
