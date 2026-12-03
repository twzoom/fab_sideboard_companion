"""Tests for the equipment and weapon icons (``ui/icons.py``)."""

import re
from typing import TYPE_CHECKING

import pytest
from fontTools.pens.boundsPen import BoundsPen
from fontTools.svgLib.path import parse_path

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.icons import ART_DIR
from fab_sideboard_companion.ui.icons import (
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
    r'<svg xmlns="http://www\.w3\.org/2000/svg" viewBox="0 0 16 16" fill="none" '
    r'stroke="currentColor"\s+stroke-width="1\.3" stroke-linecap="round" '
    r'stroke-linejoin="round">'
    # A relative first move would shift once the paths are joined.
    r'(?:\s*<path d="M[^"<>]*"/>)+\s*</svg>\s*'
)
"""The template of an art file: one color, one stroke, ``<path d>`` only."""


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


def test_svg_is_line_art_in_the_text_color() -> None:
    found = svg("bow")
    assert found.startswith("<svg")
    assert 'stroke="currentColor"' in found
    assert 'fill="none"' in found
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
    assert {file.stem for file in ART_DIR.iterdir()} == set(ICONS)
    assert {file.suffix for file in ART_DIR.iterdir()} == {".svg"}


@pytest.mark.parametrize("name", sorted(ICONS))
def test_art_file_is_plain_line_art(name: str) -> None:
    """Paths only, nothing the renderers would drop (they read just ``d``)."""
    text = (ART_DIR / f"{name}.svg").read_text(encoding="utf-8")
    assert ART_FILE.fullmatch(text)
    assert ICONS[name] == " ".join(re.findall(r'd="([^"]*)"', text))


@pytest.mark.parametrize("name", sorted(ICONS))
def test_art_stays_on_the_canvas(name: str) -> None:
    """Half the stroke is 0.65; the owner allows an invisible 0.05 beyond it."""
    pen = BoundsPen(None)
    parse_path(ICONS[name], pen)
    assert pen.bounds is not None
    left, top, right, bottom = pen.bounds
    assert min(left, top) >= 0.6
    assert max(right, bottom) <= 15.4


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
