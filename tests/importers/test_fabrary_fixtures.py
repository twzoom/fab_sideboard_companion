"""Checks on the Fabrary export fixtures: privacy, card data and consistency."""

import re
from collections import Counter
from typing import TYPE_CHECKING

import pdfplumber
import pytest

from fab_sideboard_companion.cards.database import DEFAULT_DATA_DIR, CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch

if TYPE_CHECKING:
    from pathlib import Path

PLACEHOLDER_ID = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
CARD_LINE = re.compile(r"(?P<n>\d+)x (?P<name>.+?)(?: \((?P<color>red|yellow|blue)\))?")
COLORS = {"red": Pitch.RED, "yellow": Pitch.YELLOW, "blue": Pitch.BLUE}


def parse_cards(text: str) -> Counter[CardKey]:
    """Count the cards of a text export (minimal helper; the real parser is T16)."""
    counts: Counter[CardKey] = Counter()
    for line in text.splitlines():
        match = CARD_LINE.fullmatch(line)
        if match:
            pitch = COLORS.get(match["color"], Pitch.WHITE)
            counts[CardKey(match["name"], pitch)] += int(match["n"])
    return counts


def split_counts(
    split: list[dict[str, str | int]],
) -> tuple[Counter[CardKey], Counter[CardKey]]:
    """Return the (main + side totals, side) counters of the split answer key."""
    totals: Counter[CardKey] = Counter()
    side: Counter[CardKey] = Counter()
    for row in split:
        key = CardKey(str(row["name"]), Pitch(int(row["pitch"])))
        totals[key] += int(row["main"]) + int(row["side"])
        side[key] += int(row["side"])
    return totals, side


def test_pdf_personal_fields_are_blank(deck1_pdf_path: Path) -> None:
    """Full Name, GEM ID and Pronouns have no text after their labels."""
    with pdfplumber.open(deck1_pdf_path) as pdf:
        text = pdf.pages[0].extract_text()
    lines = text.splitlines()
    assert lines[0] == "DECK REGISTRATION SHEET"
    assert lines[1] == "Full Name GEM ID"
    assert lines[2] == "Pronouns Date"
    assert lines[3].endswith(" Event")


def test_pdf_metadata_holds_no_personal_data(deck1_pdf_path: Path) -> None:
    """Only the producer and creation date are set; no XMP packet."""
    with pdfplumber.open(deck1_pdf_path) as pdf:
        metadata = pdf.metadata
    assert set(metadata) <= {"Producer", "CreationDate"}
    assert metadata["Producer"].startswith("jsPDF")
    assert b"<x:xmpmeta" not in deck1_pdf_path.read_bytes()


def test_no_real_deck_links(fabrary_dir: Path) -> None:
    """Fixture files only link to the placeholder deck id."""
    pattern = re.compile(rb"fabrary\.net/decks/([0-9A-Za-z]+)")
    for path in sorted(fabrary_dir.iterdir()):
        for found in pattern.findall(path.read_bytes()):
            assert found == PLACEHOLDER_ID.encode(), path.name
    assert PLACEHOLDER_ID in (fabrary_dir / "deck1.txt").read_text(encoding="utf-8")


def test_split_totals_match_text_export(
    deck1_text: str, deck1_split: list[dict[str, str | int]]
) -> None:
    """Main + side per card equals the text export's merged count."""
    totals, side = split_counts(deck1_split)
    assert totals == parse_cards(deck1_text)
    assert sum(totals.values()) == 80
    assert sum(side.values()) == 10


@pytest.mark.slow
def test_every_fixture_card_resolves(
    deck1_text: str, deck2_text: str, deck1_split: list[dict[str, str | int]]
) -> None:
    """Every card of the fixtures is in the pinned card database."""
    version = (DEFAULT_DATA_DIR / "VERSION").read_text(encoding="utf-8").strip()
    if not (DEFAULT_DATA_DIR / version / "card.json").is_file():
        pytest.skip("pinned card.json not downloaded (scripts/fetch_cards.py)")
    db = CardDatabase.load(version)
    keys = set(parse_cards(deck1_text)) | set(parse_cards(deck2_text))
    keys |= set(split_counts(deck1_split)[0])
    assert keys
    missing = sorted(key for key in keys if key not in db)
    assert not missing
