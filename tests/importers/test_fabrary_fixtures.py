"""Checks on the Fabrary export fixtures: privacy, card data and consistency."""

import re
from collections import Counter
from typing import TYPE_CHECKING

import pdfplumber
import pytest

from fab_sideboard_companion.cards.database import DEFAULT_DATA_DIR, CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.importers.fabrary.text import parse_text_export

if TYPE_CHECKING:
    from pathlib import Path

PLACEHOLDER_ID = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
PDF_FIXTURES = (
    "deck1.pdf",
    "sage.pdf",
    "cindra_overflow.pdf",
    "cindra_dots.pdf",
    "levia.pdf",
    "soul_of_existence.pdf",
    "name_images.pdf",
    "name_image_unknown.pdf",
)


def parse_cards(text: str) -> Counter[CardKey]:
    """Count the cards of a text export."""
    return Counter(parse_text_export(text).cards)


@pytest.mark.parametrize("name", PDF_FIXTURES)
def test_pdf_personal_fields_are_blank(fabrary_dir: Path, name: str) -> None:
    """Full Name, GEM ID and Pronouns have no text after their labels."""
    with pdfplumber.open(fabrary_dir / name) as pdf:
        text = pdf.pages[0].extract_text()
    lines = text.splitlines()
    assert lines[0] == "DECK REGISTRATION SHEET"
    assert lines[1] == "Full Name GEM ID"
    assert lines[2] == "Pronouns Date"
    assert lines[3].endswith(" Event")


PRODUCERS = {
    "cindra_dots.pdf": "PDFium",
    "name_images.pdf": "fab-sideboard-companion synthetic test fixture",
    "name_image_unknown.pdf": "fab-sideboard-companion synthetic test fixture",
}
"""Producers of the fixtures that are not plain Fabrary exports (jsPDF):
``cindra_dots.pdf`` joins two exports' pages with pypdfium2; the name-image
fixtures are written by a script (``docs/fabrary.md``)."""


@pytest.mark.parametrize("name", PDF_FIXTURES)
def test_pdf_metadata_holds_no_personal_data(fabrary_dir: Path, name: str) -> None:
    """Only the producer and creation date are set; no XMP packet."""
    with pdfplumber.open(fabrary_dir / name) as pdf:
        metadata = pdf.metadata
    assert set(metadata) <= {"Producer", "CreationDate"}
    assert metadata["Producer"].startswith(PRODUCERS.get(name, "jsPDF"))
    data = (fabrary_dir / name).read_bytes()
    assert b"<x:xmpmeta" not in data
    if name.startswith("name_image"):
        assert b"/ID" not in data  # written by a script: no file identifier


def test_no_real_deck_links(fabrary_dir: Path) -> None:
    """Fixture files only link to, or mention, the placeholder deck id."""
    link = re.compile(rb"fabrary\.net/decks/([0-9A-Za-z]+)")
    bare = re.compile(rb"\b[0-9A-HJKMNP-TV-Z]{26}\b")
    placeholder = PLACEHOLDER_ID.encode()
    for path in sorted(fabrary_dir.iterdir()):
        data = path.read_bytes()
        for found in link.findall(data):
            assert found == placeholder, path.name
        if path.suffix != ".pdf":
            assert set(bare.findall(data)) <= {placeholder}, path.name
    assert PLACEHOLDER_ID in (fabrary_dir / "deck1.txt").read_text(encoding="utf-8")


def test_split_totals_match_text_export(
    deck1_text: str, deck1_split_counts: tuple[Counter[CardKey], Counter[CardKey]]
) -> None:
    """Main + side per card equals the text export's count; the side is exact."""
    main, side = deck1_split_counts
    assert main + side == parse_cards(deck1_text)
    assert sum(main.values()) == 70
    assert +side == Counter(
        {
            CardKey("Astral Etchings", Pitch.RED): 2,
            CardKey("Enigma Chimera", Pitch.BLUE): 3,
            CardKey("Shimmering Mirage", Pitch.BLUE): 3,
            CardKey("Phantasmal Footsteps"): 1,
            CardKey("Crown of Reflection"): 1,
        }
    )


def test_deck2_text_counts(deck2_text: str) -> None:
    """Deck 2 has 80 cards, including the Demi-Hero and two Mandible Claws."""
    counts = parse_cards(deck2_text)
    assert sum(counts.values()) == 80
    assert counts[CardKey("Levia, Redeemed", Pitch.WHITE)] == 1
    assert counts[CardKey("Mandible Claw", Pitch.WHITE)] == 2


@pytest.mark.slow
def test_every_fixture_card_resolves(
    deck1_text: str,
    deck2_text: str,
    sage_text: str,
    deck1_split_counts: tuple[Counter[CardKey], Counter[CardKey]],
) -> None:
    """Every card and hero of the fixtures is in the pinned card database."""
    version = (DEFAULT_DATA_DIR / "VERSION").read_text(encoding="utf-8").strip()
    if not (DEFAULT_DATA_DIR / version / "card.json").is_file():
        pytest.skip("pinned card.json not downloaded (scripts/fetch_cards.py)")
    db = CardDatabase.load(version)
    main, side = deck1_split_counts
    keys = set(parse_cards(deck1_text)) | set(parse_cards(deck2_text))
    keys |= set(parse_cards(sage_text))
    keys |= set(main) | set(side)
    for text in (deck1_text, deck2_text, sage_text):
        heroes = re.findall(r"^Hero: (.+)$", text, re.MULTILINE)
        assert len(heroes) == 1
        keys.add(CardKey(heroes[0], Pitch.WHITE))
    assert {
        CardKey("Zyggy Starlight"),
        CardKey("Levia, Shadowborn Abomination"),
    } <= keys
    missing = sorted(key for key in keys if key not in db)
    assert not missing
