"""Tests for the unreviewed terms of the card data (``cards/review.py``)."""

import csv
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.cards.review import (
    UnreviewedTerms,
    find_unreviewed,
    format_report,
)
from fab_sideboard_companion.cards.schema import load_raw_cards
from fab_sideboard_companion.domain.enums import Format
from fab_sideboard_companion.engine.tags import inferred_tags
from tests.conftest import SAMPLE_CARDS, SAMPLE_LEGALITY

if TYPE_CHECKING:
    from pathlib import Path

CARD = "A Drop in the Ocean"


def _csv_with_new_terms(path: Path) -> Path:
    """Copy the sample CSV, giving one card a new type word, bold term and rarity."""
    with SAMPLE_CARDS.open(encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        fields = reader.fieldnames or []
        rows = list(reader)
    for row in rows:
        if row["face_1_name"] == CARD:
            row["rarity"] = "zzz-rarity"
            for column in ("face_1_true_typebox", "face_1_typebox"):
                row[column] += " Zorkword"
            for column in ("face_1_true_textbox", "face_1_rules_text"):
                row[column] += "{br}**Frobnicate** a card."
    with path.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return path


def test_unknown_terms_classified_and_listed(tmp_path: Path) -> None:
    path = _csv_with_new_terms(tmp_path / "cards.csv")
    database = CardDatabase.from_path(path, SAMPLE_LEGALITY)
    card = next(card for card in database if card.key.name == CARD)
    tags = inferred_tags(card)
    assert "kw:frobnicate" in tags
    assert "type:zorkword" in tags
    assert card.legality[Format.SAGE]
    terms = find_unreviewed(load_raw_cards(path), database)
    assert terms.keywords == {"frobnicate": (CARD,)}
    assert terms.type_words == {"zorkword": (CARD,)}
    assert terms.rarities == {"zzz-rarity": (CARD,)}


def test_sample_data_has_nothing_unreviewed(card_db: CardDatabase) -> None:
    terms = find_unreviewed(load_raw_cards(SAMPLE_CARDS), card_db)
    assert not terms
    assert format_report(terms) == ""


def test_format_report() -> None:
    names = tuple(f"Card {n}" for n in range(1, 8))
    terms = UnreviewedTerms(keywords={"frobnicate": names}, rarities={"x": ("Y",)})
    full = format_report(terms)
    assert "frobnicate: Card 1, Card 2, Card 3, Card 4, Card 5, Card 6, Card 7" in full
    assert "Unreviewed rarities" in full
    assert "type words" not in full
    capped = format_report(terms, limit=5)
    assert "Card 5 and 2 more" in capped
    assert "Card 6" not in capped
    assert "  x: Y\n" in capped
