"""Tests for the import facade (parse, then build)."""

from collections import Counter
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.importers import (
    ImportFailed,
    ImportFailedError,
    InputKind,
    build_deck,
    input_kind,
    parse_exports,
    parse_inputs,
)

if TYPE_CHECKING:
    from pathlib import Path

    from fab_sideboard_companion.cards.database import CardDatabase

LINK = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
DORINTHEA = CardKey("Dorinthea Ironsong")
SINK = CardKey("Sink Below", Pitch.RED)

TEXT = f"""Name: Test deck
Hero: Dorinthea Ironsong
Format: Classic Constructed

Arena cards
1x Talishar, the Lost Prince
1x Parry Blade

Deck cards
3x Sink Below (red)
2x Glistening Steelblade (yellow)

See the full deck @ https://fabrary.net/decks/{LINK}
"""
"""A small CC deck of sample cards."""


def test_import_failed_message() -> None:
    error = ImportFailed("Export again.", ("line 3: x",))
    assert ImportFailed is ImportFailedError
    assert str(error) == error.reason == "Export again."
    assert error.problems == ("line 3: x",)


def test_input_kind_by_content() -> None:
    assert input_kind(b"%PDF-1.7 ...") is InputKind.PDF
    assert input_kind("%PDF-1.7") is InputKind.PDF
    assert input_kind(TEXT) is InputKind.TEXT
    assert input_kind(TEXT.encode()) is InputKind.TEXT
    assert input_kind(b"") is InputKind.TEXT


def test_nothing_given_fails(card_db: CardDatabase) -> None:
    with pytest.raises(ImportFailedError, match="Nothing to import"):
        parse_exports(card_db)


def test_text_only(card_db: CardDatabase) -> None:
    parsed = parse_exports(card_db, text=TEXT)
    assert parsed.pdf is None
    assert (parsed.hero, parsed.deck_link) == ("Dorinthea Ironsong", LINK)
    deck = build_deck(card_db, parsed)
    assert deck.name == "Test deck"
    assert not deck.decklist.sideboard


def test_text_bytes_and_bom(card_db: CardDatabase) -> None:
    parsed = parse_exports(card_db, text=b"\xef\xbb\xbf" + TEXT.encode())
    assert parsed.hero == "Dorinthea Ironsong"


def test_text_without_link_has_none(card_db: CardDatabase) -> None:
    text = TEXT.rsplit("See the full deck", 1)[0]
    assert parse_exports(card_db, text=text).deck_link is None


def test_text_errors_keep_lines(card_db: CardDatabase) -> None:
    with pytest.raises(ImportFailedError) as raised:
        parse_exports(card_db, text=TEXT.replace("3x Sink", "three Sink"))
    assert any(p.startswith("line ") for p in raised.value.problems)
    assert "Copy the text export again" in str(raised.value)


def test_check_cards_runs(card_db: CardDatabase) -> None:
    text = TEXT.replace("Parry Blade", "Not A Real Card")
    with pytest.raises(ImportFailedError) as raised:
        parse_exports(card_db, text=text)
    (problem,) = raised.value.problems
    assert problem.startswith("line 7:")
    assert "Not A Real Card" in problem


def test_pdf_in_text_slot_fails(card_db: CardDatabase) -> None:
    with pytest.raises(ImportFailedError, match="holds a PDF"):
        parse_exports(card_db, text=b"%PDF-1.7")


def test_non_pdf_in_pdf_slot_fails(card_db: CardDatabase) -> None:
    with pytest.raises(ImportFailedError, match="not a PDF file"):
        parse_exports(card_db, pdf=TEXT.encode())


def test_damaged_pdf_fails(card_db: CardDatabase) -> None:
    with pytest.raises(ImportFailedError, match="Export the PDF again"):
        parse_exports(card_db, pdf=b"%PDF-1.7 broken")


def test_missing_pdf_file_fails(card_db: CardDatabase, tmp_path: Path) -> None:
    with pytest.raises(ImportFailedError, match="can't be read"):
        parse_exports(card_db, pdf=tmp_path / "missing.pdf")


def test_parse_inputs_rejects_two_of_a_kind(card_db: CardDatabase) -> None:
    with pytest.raises(ImportFailedError, match="at most one"):
        parse_inputs(card_db, TEXT, TEXT)
    with pytest.raises(ImportFailedError, match="pasted as text"):
        parse_inputs(card_db, "%PDF-1.7")


def test_parse_inputs_single_text(card_db: CardDatabase) -> None:
    assert parse_inputs(card_db, TEXT).text is not None


def test_previous_carries_split_for_text_only(card_db: CardDatabase) -> None:
    previous = DeckList(DORINTHEA, card_db, side_cards={SINK: 3})
    deck = build_deck(card_db, parse_exports(card_db, text=TEXT), previous)
    assert deck.decklist.side_cards == Counter({SINK: 3})
    assert not deck.decklist.main[SINK]


# --- Fixtures on the pinned card data (slow) --------------------------------------


@pytest.mark.slow
def test_text_only_pdf_only_and_both(
    pinned_card_db: CardDatabase, deck1_text: str, deck1_pdf_path: Path
) -> None:
    text_only = parse_exports(pinned_card_db, text=deck1_text)
    pdf_only = parse_exports(pinned_card_db, pdf=deck1_pdf_path)
    both = parse_exports(
        pinned_card_db, text=deck1_text, pdf=deck1_pdf_path.read_bytes()
    )
    assert text_only.pdf is None
    assert text_only.deck_link == both.deck_link
    assert text_only.deck_link is not None
    assert (pdf_only.text, pdf_only.deck_link) == (None, None)
    assert text_only.hero == pdf_only.hero == both.hero == "Zyggy Starlight"
    assert both.text is not None
    assert both.pdf is not None
    assert not build_deck(pinned_card_db, text_only).decklist.sideboard
    with_pdf = build_deck(pinned_card_db, both)
    assert with_pdf.decklist.sideboard
    assert build_deck(pinned_card_db, pdf_only).decklist == with_pdf.decklist


@pytest.mark.slow
def test_parse_inputs_detects_by_content(
    pinned_card_db: CardDatabase, deck1_text: str, deck1_pdf_path: Path
) -> None:
    parsed = parse_inputs(pinned_card_db, deck1_pdf_path.read_bytes(), deck1_text)
    assert parsed.text is not None
    assert parsed.pdf is not None


@pytest.mark.slow
def test_pdf_ignores_previous(
    pinned_card_db: CardDatabase, deck1_text: str, deck1_pdf_path: Path
) -> None:
    both = parse_exports(pinned_card_db, text=deck1_text, pdf=deck1_pdf_path)
    previous = DeckList(CardKey("Zyggy Starlight"), pinned_card_db)
    assert build_deck(pinned_card_db, both, previous) == build_deck(
        pinned_card_db, both
    )


@pytest.mark.slow
def test_mismatched_exports_stop(
    pinned_card_db: CardDatabase, deck1_text: str, sage_pdf_path: Path
) -> None:
    with pytest.raises(ImportFailedError) as raised:
        parse_exports(pinned_card_db, text=deck1_text, pdf=sage_pdf_path)
    assert raised.value.problems
    assert any(p.startswith("hero:") for p in raised.value.problems)
    assert "Export both again" in str(raised.value)


@pytest.mark.slow
def test_unknown_card_fails(
    pinned_card_db: CardDatabase, soul_text: str, soul_pdf_path: Path
) -> None:
    with pytest.raises(ImportFailedError) as text_failure:
        parse_exports(pinned_card_db, text=soul_text)
    assert any("Soul of Existence" in p for p in text_failure.value.problems)
    assert all(p.startswith("line ") for p in text_failure.value.problems)
    parsed = parse_exports(pinned_card_db, pdf=soul_pdf_path)
    with pytest.raises(ImportFailedError) as build_failure:
        build_deck(pinned_card_db, parsed)
    assert any("Soul of Existence" in p for p in build_failure.value.problems)
    assert any(p.startswith("page ") for p in build_failure.value.problems)
