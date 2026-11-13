"""Fixtures for the Fabrary export samples in ``tests/fixtures/fabrary``."""

import json
from collections import Counter
from pathlib import Path

import pytest

from fab_sideboard_companion.cards.database import DEFAULT_DATA_DIR, CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch

FABRARY_DIR = Path(__file__).parents[1] / "fixtures" / "fabrary"


@pytest.fixture(scope="session")
def fabrary_dir() -> Path:
    """Return the folder holding the Fabrary export fixtures."""
    return FABRARY_DIR


@pytest.fixture(scope="session")
def deck1_text_path() -> Path:
    """Return the path of Deck 1's text export (Zyggy Starlight, CC)."""
    return FABRARY_DIR / "deck1.txt"


@pytest.fixture(scope="session")
def deck1_text(deck1_text_path: Path) -> str:
    """Return Deck 1's text export."""
    return deck1_text_path.read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def deck1_pdf_path() -> Path:
    """Return the path of Deck 1's redacted PDF export (22 matchups)."""
    return FABRARY_DIR / "deck1.pdf"


@pytest.fixture(scope="session")
def sage_pdf_path() -> Path:
    """Return the path of the Silver Age deck's redacted PDF export (4 matchups)."""
    return FABRARY_DIR / "sage.pdf"


@pytest.fixture(scope="session")
def cindra_pdf_path() -> Path:
    """Return the path of the Cindra PDF export (decklist overflows to page 2)."""
    return FABRARY_DIR / "cindra_overflow.pdf"


@pytest.fixture(scope="session")
def cindra_text() -> str:
    """Return the Cindra deck's text export (80 cards, CC)."""
    return (FABRARY_DIR / "cindra_overflow.txt").read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def levia_pdf_path() -> Path:
    """Return the path of Deck 2's PDF export (Levia, Demi-Hero, no matchups)."""
    return FABRARY_DIR / "levia.pdf"


@pytest.fixture(scope="session")
def soul_pdf_path() -> Path:
    """Return the path of a Levia PDF export with the purple Soul of Existence."""
    return FABRARY_DIR / "soul_of_existence.pdf"


@pytest.fixture(scope="session")
def soul_text() -> str:
    """Return the text export of the Soul of Existence deck (writes "(purple)")."""
    return (FABRARY_DIR / "soul_of_existence.txt").read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def deck2_text_path() -> Path:
    """Return the path of Deck 2's text export (Levia, no matchups)."""
    return FABRARY_DIR / "deck2.txt"


@pytest.fixture(scope="session")
def deck2_text(deck2_text_path: Path) -> str:
    """Return Deck 2's text export (its name line ends in an emoji)."""
    return deck2_text_path.read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def sage_text(fabrary_dir: Path) -> str:
    """Return the Silver Age text export (Fai, 55 cards, names with colons)."""
    return (fabrary_dir / "sage.txt").read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def deck1_split_path() -> Path:
    """Return the path of Deck 1's true main/side counts."""
    return FABRARY_DIR / "deck1_split.json"


@pytest.fixture
def deck1_split_counts(
    deck1_split_path: Path,
) -> tuple[Counter[CardKey], Counter[CardKey]]:
    """Return Deck 1's true (main, side) counts per card key (answer key for T18)."""
    data = json.loads(deck1_split_path.read_text(encoding="utf-8"))
    main: Counter[CardKey] = Counter()
    side: Counter[CardKey] = Counter()
    for row in data["cards"]:
        key = CardKey(str(row["name"]), Pitch(int(row["pitch"])))
        main[key] += int(row["main"])
        side[key] += int(row["side"])
    return main, side


@pytest.fixture(scope="session")
def pinned_card_db() -> CardDatabase:
    """Return the pinned card database; skip when card.json isn't downloaded.

    Tests using it are marked slow, like every test on the pinned data.
    """
    version = (DEFAULT_DATA_DIR / "VERSION").read_text(encoding="utf-8").strip()
    if not (DEFAULT_DATA_DIR / version / "card.json").is_file():
        pytest.skip("pinned card.json not downloaded (scripts/fetch_cards.py)")
    return CardDatabase.load(version)
