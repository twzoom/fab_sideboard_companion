"""Shared test factories and card data helpers."""

import datetime as dt
import os
from pathlib import Path
from typing import NoReturn

import pytest

from fab_sideboard_companion.cards.database import (
    CARD_FILE,
    DEFAULT_DATA_DIR,
    CardDataMissingError,
    installed_version,
)
from fab_sideboard_companion.cards.schema import load_raw_cards
from fab_sideboard_companion.domain.cards import Card, CardKey
from fab_sideboard_companion.domain.enums import Format, Pitch

RELEASED = dt.date(2019, 10, 11)
"""The default release date of ``make_card`` cards (Welcome to Rathe): released."""


def make_card(
    name: str = "Test Card", pitch: Pitch = Pitch.RED, /, **overrides: object
) -> Card:
    """Build a Card with neutral defaults; ``overrides`` replace single fields.

    The card is released (``RELEASED``); pass ``release_date=None`` for a card
    whose release date is unknown (it counts as unreleased).
    """
    fields: dict[str, object] = {
        "key": CardKey(name, pitch),
        "cost": None,
        "power": None,
        "defense": None,
        "types": frozenset(),
        "keywords": frozenset(),
        "classes": frozenset(),
        "talents": frozenset(),
        "hybrid_supertypes": (),
        "essence": frozenset(),
        "named_heroes": frozenset(),
        "legendary": False,
        "equip_zone": None,
        "hand_use": None,
        "back_face_types": frozenset(),
        "is_back_face": False,
        "living_legend": False,
        "legality": {Format.CC: True},
        "banned": {},
        "release_date": RELEASED,
    }
    return Card.model_validate(fields | overrides)


SAMPLE_CARDS_CSV = Path(__file__).parent / "fixtures" / "cards_sample.csv"
"""Real English rows of the card vault CSV (the ``card_db`` fixture's cards)."""


REQUIRE_CARD_DATA = "FAB_REQUIRE_CARD_DATA"
"""Set to ``1`` to fail, not skip, tests that need the downloaded data (local)."""


def no_card_data() -> NoReturn:
    """Skip a test that needs the downloaded card data, or fail it on request.

    CI has no card data (fabtcg.com refuses its runners; owner 2026-11-17), so
    the real-data tests skip there and run only locally. Locally,
    ``FAB_REQUIRE_CARD_DATA=1`` makes a missing download an error, so the
    full-suite run before a task's final commit can't pass by skipping them.
    """
    msg = "card data not downloaded (scripts/fetch_cards.py)"
    if os.environ.get(REQUIRE_CARD_DATA) == "1":
        pytest.fail(f"{msg}; {REQUIRE_CARD_DATA}=1 requires it")
    pytest.skip(msg)


def downloaded_card_csv() -> Path | None:
    """Return the downloaded card data CSV, or None when it isn't downloaded."""
    try:
        version = installed_version()
    except CardDataMissingError:
        return None
    path = DEFAULT_DATA_DIR / version / CARD_FILE
    return path if path.is_file() else None


def hero_texts(path: Path) -> dict[str, str]:
    """Map hero names (fronts and back faces) to their text, without bold marks."""
    texts: dict[str, str] = {}
    for raw in load_raw_cards(path):
        for face in (raw.front, raw.back):
            if face is not None and "Hero" in face.typebox.split():
                texts.setdefault(face.name, face.textbox.replace("**", ""))
    return texts
