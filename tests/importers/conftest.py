"""Fixtures for the Fabrary export samples in ``tests/fixtures/fabrary``."""

import json
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.importers.fabrary.pdf import (
    FabraryPdfExport,
    parse_pdf_export,
)
from tests.factories import cc_legal_heroes

if TYPE_CHECKING:
    from collections.abc import Callable

type PdfExport = Callable[[Path], FabraryPdfExport]

FABRARY_DIR = Path(__file__).parents[1] / "fixtures" / "fabrary"


@pytest.fixture(scope="session")
def pdf_export() -> PdfExport:
    """Return a parser of the fixture PDFs that reads each file once per session.

    A parsed export is a frozen model of tuples, so tests share it read-only.
    The tests of the read paths themselves (path, bytes, file) call
    ``parse_pdf_export`` directly.
    """
    parsed: dict[Path, FabraryPdfExport] = {}

    def parse(path: Path) -> FabraryPdfExport:
        if path not in parsed:
            parsed[path] = parse_pdf_export(path)
        return parsed[path]

    return parse


@pytest.fixture(scope="session")
def scoring_db(card_db: CardDatabase) -> CardDatabase:
    """Return the sample cards with a version, and with heroes to plan against.

    A scoring set needs a version. Dorinthea, Gravy Bones, Kano (a Wizard) and
    Emperor (Royal) are CC legal.
    """
    legal = cc_legal_heroes(
        card_db,
        "Dorinthea Ironsong",
        "Gravy Bones, Shipwrecked Looter",
        "Kano",
        "Emperor, Dracai of Aesir",
    )
    return CardDatabase(
        {card.key: card for card in legal}, version="vault-2026-01-02-0123abcd"
    )


@pytest.fixture(scope="session")
def fabrary_dir() -> Path:
    """Return the folder holding the Fabrary export fixtures."""
    return FABRARY_DIR


@pytest.fixture(scope="session")
def deck1_text_path() -> Path:
    """Return the path of Deck 1's card list txt (Zyggy Starlight, CC)."""
    return FABRARY_DIR / "deck1.txt"


@pytest.fixture(scope="session")
def deck1_text(deck1_text_path: Path) -> str:
    """Return Deck 1's card list txt."""
    return deck1_text_path.read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def deck1_pdf_path() -> Path:
    """Return the path of Deck 1's redacted decklist registration pdf (22 matchups)."""
    return FABRARY_DIR / "deck1.pdf"


@pytest.fixture(scope="session")
def sage_pdf_path() -> Path:
    """Return the path of the Silver Age deck's redacted decklist registration pdf (4 matchups)."""
    return FABRARY_DIR / "sage.pdf"


@pytest.fixture(scope="session")
def cindra_pdf_path() -> Path:
    """Return the path of the Cindra decklist registration pdf (decklist overflows to page 2)."""
    return FABRARY_DIR / "cindra_overflow.pdf"


@pytest.fixture(scope="session")
def cindra_dots_pdf_path() -> Path:
    """Return the Cindra PDF with pitch dots instead of color words.

    Pages 1-2 are ``cindra_overflow.pdf``'s; page 3 (the matchups) is the same
    deck's export with Fabrary's pitch-dots option, so it parses the same.
    """
    return FABRARY_DIR / "cindra_dots.pdf"


@pytest.fixture(scope="session")
def name_images_pdf_path() -> Path:
    """Return a synthetic sheet whose names Riches and Kāṣāya are images.

    The yellow "Riches of Trōpal-Dhani" image is the real one from an owner's
    export (only that image); the equipment "Twelve Petal Kāṣāya" is rendered.
    Hero Cindra, 6 cards, no matchups (``docs/fabrary.md``).
    """
    return FABRARY_DIR / "name_images.pdf"


@pytest.fixture(scope="session")
def name_image_unknown_pdf_path() -> Path:
    """Return ``name_images.pdf`` with a made-up yellow name image instead."""
    return FABRARY_DIR / "name_image_unknown.pdf"


@pytest.fixture(scope="session")
def cindra_text() -> str:
    """Return the Cindra deck's card list txt (80 cards, CC)."""
    return (FABRARY_DIR / "cindra_overflow.txt").read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def levia_pdf_path() -> Path:
    """Return the path of Deck 2's decklist registration pdf (Levia, Demi-Hero, no matchups)."""
    return FABRARY_DIR / "levia.pdf"


@pytest.fixture(scope="session")
def soul_pdf_path() -> Path:
    """Return the path of a Levia decklist registration pdf with the purple Soul of Existence."""
    return FABRARY_DIR / "soul_of_existence.pdf"


@pytest.fixture(scope="session")
def db_without_soul(pinned_card_db: CardDatabase) -> CardDatabase:
    """Return the downloaded card data without ``Soul of Existence``.

    It stands in for card data older than an export: the Soul of Existence
    exports then name a card that is not in it (a card from a newer set).
    """
    return CardDatabase(
        {
            card.key: card
            for card in pinned_card_db
            if card.key.name != "Soul of Existence"
        }
    )


@pytest.fixture(scope="session")
def soul_text() -> str:
    """Return the card list txt of the Soul of Existence deck (writes "(purple)")."""
    return (FABRARY_DIR / "soul_of_existence.txt").read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def deck2_text_path() -> Path:
    """Return the path of Deck 2's card list txt (Levia, no matchups)."""
    return FABRARY_DIR / "deck2.txt"


@pytest.fixture(scope="session")
def deck2_text(deck2_text_path: Path) -> str:
    """Return Deck 2's card list txt (its name line ends in an emoji)."""
    return deck2_text_path.read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def sage_text(fabrary_dir: Path) -> str:
    """Return the Silver Age card list txt (Fai, 55 cards, names with colons)."""
    return (fabrary_dir / "sage.txt").read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def deck1_split_path() -> Path:
    """Return the path of Deck 1's true main/side counts."""
    return FABRARY_DIR / "deck1_split.json"


@pytest.fixture
def deck1_split_counts(
    deck1_split_path: Path,
) -> tuple[Counter[CardKey], Counter[CardKey]]:
    """Return Deck 1's true (main, side) counts per card key (answer key for the split inference)."""
    data = json.loads(deck1_split_path.read_text(encoding="utf-8"))
    main: Counter[CardKey] = Counter()
    side: Counter[CardKey] = Counter()
    for row in data["cards"]:
        key = CardKey(str(row["name"]), Pitch(int(row["pitch"])))
        main[key] += int(row["main"])
        side[key] += int(row["side"])
    return main, side
