"""Fixtures for the Fabrary export samples in ``tests/fixtures/fabrary``."""

import json
from pathlib import Path

import pytest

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
def deck2_text_path() -> Path:
    """Return the path of Deck 2's text export (Levia, no matchups)."""
    return FABRARY_DIR / "deck2.txt"


@pytest.fixture(scope="session")
def deck2_text(deck2_text_path: Path) -> str:
    """Return Deck 2's text export (its name line ends in an emoji)."""
    return deck2_text_path.read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def deck1_split_path() -> Path:
    """Return the path of Deck 1's true main/side counts."""
    return FABRARY_DIR / "deck1_split.json"


@pytest.fixture(scope="session")
def deck1_split(deck1_split_path: Path) -> list[dict[str, str | int]]:
    """Return Deck 1's true split: dicts with name, pitch (0 = none), main, side."""
    data = json.loads(deck1_split_path.read_text(encoding="utf-8"))
    return data["cards"]
