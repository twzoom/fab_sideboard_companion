"""Tests for the import facade (parse, then build)."""

from collections import Counter
from typing import TYPE_CHECKING, Any

import pytest

from fab_sideboard_companion import importers
from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Format, Pitch
from fab_sideboard_companion.importers import (
    ImportFailedError,
    InputKind,
    build_deck,
    input_kind,
    parse_exports,
    parse_inputs,
)
from fab_sideboard_companion.importers.fabrary import name_images
from fab_sideboard_companion.importers.fabrary.pdf import (
    FabraryPdfExport,
    PdfCardLine,
    SheetColumn,
)

if TYPE_CHECKING:
    from pathlib import Path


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
    error = ImportFailedError("Export again.", ("line 3: x",))
    assert str(error) == error.reason == "Export again."
    assert error.problems == ("line 3: x",)


def test_input_kind_by_content() -> None:
    assert input_kind(b"%PDF-1.7 ...") is InputKind.PDF
    assert input_kind("%PDF-1.7") is InputKind.PDF
    assert input_kind(TEXT) is InputKind.TEXT
    assert input_kind(TEXT.encode()) is InputKind.TEXT
    assert input_kind(b"") is InputKind.TEXT


@pytest.mark.parametrize("prefix", [b"\xef\xbb\xbf", b"  \r\n", b"\xff\xfe", b""])
def test_input_kind_ignores_bom_and_whitespace(prefix: bytes) -> None:
    assert input_kind(prefix + b"%PDF-1.7") is InputKind.PDF
    assert input_kind(prefix.decode("latin-1") + "%PDF-1.7") is InputKind.PDF


def test_input_kind_scans_first_kilobyte() -> None:
    assert input_kind(b"junk" * 100 + b"%PDF-1.4") is InputKind.PDF
    assert input_kind(b"x" * 2000 + b"%PDF-1.4") is InputKind.TEXT


def test_nothing_given_fails(card_db: CardDatabase) -> None:
    with pytest.raises(ImportFailedError, match="Nothing to import"):
        parse_exports(card_db)


def test_text_only(card_db: CardDatabase) -> None:
    parsed = parse_exports(card_db, text=TEXT)
    assert parsed.pdf is None
    assert (parsed.hero, parsed.deck_link) == ("Dorinthea Ironsong", LINK)
    assert (parsed.hero_key, parsed.stated_format) == (DORINTHEA, Format.CC)
    deck = build_deck(card_db, parsed)
    assert deck.name == "Test deck"
    assert not deck.decklist.sideboard


def test_text_bytes_and_bom(card_db: CardDatabase) -> None:
    parsed = parse_exports(card_db, text=b"\xef\xbb\xbf" + TEXT.encode())
    assert parsed.hero == "Dorinthea Ironsong"


def test_keep_split_needs_previous(card_db: CardDatabase) -> None:
    parsed = parse_exports(card_db, text=TEXT)
    with pytest.raises(ValueError, match="keep_split needs the previous"):
        build_deck(card_db, parsed, keep_split=True)
    previous = DeckList(DORINTHEA, card_db, side_cards={SINK: 1})
    kept = build_deck(card_db, parsed, previous, keep_split=True)
    assert kept.decklist == build_deck(card_db, parsed, previous).decklist
    assert kept.decklist.side_cards == Counter({SINK: 1})


def test_text_without_link_has_none(card_db: CardDatabase) -> None:
    text = TEXT.rsplit("See the full deck", 1)[0]
    assert parse_exports(card_db, text=text).deck_link is None


def test_text_errors_keep_lines(card_db: CardDatabase) -> None:
    with pytest.raises(ImportFailedError) as raised:
        parse_exports(card_db, text=TEXT.replace("3x Sink", "three Sink"))
    assert any(p.startswith("line ") for p in raised.value.problems)
    assert "Copy the card list again" in str(raised.value)


def test_check_cards_runs(card_db: CardDatabase) -> None:
    text = TEXT.replace("Parry Blade", "Not A Real Card")
    with pytest.raises(ImportFailedError) as raised:
        parse_exports(card_db, text=text)
    (problem,) = raised.value.problems
    assert problem.startswith("line 7:")
    assert "Not A Real Card" in problem


@pytest.mark.parametrize(
    ("hero", "expected", "options"),
    [
        ("Dorinthea Ironsong", None, (Format.CC, Format.LL)),
        ("Kayo, Armed and Dangerous", Format.LL, ()),
        ("Twin Hero", None, tuple(Format)),  # legal in no format
    ],
)
def test_pdf_only_format_and_options(
    card_db: CardDatabase,
    monkeypatch: pytest.MonkeyPatch,
    hero: str,
    expected: Format | None,
    options: tuple[Format, ...],
) -> None:
    cards = {card.key: card for card in card_db}
    twin = CardKey("Twin Hero")
    cards[twin] = card_db.get(DORINTHEA).model_copy(
        update={"key": twin, "legality": dict.fromkeys(Format, False)}
    )
    database = CardDatabase(cards)
    line = PdfCardLine(
        name="Sink Below",
        count=3,
        column=SheetColumn.WHITE_OR_RED,
        page=1,
        line=1,
    )
    export = FabraryPdfExport(hero=hero, lines=(line,), matchups=())
    monkeypatch.setattr(importers, "parse_pdf_export", lambda _data: export)
    parsed = parse_exports(database, pdf=b"%PDF-1.7")
    assert (parsed.format, parsed.format_options) == (expected, options)
    assert parsed.stated_format is None
    assert build_deck(database, parsed).format is expected
    assert build_deck(database, parsed, fmt=Format.CC).format is Format.CC


def test_text_states_the_format(card_db: CardDatabase) -> None:
    parsed = parse_exports(card_db, text=TEXT)
    assert (parsed.format, parsed.format_options) == (Format.CC, ())
    assert build_deck(card_db, parsed, fmt=Format.LL).format is Format.CC


@pytest.mark.parametrize(
    ("inputs", "message"),
    [
        pytest.param({"text": b"%PDF-1.7"}, "holds a PDF", id="pdf-in-text-slot"),
        pytest.param(
            {"pdf": TEXT.encode()}, "not a PDF file", id="non-pdf-in-pdf-slot"
        ),
        pytest.param(
            {"pdf": b"%PDF-1.7 broken"},
            "Print the registration sheet again",
            id="damaged-pdf",
        ),
        pytest.param({"pdf": "%PDF-1.7"}, "pasted as text", id="pdf-given-as-str"),
    ],
)
def test_unusable_input_fails(
    card_db: CardDatabase, inputs: dict[str, Any], message: str
) -> None:
    with pytest.raises(ImportFailedError, match=message):
        parse_exports(card_db, **inputs)


def test_missing_pdf_file_fails(card_db: CardDatabase, tmp_path: Path) -> None:
    with pytest.raises(ImportFailedError, match="can't be read") as failure:
        parse_exports(card_db, pdf=tmp_path / "missing.pdf")
    assert str(tmp_path) not in str(failure.value)


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-be"])
def test_utf16_text_is_decoded(card_db: CardDatabase, encoding: str) -> None:
    data = TEXT.encode(encoding)
    if encoding == "utf-16-be":
        data = b"\xfe\xff" + data
    assert parse_exports(card_db, text=data).hero == "Dorinthea Ironsong"


def test_text_with_nul_is_rejected(card_db: CardDatabase) -> None:
    with pytest.raises(ImportFailedError, match="save the text as UTF-8"):
        parse_exports(card_db, text=TEXT.replace("Test", "T\x00est"))


@pytest.mark.parametrize("empty", ["", "  \n ", b"", b"\xef\xbb\xbf \n"])
def test_empty_text_fails(card_db: CardDatabase, empty: str | bytes) -> None:
    with pytest.raises(ImportFailedError, match="card list txt is empty"):
        parse_exports(card_db, text=empty)


@pytest.mark.parametrize("blank", ["", "  \n", b"", b" \r\n"])
def test_parse_inputs_skips_blank_inputs(
    card_db: CardDatabase, blank: str | bytes
) -> None:
    assert parse_inputs(card_db, blank, TEXT).text is not None
    with pytest.raises(ImportFailedError, match="Nothing to import"):
        parse_inputs(card_db, blank)


def test_parse_inputs_rejects_two_of_a_kind(card_db: CardDatabase) -> None:
    with pytest.raises(ImportFailedError, match="at most one"):
        parse_inputs(card_db, TEXT, TEXT)
    with pytest.raises(ImportFailedError, match="pasted as text"):
        parse_inputs(card_db, "%PDF-1.7")


def test_parse_inputs_single_text(card_db: CardDatabase) -> None:
    assert parse_inputs(card_db, TEXT).text is not None


def test_pdf_file_name_needs_a_pdf(card_db: CardDatabase) -> None:
    """A file name given with a card list txt alone names nothing."""
    name = "Test Deck deck list.pdf"
    assert parse_exports(card_db, text=TEXT, pdf_file_name=name).pdf_deck_name is None
    assert parse_inputs(card_db, TEXT, pdf_file_name=name).pdf_deck_name is None
    assert parse_inputs(card_db, TEXT).pdf_deck_name is None


def test_pdf_file_name_names_the_deck(
    monkeypatch: pytest.MonkeyPatch, card_db: CardDatabase
) -> None:
    """The PDF's file name gives the deck name, alone or with the card list txt."""
    lines = (
        PdfCardLine(
            name="Talishar, the Lost Prince",
            count=1,
            column=SheetColumn.EQUIPMENT,
            page=1,
            line=1,
        ),
        PdfCardLine(
            name="Parry Blade",
            count=1,
            column=SheetColumn.EQUIPMENT,
            page=1,
            line=2,
        ),
        PdfCardLine(
            name="Sink Below",
            count=3,
            column=SheetColumn.WHITE_OR_RED,
            page=1,
            line=3,
        ),
        PdfCardLine(
            name="Glistening Steelblade",
            count=2,
            column=SheetColumn.YELLOW,
            page=1,
            line=4,
        ),
    )
    export = FabraryPdfExport(hero=DORINTHEA.name, lines=lines, matchups=())
    monkeypatch.setattr(importers, "parse_pdf_export", lambda _data: export)
    pdf = b"%PDF-1.7"
    name = "Test Deck deck list.pdf"
    alone = parse_exports(card_db, pdf=pdf, pdf_file_name=name)
    both = parse_inputs(card_db, TEXT, pdf, pdf_file_name=name)
    assert alone.pdf_deck_name == both.pdf_deck_name == "Test Deck"
    assert both.text is not None
    unusable = parse_exports(card_db, pdf=pdf, pdf_file_name="deck list.pdf")
    assert unusable.pdf_deck_name is None
    assert parse_exports(card_db, pdf=pdf).pdf_deck_name is None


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
    assert text_only.hero_key == pdf_only.hero_key == CardKey("Zyggy Starlight")
    assert (text_only.stated_format, pdf_only.stated_format) == (Format.CC, None)
    assert both.stated_format is Format.CC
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
    assert parsed.pdf_deck_name is None


@pytest.mark.slow
def test_dot_style_pdf_imports(
    pdf_card_db: CardDatabase,
    cindra_dots_pdf_path: Path,
    cindra_pdf_path: Path,
    cindra_text: str,
) -> None:
    """A PDF with pitch dots imports alone or with the card list txt."""
    alone = parse_inputs(pdf_card_db, cindra_dots_pdf_path.read_bytes())
    both = parse_inputs(pdf_card_db, cindra_text, cindra_dots_pdf_path.read_bytes())
    words = parse_exports(pdf_card_db, pdf=cindra_pdf_path)
    assert alone.hero_key == CardKey("Cindra, Dracai of Retribution")
    deck = build_deck(pdf_card_db, alone)
    assert deck.decklist == build_deck(pdf_card_db, words).decklist
    assert build_deck(pdf_card_db, both).decklist == deck.decklist
    assert deck.decklist.sideboard[CardKey("Breaking Point", Pitch.RED)] == 3


@pytest.mark.slow
def test_pdf_ignores_previous(
    pinned_card_db: CardDatabase, deck1_text: str, deck1_pdf_path: Path
) -> None:
    both = parse_exports(pinned_card_db, text=deck1_text, pdf=deck1_pdf_path)
    inferred = build_deck(pinned_card_db, both).decklist
    assert inferred.sideboard
    key = next(k for k in inferred.main if k not in inferred.sideboard)
    previous = DeckList(inferred.hero, pinned_card_db, side_cards={key: 1})
    deck = build_deck(pinned_card_db, both, previous)
    assert deck.decklist.sideboard == inferred.sideboard
    assert deck.decklist.sideboard != previous.sideboard
    assert not deck.split_notes
    kept = build_deck(pinned_card_db, both, previous, keep_split=True)
    assert kept.decklist.sideboard == previous.sideboard
    assert kept.decklist.decklist_total == inferred.decklist_total


@pytest.mark.slow
def test_mismatched_exports_stop(
    pinned_card_db: CardDatabase, deck1_text: str, sage_pdf_path: Path
) -> None:
    with pytest.raises(ImportFailedError) as raised:
        parse_exports(pinned_card_db, text=deck1_text, pdf=sage_pdf_path)
    assert raised.value.problems
    assert any(p.startswith("hero:") for p in raised.value.problems)
    assert "print the registration sheet again" in str(raised.value)


@pytest.mark.slow
def test_unknown_card_fails(
    db_without_soul: CardDatabase, soul_text: str, soul_pdf_path: Path
) -> None:
    with pytest.raises(ImportFailedError) as text_failure:
        parse_exports(db_without_soul, text=soul_text)
    assert any("Soul of Existence" in p for p in text_failure.value.problems)
    assert all(p.startswith("line ") for p in text_failure.value.problems)
    with pytest.raises(ImportFailedError) as pdf_failure:
        parse_exports(db_without_soul, pdf=soul_pdf_path)
    assert any("Soul of Existence" in p for p in pdf_failure.value.problems)
    assert any(p.startswith("page ") for p in pdf_failure.value.problems)
    assert str(pdf_failure.value).startswith(
        "The decklist registration pdf can't be imported"
    )
    assert "Wait for updated card data" in str(pdf_failure.value)
    assert "fix the lines" not in str(pdf_failure.value)


@pytest.mark.slow
def test_both_exports_errors_reported_together(
    db_without_soul: CardDatabase, soul_text: str
) -> None:
    with pytest.raises(ImportFailedError) as failure:
        parse_exports(db_without_soul, text=soul_text, pdf=b"%PDF-1.4 broken")
    assert "card list txt" in str(failure.value)
    assert "decklist registration pdf" in str(failure.value)


NAME_IMAGES_TEXT = """Name: Image names
Hero: Cindra, Dracai of Retribution
Format: Classic Constructed

Arena cards
1x Twelve Petal Kāṣāya
1x Mask of Momentum

Deck cards
3x Snatch (red)
1x Riches of Trōpal-Dhani (yellow)
"""
"""The card list txt matching ``name_images.pdf``."""
RICHES = CardKey("Riches of Trōpal-Dhani", Pitch.YELLOW)
KASAYA = CardKey("Twelve Petal Kāṣāya")


@pytest.mark.slow
def test_name_images_resolved_by_ocr(
    pdf_card_db: CardDatabase, name_images_pdf_path: Path
) -> None:
    """A decklist registration pdf alone imports: OCR reads the names its font can't print."""
    data = name_images_pdf_path.read_bytes()
    alone = build_deck(pdf_card_db, parse_inputs(pdf_card_db, data))
    both = build_deck(pdf_card_db, parse_inputs(pdf_card_db, data, NAME_IMAGES_TEXT))
    assert alone.decklist == both.decklist
    cards = alone.decklist.main + alone.decklist.default_loadout
    assert (cards[RICHES], cards[KASAYA]) == (1, 1)
    assert alone.decklist.decklist_total == 6


@pytest.mark.slow
def test_made_up_name_image_fails(
    pdf_card_db: CardDatabase, name_image_unknown_pdf_path: Path
) -> None:
    """A name that matches no card is never guessed, with or without text."""
    data = name_image_unknown_pdf_path.read_bytes()
    with pytest.raises(ImportFailedError) as alone:
        parse_inputs(pdf_card_db, data)
    (problem,) = alone.value.problems
    assert problem.startswith(
        "page 1, line 8: the card name in the yellow column is printed as an "
        "image that reads '"
    )
    assert "which matches no known card (a card newer than the card data?)" in (problem)
    assert (
        "import the card list txt together with the decklist registration pdf"
        in problem
    )
    with pytest.raises(ImportFailedError) as both:
        parse_inputs(pdf_card_db, data, NAME_IMAGES_TEXT)
    assert (
        "Riches of Trōpal-Dhani (yellow): decklist registration pdf 0, card list txt 1"
        in (both.value.problems)
    )


@pytest.mark.slow
def test_name_images_without_ocr_model(
    pdf_card_db: CardDatabase,
    name_images_pdf_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """No usable model: a decklist registration pdf alone fails safely; with the card list txt it works."""
    monkeypatch.setattr(name_images, "OCR_DIR", tmp_path)
    data = name_images_pdf_path.read_bytes()
    with pytest.raises(ImportFailedError) as alone:
        parse_inputs(pdf_card_db, data)
    assert len(alone.value.problems) == 2
    for problem in alone.value.problems:
        assert "is printed as an image that can't be read (the text recognition " in (
            problem
        )
    parsed = parse_inputs(pdf_card_db, data, NAME_IMAGES_TEXT)
    deck = build_deck(pdf_card_db, parsed)
    assert (deck.decklist.main + deck.decklist.default_loadout)[RICHES] == 1
