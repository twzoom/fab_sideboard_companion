"""Tests for the Fabrary PDF export parser."""

import io
from collections import Counter
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import DEFAULT_DATA_DIR, CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch, TurnOrder
from fab_sideboard_companion.importers.fabrary.pdf import (
    ChangeAction,
    FabraryPdfError,
    FabraryPdfExport,
    PdfPage,
    PdfTurnOrder,
    PdfWord,
    SheetColumn,
    compare_decklists,
    parse_pdf_export,
    parse_pdf_pages,
    read_pdf_pages,
    split_sheet_name,
)
from fab_sideboard_companion.importers.fabrary.text import parse_text_export

if TYPE_CHECKING:
    from pathlib import Path

    from syrupy.assertion import SnapshotAssertion

WIDTH = 595.28
CHAR = 5.0
SPACE = 2.6
COUNT_GAP = 17.7
Row = tuple[float, list[tuple[float, str]]]

SECRETS = ("Jane Secretname", "98765432", "they/them", "2026-11-13", "Secret Open")
SHEET: list[Row] = [
    (32.0, [(28.3, "DECK REGISTRATION SHEET")]),
    (70.0, [(33.4, "Full Name"), (90.0, SECRETS[0]), (290.3, "GEM ID"), (330, SECRETS[1])]),
    (93.0, [(33.4, "Pronouns"), (90.0, SECRETS[2]), (290.3, "Date"), (330, SECRETS[3])]),
    (104.0, [(90.0, "a wrapped secret value")]),
    (116.0, [(33.4, "Hero"), (64.4, "Dorinthea Ironsong"), (290.3, "Event"), (330, SECRETS[4])]),
    (150.0, [(65.8, "Weapon / Equipment"), (205.7, "1 Dawnblade"), (375.8, "1 Helm")]),
    (168.0, [(375.8, "2 Total Weapon / Equipment")]),
    (253.0, [(76.5, "Pitch 0 / Pitch 1 (Red)"), (225.6, "Pitch 2 (Yellow)"), (395.7, "Pitch 3 (Blue)")]),
    (272.0, [(35.6, "3 Foo"), (205.7, "2 Bar"), (375.8, "1 Baz")]),
    (290.0, [(35.6, "1 Qux"), (375.8, "3 Foo")]),
    (530.0, [(33.0, "4 Total Pitch 0 / Pitch 1"), (205.7, "2 Total Pitch 2"), (373.2, "4 Total Pitch 3")]),
    (556.0, [(28.3, "Made with love at the FaBrary"), (475.7, "Total cards: 12")]),
]  # fmt: skip
"""A valid synthetic page 1: 2 equipment, 10 deck cards, personal fields filled."""


def cell(x: float, top: float, text: str, size: float = 10.5) -> list[PdfWord]:
    """Return the words of a text placed at ``x`` (5 points per character).

    A leading count is followed by a wide gap, like the sheet: the name starts
    17.7 points after the count (53.3 after a count at 35.6).
    """
    words = []
    for index, token in enumerate(text.split()):
        words.append(PdfWord(token, x, x + CHAR * len(token), top, size))
        counted = index == 0 and token.isdigit()
        x += COUNT_GAP if counted else CHAR * len(token) + SPACE
    return words


def sheet(swap: dict[str, str] | None = None, extra: tuple[Row, ...] = ()) -> PdfPage:
    """Return page 1 with cell texts swapped ("" drops a cell) and rows added."""
    swap = swap or {}
    words = [
        word
        for top, cells in [*SHEET, *extra]
        for x, text in cells
        if swap.get(text, text)
        for word in cell(x, top, swap.get(text, text), 24.0 if top < 40 else 10.5)
    ]
    return PdfPage(WIDTH, tuple(words))


def matchup_page(
    left: list[str], right: tuple[str, ...] = (), *, heading: bool = True
) -> PdfPage:
    """Return a matchup page; lines starting with ``# `` are names (14 pt)."""
    words: list[PdfWord] = []
    if heading:
        words += cell(221.1, 38.4, "Matchup configurations", 16.0)
        words += cell(210.8, 57.6, "(Relative to default deck configuration)", 11.0)
    for x, lines in ((28.3, left), (306.1, right)):
        for number, line in enumerate(lines):
            name = line.startswith("# ")
            text = line.removeprefix("# ")
            words += cell(x, 93.0 + 13.0 * number, text, 14.0 if name else 10.0)
    return PdfPage(WIDTH, tuple(words))


def errors_of(pages: list[PdfPage]) -> tuple[str, ...]:
    """Return the errors of pages that must fail to parse."""
    with pytest.raises(FabraryPdfError) as info:
        parse_pdf_pages(pages)
    return info.value.errors


@pytest.fixture(scope="module")
def deck1(deck1_pdf_path: Path) -> FabraryPdfExport:
    """Return Deck 1's parsed PDF export."""
    return parse_pdf_export(deck1_pdf_path)


def test_parse_deck1_pdf(deck1: FabraryPdfExport, snapshot: SnapshotAssertion) -> None:
    assert deck1.hero == "Zyggy Starlight"
    assert len(deck1.matchups) == 22
    assert sum(line.count for line in deck1.lines) == 80
    assert not deck1.warnings
    assert deck1.model_dump(mode="json") == snapshot


def test_deck1_matchups_in_name_order(deck1: FabraryPdfExport) -> None:
    """Blocks side by side are read left, then right (Fabrary sorts by name)."""
    names = [matchup.name for matchup in deck1.matchups]
    assert names == sorted(names)
    assert names[:3] == ["Aggro", "Arakni, Huntsman", "Arakni, Marionette"]


def test_deck1_matchup_details(deck1: FabraryPdfExport) -> None:
    by_name = {matchup.name: matchup for matchup in deck1.matchups}
    zyggy = by_name["Zyggy"]
    assert zyggy.turn_order is PdfTurnOrder.NO_PREFERENCE
    assert zyggy.deck_size == 65
    assert zyggy.note == ""
    first, *_, last = zyggy.changes
    assert first.key == CardKey("Crown of Reflection")
    assert first.action is ChangeAction.ADD
    assert first.delta == 1
    assert last.key == CardKey("Enlightened Strike", Pitch.RED)
    assert last.delta == -3
    assert by_name["Aggro"].changes[0].key == CardKey(
        "Restless Coalescence", Pitch.YELLOW
    )
    assert by_name["Cindra First"].turn_order.preference is TurnOrder.FIRST


def test_note_wrapping(deck1: FabraryPdfExport) -> None:
    by_name = {matchup.name: matchup for matchup in deck1.matchups}
    assert by_name["Cindra 2nd"].note == (
        "You want to go 2nd. Prioritize blocking out Mask of momentum. Try to play "
        "around breaking point when possible. Save armor for key on hits like "
        "snatch or BP"
    )
    # Hala's note sits next to Ira's change lines (different line tops).
    assert by_name["Hala"].note.startswith("Warmongers is insane in this matchup.")
    apostrophe = chr(0x2019)  # typographic quote, kept as written
    assert by_name["Hala"].note.endswith(
        f"It{apostrophe}s a racing mu, I prefer to go 2nd."
    )
    assert by_name["Ira"].note == (
        "Idk, this matchup is bad. Try pitch stacking a late game giaf combo."
    )
    assert "  " not in "".join(matchup.note for matchup in deck1.matchups)


def test_white_or_red_column(deck1: FabraryPdfExport) -> None:
    spears = [line for line in deck1.lines if line.name == "Spears of Surreality"]
    assert {line.column for line in spears} == {
        SheetColumn.WHITE_OR_RED,
        SheetColumn.BLUE,
    }
    assert SheetColumn.WHITE_OR_RED.pitches == (Pitch.WHITE, Pitch.RED)
    assert SheetColumn.EQUIPMENT.pitches == (Pitch.WHITE,)
    equipment = [x for x in deck1.lines if x.column is SheetColumn.EQUIPMENT]
    assert len(equipment) == 9


def test_pdf_decklist_matches_text_export(
    deck1: FabraryPdfExport, deck1_text: str
) -> None:
    comparison = compare_decklists(deck1, parse_text_export(deck1_text))
    assert comparison.matches
    assert comparison.messages() == ()

    doctored = (
        deck1_text.replace("3x Sink Below (red)", "2x Sink Below (red)")
        .replace("3x Haze Bending (blue)\n", "")
        .replace("Hero: Zyggy Starlight", "Hero: Zyggy")
        + "1x Snatch (red)\n"
    )
    comparison = compare_decklists(deck1, parse_text_export(doctored))
    assert not comparison.matches
    assert comparison.messages() == (
        "hero: PDF 'Zyggy Starlight', text export 'Zyggy'",
        "Haze Bending (blue): PDF 3, text export 0",
        "Sink Below (white or red): PDF 3, text export 2",
        "Snatch (white or red): PDF 0, text export 1",
    )


def test_white_text_card_matches_white_or_red_entry(deck1: FabraryPdfExport) -> None:
    """A pitchless text line matches the PDF's "white or red" column too."""
    text = parse_text_export(
        "Name: X\nHero: Zyggy Starlight\nFormat: Classic Constructed\n\n"
        "Deck cards\n"
        + "\n".join(
            f"{line.count}x {line.name}"
            + (" (blue)" if line.column is SheetColumn.BLUE else "")
            + (" (yellow)" if line.column is SheetColumn.YELLOW else "")
            for line in deck1.lines
        )
    )
    assert compare_decklists(deck1, text).matches


def test_matchup_adds_agree_with_split(
    deck1: FabraryPdfExport,
    deck1_split_counts: tuple[Counter[CardKey], Counter[CardKey]],
) -> None:
    """Every card's largest add equals its sideboard count (T18's inference)."""
    _, side = deck1_split_counts
    adds: Counter[CardKey] = Counter()
    for matchup in deck1.matchups:
        for change in matchup.changes:
            if change.action is ChangeAction.ADD:
                adds[change.key] = max(adds[change.key], change.count)
    assert adds == +side


def test_export_holds_no_personal_fields(deck1: FabraryPdfExport) -> None:
    assert set(FabraryPdfExport.model_fields) == {
        "hero",
        "lines",
        "matchups",
        "warnings",
    }
    export = parse_pdf_pages([sheet()])
    dumped = repr(export) + str(export.model_dump())
    for secret in (*SECRETS, "Full Name", "GEM", "Pronouns", "Event", "wrapped"):
        assert secret not in dumped


def test_errors_never_quote_personal_fields() -> None:
    page = sheet(
        {"Hero": "", "Dorinthea Ironsong": "", "1 Baz": "1 Baz ???", "Event": ""}
    )
    errors = errors_of([page])
    assert errors
    for secret in SECRETS:
        assert all(secret not in error for error in errors)


def test_synthetic_sheet() -> None:
    export = parse_pdf_pages([sheet()])
    assert export.hero == "Dorinthea Ironsong"
    assert export.matchups == ()
    assert [
        (line.name, line.count, line.column, line.line) for line in export.lines
    ] == [
        ("Dawnblade", 1, SheetColumn.EQUIPMENT, 6),
        ("Helm", 1, SheetColumn.EQUIPMENT, 6),
        ("Foo", 3, SheetColumn.WHITE_OR_RED, 9),
        ("Bar", 2, SheetColumn.YELLOW, 9),
        ("Baz", 1, SheetColumn.BLUE, 9),
        ("Qux", 1, SheetColumn.WHITE_OR_RED, 10),
        ("Foo", 3, SheetColumn.BLUE, 10),
    ]


def test_wrapped_names_on_sheet() -> None:
    page = sheet(extra=((160.0, [(223.4, "Blade")]), (300.0, [(53.3, "Long Name")])))
    names = [line.name for line in parse_pdf_pages([page]).lines]
    assert "Dawnblade Blade" in names
    assert "Qux Long Name" in names


def test_duplicate_sheet_entry_merged() -> None:
    page = sheet(
        {
            "2 Bar": "1 Bar",
            "4 Total Pitch 0 / Pitch 1": "5 Total Pitch 0 / Pitch 1",
            "Total cards: 12": "Total cards: 13",
        },
        extra=((300.0, [(35.6, "1 Foo"), (205.7, "1 Bar")]),),
    )
    export = parse_pdf_pages([page])
    counts = {(line.name, line.column): line.count for line in export.lines}
    assert counts[("Foo", SheetColumn.WHITE_OR_RED)] == 4
    assert counts[("Bar", SheetColumn.YELLOW)] == 2
    assert len(export.warnings) == 2
    assert export.warnings[0].startswith("page 1, line 11: 'Foo' (white or red)")


@pytest.mark.parametrize(
    ("swap", "expected"),
    [
        (
            {"2 Total Weapon / Equipment": "3 Total Weapon / Equipment"},
            "page 1: the equipment table lists 2 cards but its total says 3",
        ),
        (
            {"2 Total Pitch 2": "3 Total Pitch 2"},
            "page 1: the 'Pitch 2 (Yellow)' column lists 2 cards but its total says 3",
        ),
        (
            {"Total cards: 12": "Total cards: 13"},
            "page 1: the sheet lists 12 cards (2 equipment) but 'Total cards' says 13",
        ),
        ({"Total cards: 12": ""}, "page 1: no 'Total cards' line"),
        (
            {"4 Total Pitch 3": ""},
            "page 1: no total line for the 'Pitch 3 (Blue)' column",
        ),
        (
            {"2 Total Weapon / Equipment": ""},
            "page 1: no 'N Total Weapon / Equipment' line",
        ),
        (
            {"DECK REGISTRATION SHEET": "SOMETHING ELSE"},
            "page 1: not a Fabrary deck registration sheet",
        ),
        ({"Weapon / Equipment": "Gear"}, "page 1: no 'Weapon / Equipment' table"),
        ({"Pitch 2 (Yellow)": "Pitch Two"}, "page 1: no pitch column headings"),
        ({"Hero": "Hereo"}, "page 1: no Hero field"),
        ({"Dorinthea Ironsong": ""}, "page 1, line 5: empty Hero field"),
        ({"1 Baz": "x Baz"}, "page 1, line 9: cannot parse 'x Baz'"),
        ({"1 Baz": "0 Baz", "4 Total Pitch 3": "3 Total Pitch 3",
          "Total cards: 12": "Total cards: 11"},
         "page 1, line 9: count must be at least 1: '0 Baz'"),
        (
            {"2 Total Pitch 2": "2 Total Pitch 9"},
            ("page 1, line 11: '2 Total Pitch 9' is under the 'Pitch 2 (Yellow)' "
            "column (expected 'Total Pitch 2')"),
        ),
    ],
)  # fmt: skip
def test_sheet_errors(swap: dict[str, str], expected: str) -> None:
    errors = errors_of([sheet(swap)])
    assert any(error.startswith(expected) for error in errors), errors


def test_sheet_text_after_totals_is_an_error() -> None:
    page = sheet(extra=((540.0, [(205.7, "1 Late")]), (200.0, [(35.6, "1 After")])))
    assert errors_of([page]) == (
        "page 1, line 8: unexpected '1 After' after the total",
        "page 1, line 13: unexpected '1 Late' after the total",
    )


def test_pdf_with_only_page_one_has_no_matchups(deck1_pdf_path: Path) -> None:
    pages = read_pdf_pages(deck1_pdf_path)
    assert parse_pdf_pages(pages[:1]).matchups == ()


def test_read_from_path_bytes_and_file(deck1_pdf_path: Path) -> None:
    data = deck1_pdf_path.read_bytes()
    from_path = parse_pdf_export(deck1_pdf_path)
    assert parse_pdf_export(data) == from_path
    assert parse_pdf_export(io.BytesIO(data)) == from_path


@pytest.mark.parametrize("data", [b"", b"hello", b"%PDF-1.4\nbroken"])
def test_not_a_pdf(data: bytes) -> None:
    with pytest.raises(FabraryPdfError) as info:
        parse_pdf_export(data)
    assert info.value.errors[0].startswith("not a PDF file, or a damaged one")


def test_no_pages() -> None:
    assert errors_of([]) == ("page 1: the PDF has no pages",)


def test_matchup_blocks() -> None:
    page = matchup_page(
        [
            "# Boltyn",
            "Go first",
            "61 cards in deck",
            "+1x Sigil (Red)",
            "-2x Helm",
            "note first",
            "+3x looks like a change but is note text",
            "# Kano",
            "No preference",
            "60 cards in deck",
        ],
        ("# Arakni,", "# Marionette", "Go second", "60 cards in deck", "a note"),
    )
    matchups = parse_pdf_pages([sheet(), page]).matchups
    assert [matchup.name for matchup in matchups] == [
        "Boltyn",
        "Arakni, Marionette",
        "Kano",
    ]
    boltyn, arakni, kano = matchups
    assert boltyn.deck_size == 61
    assert [(c.key, c.delta) for c in boltyn.changes] == [
        (CardKey("Sigil", Pitch.RED), 1),
        (CardKey("Helm"), -2),
    ]
    assert boltyn.note == "note first +3x looks like a change but is note text"
    assert arakni.turn_order is PdfTurnOrder.SECOND
    assert arakni.note == "a note"
    assert kano.changes == ()
    assert kano.note == ""
    assert kano.turn_order.preference is None


def test_block_continued_on_next_page() -> None:
    first = matchup_page(["# Boltyn", "Go first", "60 cards in deck", "+1x Sigil"])
    second = matchup_page(
        ["-1x Helm", "wrapped", "note", "# Kano", "Go first", "60 cards in deck"],
        heading=False,
    )
    boltyn, kano = parse_pdf_pages([sheet(), first, second]).matchups
    assert [change.delta for change in boltyn.changes] == [1, -1]
    assert boltyn.note == "wrapped note"
    assert kano.name == "Kano"


def test_matchup_errors() -> None:
    page = matchup_page(
        [
            "stray text",
            "# Boltyn",
            "60 cards in deck",
            "# Kano",
            "Go first",
            "+0x Sigil",
            "+2x",
            "-1x Helm",
        ],
        ("# Iyslander", "No preference", "-1x Helm"),
    )
    assert errors_of([sheet(), page]) == (
        "page 2, left column, line 1: 'stray text' before the first matchup name",
        (
            "page 2, left column, line 3: matchup 'Boltyn': expected a turn order "
            "(Go first, Go second or No preference), found '60 cards in deck'"
        ),
        (
            "page 2, left column, line 6: matchup 'Kano': expected 'N cards in deck', "
            "found '+0x Sigil'"
        ),
        (
            "page 2, left column, line 6: matchup 'Kano': cannot parse change line "
            "'+0x Sigil' (expected '+Nx Name (Color)' or '-Nx Name', N at least 1)"
        ),
        (
            "page 2, left column, line 7: matchup 'Kano': cannot parse change line "
            "'+2x' (expected '+Nx Name (Color)' or '-Nx Name', N at least 1)"
        ),
        (
            "page 2, right column, line 3: matchup 'Iyslander': expected 'N cards in "
            "deck', found '-1x Helm'"
        ),
    )


def test_matchup_block_cut_off_at_the_end() -> None:
    page = matchup_page(["# Boltyn"], ("# Kano", "Go first", "60 cards in deck"))
    assert errors_of([sheet(), page]) == (
        (
            "page 2, left column, line 1: matchup 'Boltyn': expected a turn order "
            "(Go first, Go second or No preference), found the end"
        ),
        (
            "page 2, left column, line 1: matchup 'Boltyn': expected 'N cards in "
            "deck', found the end"
        ),
    )


def test_matchup_page_without_heading() -> None:
    page = matchup_page(["# Boltyn", "Go first", "60 cards in deck"], heading=False)
    assert errors_of([sheet(), page]) == (
        (
            "page 2: expected the 'Matchup configurations' heading; export the deck "
            "as PDF from Fabrary"
        ),
    )


def test_errors_sorted_by_page_and_line() -> None:
    page = matchup_page(["oops"])
    errors = errors_of([sheet({"1 Baz": "x Baz"}), page])
    assert errors[0].startswith("page 1")
    assert errors[-1].startswith("page 2, left column, line 1:")


def test_error_message_joins_errors() -> None:
    error = FabraryPdfError(["a", "b"])
    assert str(error) == "a; b"
    assert error.errors == ("a", "b")


def test_hero_without_event_label() -> None:
    """Without the "Event" label, the hero ends at the middle of the page."""
    assert parse_pdf_pages([sheet({"Event": ""})]).hero == "Dorinthea Ironsong"


def test_sheet_duplicate_and_stray_lines() -> None:
    page = sheet(
        extra=(
            (160.0, [(35.6, "Stray")]),
            (535.0, [(205.7, "2 Total Pitch 2")]),
            (560.0, [(475.7, "Total cards: 12")]),
        )
    )
    assert errors_of([page]) == (
        "page 1, line 7: cannot parse 'Stray'",
        "page 1, line 13: a second 'Total Pitch 2' line",
        "page 1, line 15: a second 'Total cards' line",
    )


def test_truncated_pdf(deck1_pdf_path: Path) -> None:
    data = deck1_pdf_path.read_bytes()
    with pytest.raises(FabraryPdfError) as info:
        parse_pdf_export(data[: len(data) // 2])
    assert info.value.errors[0].startswith("not a PDF file, or a damaged one")


def test_parse_sage_pdf(sage_pdf_path: Path, snapshot: SnapshotAssertion) -> None:
    export = parse_pdf_export(sage_pdf_path)
    assert export.hero == "Fai"
    assert [matchup.name for matchup in export.matchups] == [
        "Fatigue",
        "Runeblade",
        "Wax On",
        "Wizard",
    ]
    assert sum(line.count for line in export.lines) == 55
    assert export.model_dump(mode="json") == snapshot


def test_sage_pdf_matches_text_export(sage_pdf_path: Path, sage_text: str) -> None:
    pdf = parse_pdf_export(sage_pdf_path)
    assert compare_decklists(pdf, parse_text_export(sage_text)).matches


def test_cards_unchanged_line_dropped(sage_pdf_path: Path) -> None:
    runeblade = parse_pdf_export(sage_pdf_path).matchups[1]
    assert runeblade.name == "Runeblade"
    assert runeblade.changes == ()
    assert runeblade.note == ""
    page = matchup_page(
        [
            "# Boltyn",
            "Go first",
            "60 cards in deck",
            "cards UNCHANGED",
            "a note",
            "Cards unchanged",
            "# Kano",
            "Go first",
            "60 cards in deck",
            "+1x Sigil",
            "Cards unchanged",
        ]
    )
    boltyn, kano = parse_pdf_pages([sheet(), page]).matchups
    assert boltyn.changes == ()
    assert boltyn.note == "a note Cards unchanged"
    assert kano.note == "Cards unchanged"


def test_change_after_cards_unchanged_is_an_error() -> None:
    page = matchup_page(
        ["# Boltyn", "Go first", "60 cards in deck", "Cards unchanged", "+1x Sigil"]
    )
    assert errors_of([sheet(), page]) == (
        (
            "page 2, left column, line 5: matchup 'Boltyn': change line '+1x Sigil' "
            "after 'Cards unchanged'"
        ),
    )


def test_wrapped_personal_value_is_not_the_hero() -> None:
    """A filled personal field that wraps onto a "Hero ..." line is ignored."""
    page = sheet({"a wrapped secret value": "Hero Secretpart"})
    assert parse_pdf_pages([page]).hero == "Dorinthea Ironsong"


def test_no_hero_row_does_not_take_personal_value() -> None:
    page = sheet(
        {
            "a wrapped secret value": "Hero Leaked Name",
            "Hero": "",
            "Dorinthea Ironsong": "",
            "Event": "",
            SECRETS[4]: "",
        }
    )
    errors = errors_of([page])
    assert errors[0].startswith("page 1: no Hero field")
    assert all("Leaked" not in error for error in errors)


def test_small_footer_does_not_make_names() -> None:
    """Text smaller than the body (a page footer) leaves name detection alone."""
    page = matchup_page(
        ["# Boltyn", "Go first", "60 cards in deck"],
        ("# Kano", "Go second", "60 cards in deck", "+1x Sigil"),
    )
    footer = cell(28.3, 800.0, "Page 2 of 3", 8.0)
    page = PdfPage(WIDTH, page.words + tuple(footer))
    boltyn, kano = parse_pdf_pages([sheet(), page]).matchups
    assert (boltyn.name, kano.name) == ("Boltyn", "Kano")
    assert kano.changes[0].delta == 1


@pytest.mark.slow
@pytest.mark.parametrize(
    ("name", "default_size"),
    [("deck1.pdf", 63), ("sage.pdf", 40), ("cindra_overflow.pdf", 51)],
)
def test_matchup_sizes_give_one_default(
    fabrary_dir: Path, name: str, default_size: int
) -> None:
    """Size - added deck cards + removed deck cards is the default deck size."""
    version = (DEFAULT_DATA_DIR / "VERSION").read_text(encoding="utf-8").strip()
    if not (DEFAULT_DATA_DIR / version / "card.json").is_file():
        pytest.skip("pinned card.json not downloaded (scripts/fetch_cards.py)")
    database = CardDatabase.load(version)
    export = parse_pdf_export(fabrary_dir / name)
    assert export.matchups
    for matchup in export.matchups:
        deck_delta = sum(
            change.delta
            for change in matchup.changes
            if database.get(change.key).counts_in_match_deck
        )
        assert matchup.deck_size - deck_delta == default_size, matchup.name


def test_parse_overflow_pdf(cindra_pdf_path: Path, snapshot: SnapshotAssertion) -> None:
    """The decklist continues on page 2; the matchups start on page 3."""
    export = parse_pdf_export(cindra_pdf_path)
    assert export.hero == "Cindra, Dracai of Retribution"
    assert sum(line.count for line in export.lines) == 80
    assert {line.page for line in export.lines} == {1, 2}
    assert not [x for x in export.lines if x.column is SheetColumn.YELLOW]
    assert [(matchup.name, matchup.deck_size) for matchup in export.matchups] == [
        ("3 Dreacts", 51),
        ("6 Dreacts", 62),
        ("Aggro", 60),
        ("True Damage", 59),
        ("Warmongers", 53),
    ]
    assert export.matchups[0].changes == ()
    assert export.matchups[1].note == (
        "Mario, Cindra, Dori, Dash, Kayo (if 1st), Uzuri"
    )
    assert export.model_dump(mode="json") == snapshot


def test_overflow_pdf_matches_text_export(
    cindra_pdf_path: Path, cindra_text: str
) -> None:
    pdf = parse_pdf_export(cindra_pdf_path)
    assert compare_decklists(pdf, parse_text_export(cindra_text)).matches


def test_empty_pitch_column() -> None:
    page = sheet(
        {
            "2 Bar": "",
            "2 Total Pitch 2": "0 Total Pitch 2",
            "Total cards: 12": "Total cards: 10",
        }
    )
    export = parse_pdf_pages([page])
    assert not [x for x in export.lines if x.column is SheetColumn.YELLOW]
    assert sum(line.count for line in export.lines) == 10


NO_TOTALS = {
    "4 Total Pitch 0 / Pitch 1": "",
    "2 Total Pitch 2": "",
    "4 Total Pitch 3": "",
    "Made with love at the FaBrary": "",
    "Total cards: 12": "",
}
"""Swaps that leave page 1 without totals (the list goes on on page 2)."""


def continuation(*rows: Row) -> PdfPage:
    """Return a sheet continuation page (no headings) with the given rows."""
    words = [
        word for top, cells in rows for x, text in cells for word in cell(x, top, text)
    ]
    return PdfPage(WIDTH, tuple(words))


def test_totals_on_a_later_page() -> None:
    page2 = continuation(
        (33.0, [(35.6, "1 Extra"), (375.8, "2 Blue")]),
        (51.0, [(53.3, "Wrapped")]),
        (69.0, [(35.6, "1 Last")]),
        (
            120.0,
            [
                (33.0, "6 Total Pitch 0 / Pitch 1"),
                (205.7, "2 Total Pitch 2"),
                (373.2, "6 Total Pitch 3"),
            ],
        ),
        (146.0, [(28.3, "Made with love at the FaBrary"), (475.7, "Total cards: 16")]),
    )
    matchups = matchup_page(["# Boltyn", "Go first", "60 cards in deck"])
    export = parse_pdf_pages([sheet(NO_TOTALS), page2, matchups])
    tail = [(x.name, x.count, x.column, x.page, x.line) for x in export.lines[-3:]]
    assert tail == [
        ("Extra Wrapped", 1, SheetColumn.WHITE_OR_RED, 2, 1),
        ("Blue", 2, SheetColumn.BLUE, 2, 1),
        ("Last", 1, SheetColumn.WHITE_OR_RED, 2, 3),
    ]
    assert [matchup.name for matchup in export.matchups] == ["Boltyn"]


def test_later_sheet_page_errors_name_their_page() -> None:
    page2 = continuation((33.0, [(35.6, "0 Bad")]), (51.0, [(35.6, "1 Extra")]))
    errors = errors_of([sheet(NO_TOTALS), page2])
    assert errors == (
        "page 2: no total line for the 'Pitch 0 / Pitch 1 (Red)' column",
        "page 2: no total line for the 'Pitch 2 (Yellow)' column",
        "page 2: no total line for the 'Pitch 3 (Blue)' column",
        "page 2: no 'Total cards' line",
        "page 2, line 1: count must be at least 1: '0 Bad'",
    )


def test_sheet_stops_before_the_matchup_page() -> None:
    """Without "Total cards", the sheet still ends at the matchup heading."""
    matchups = matchup_page(["# Boltyn", "Go first", "60 cards in deck"])
    errors = errors_of([sheet(NO_TOTALS), matchups])
    assert errors[-1] == "page 1: no 'Total cards' line"


def test_wrapped_event_value_keeps_the_hero() -> None:
    """A filled Event value wrapping below the Hero row doesn't hide the hero."""
    page = sheet(extra=((128.0, [(330.0, "Regional Championship Finals")]),))
    assert parse_pdf_pages([page]).hero == "Dorinthea Ironsong"


def test_stray_cells_on_a_continuation_page_are_errors() -> None:
    """Only a cell lined up with the column's names continues a name."""
    page2 = continuation(
        (20.0, [(28.3, "Deck registration sheet continued"), (290.0, "2")]),
        (33.0, [(35.6, "1 Extra")]),
        (
            120.0,
            [
                (33.0, "5 Total Pitch 0 / Pitch 1"),
                (205.7, "2 Total Pitch 2"),
                (373.2, "4 Total Pitch 3"),
            ],
        ),
        (146.0, [(475.7, "Total cards: 13")]),
    )
    assert errors_of([sheet(NO_TOTALS), page2]) == (
        "page 2, line 1: cannot parse 'Deck registration sheet continued'",
        "page 2, line 1: cannot parse '2'",
    )


def test_decklist_ending_on_the_matchup_page() -> None:
    heading = cell(221.1, 300.0, "Matchup configurations", 16.0)
    page2 = continuation((33.0, [(35.6, "1 Extra")]))
    page2 = PdfPage(WIDTH, page2.words + tuple(heading))
    expected = (
        "page {}: the decklist ends on the matchup page (unknown layout); export "
        "the deck as PDF from Fabrary again"
    )
    assert errors_of([sheet(NO_TOTALS), page2]) == (expected.format(2),)
    page1 = sheet(NO_TOTALS)
    page1 = PdfPage(WIDTH, page1.words + tuple(heading))
    assert errors_of([page1]) == (expected.format(1),)


def test_parse_levia_pdf(levia_pdf_path: Path, snapshot: SnapshotAssertion) -> None:
    """The Demi-Hero is printed "Front / Back", cut short; no matchup pages."""
    export = parse_pdf_export(levia_pdf_path)
    assert export.hero == "Levia, Shadowborn Abomination"
    assert export.matchups == ()
    assert sum(line.count for line in export.lines) == 80
    demi = export.lines[0]
    assert (demi.name, demi.column, demi.truncated) == (
        "Levia, Redeemed",
        SheetColumn.EQUIPMENT,
        False,
    )
    assert not [line for line in export.lines if line.truncated]
    assert export.model_dump(mode="json") == snapshot


def test_levia_pdf_matches_text_export(levia_pdf_path: Path, deck2_text: str) -> None:
    pdf = parse_pdf_export(levia_pdf_path)
    assert compare_decklists(pdf, parse_text_export(deck2_text)).matches


SYNTHETIC_TEXT = """Name: X
Hero: Dorinthea Ironsong
Format: Classic Constructed

1x Dawnblade
1x Helm
3x Foo (red)
2x Bar (yellow)
1x Bazooka Long Name (blue)
1x Qux (red)
3x Foo (blue)
"""


@pytest.mark.parametrize("ellipsis", ["...", chr(0x2026)])
def test_truncated_name(ellipsis: str) -> None:
    export = parse_pdf_pages([sheet({"1 Baz": f"1 Bazooka Lon{ellipsis}"})])
    line = next(line for line in export.lines if line.column is SheetColumn.BLUE)
    assert (line.name, line.truncated) == (f"Bazooka Lon{ellipsis}", True)
    assert compare_decklists(export, parse_text_export(SYNTHETIC_TEXT)).matches


def test_truncated_name_matching_several_text_names() -> None:
    export = parse_pdf_pages([sheet({"1 Baz": "1 Bazooka Lon..."})])
    text = parse_text_export(SYNTHETIC_TEXT + "1x Bazooka Lonely (blue)\n")
    assert compare_decklists(export, text).messages() == (
        "Bazooka Lon... (blue): PDF 1, text export 0",
        "Bazooka Lonely (blue): PDF 0, text export 1",
        "Bazooka Long Name (blue): PDF 0, text export 1",
    )


@pytest.mark.parametrize(
    "printed",
    [
        "1 Front Face / Back Face",
        "1 Front Face / Bac...",
        "1 Front Face /...",
    ],
)
def test_double_faced_name_keeps_the_front(printed: str) -> None:
    export = parse_pdf_pages([sheet({"1 Dawnblade": printed})])
    first = export.lines[0]
    assert (first.name, first.truncated) == ("Front Face", False)


@pytest.mark.parametrize(
    ("printed", "expected"),
    [
        ("Levia, Redeemed / Blasmophet, Lev...", ("Levia, Redeemed", False)),
        ("Levia, Redeemed / Blasmophet, Levia Consumed", ("Levia, Redeemed", False)),
        ("Front Face /...", ("Front Face", False)),
        ("Arcane Seeds // Life", ("Arcane Seeds // Life", False)),
        ("Arcane Seeds //...", ("Arcane Seeds //...", True)),
        ("And Again...", ("And Again...", True)),
        ("To Be Continued…", ("To Be Continued…", True)),
        ("Snatch", ("Snatch", False)),
    ],
)
def test_split_sheet_name(printed: str, expected: tuple[str, bool]) -> None:
    assert split_sheet_name(printed) == expected


def test_single_card_with_double_slash_kept() -> None:
    export = parse_pdf_pages([sheet({"1 Baz": "1 Arcane Seeds // Life"})])
    line = next(line for line in export.lines if line.column is SheetColumn.BLUE)
    assert (line.name, line.truncated) == ("Arcane Seeds // Life", False)


@pytest.mark.slow
def test_pinned_card_names_pass_unchanged() -> None:
    """Every real name without " / " comes back as is (incl. " // ", "...")."""
    version = (DEFAULT_DATA_DIR / "VERSION").read_text(encoding="utf-8").strip()
    if not (DEFAULT_DATA_DIR / version / "card.json").is_file():
        pytest.skip("pinned card.json not downloaded (scripts/fetch_cards.py)")
    names = {card.key.name for card in CardDatabase.load(version)}
    assert "Arcane Seeds // Life" in names
    assert "And Again..." in names
    changed = [
        name
        for name in names
        if " / " not in name and split_sheet_name(name)[0] != name
    ]
    assert not changed


def test_name_with_dots_matches_exactly_first() -> None:
    export = parse_pdf_pages([sheet({"1 Baz": "1 And Again..."})])
    text = SYNTHETIC_TEXT.replace("Bazooka Long Name", "And Again...")
    assert compare_decklists(export, parse_text_export(text)).matches
    text += "1x And Again Twice (blue)\n"
    assert compare_decklists(export, parse_text_export(text)).messages() == (
        "And Again Twice (blue): PDF 0, text export 1",
    )


def test_parse_soul_of_existence_pdf(
    soul_pdf_path: Path, snapshot: SnapshotAssertion
) -> None:
    """Fabrary lists the purple card in the blue column."""
    export = parse_pdf_export(soul_pdf_path)
    assert export.matchups == ()
    assert sum(line.count for line in export.lines) == 80
    columns = {line.name: line.column for line in export.lines}
    assert columns["Soul of Existence"] is SheetColumn.PURPLE
    assert SheetColumn.PURPLE.pitches == (Pitch.PURPLE,)
    assert columns["Doomsday"] is SheetColumn.BLUE
    assert columns["Soul Harvest"] is SheetColumn.BLUE
    assert export.model_dump(mode="json") == snapshot


def test_soul_of_existence_pdf_matches_text_export(
    soul_pdf_path: Path, soul_text: str
) -> None:
    """The PDF's blue-column purple card matches the text's "(purple)" line."""
    text = parse_text_export(soul_text)
    assert text.cards[CardKey("Soul of Existence", Pitch.PURPLE)] == 1
    pdf = parse_pdf_export(soul_pdf_path)
    assert compare_decklists(pdf, text).matches
    blue = parse_text_export(
        soul_text.replace("Soul of Existence (purple)", "Soul of Existence (blue)")
    )
    assert compare_decklists(pdf, blue).messages() == (
        "Soul of Existence (blue): PDF 0, text export 1",
        "Soul of Existence (purple): PDF 1, text export 0",
    )


def test_purple_card_in_change_lines() -> None:
    page = matchup_page(
        [
            "# Boltyn",
            "Go first",
            "60 cards in deck",
            "+1x Soul of Existence (Blue)",
            "+1x Soul of Existence (Purple)",
            "-1x Soul of Existence",
            "-1x Doomsday (Blue)",
        ]
    )
    (boltyn,) = parse_pdf_pages([sheet(), page]).matchups
    assert [change.key for change in boltyn.changes] == [
        CardKey("Soul of Existence", Pitch.PURPLE),
        CardKey("Soul of Existence", Pitch.PURPLE),
        CardKey("Soul of Existence", Pitch.PURPLE),
        CardKey("Doomsday", Pitch.BLUE),
    ]


def _minimal_pdf(page_entries: str) -> bytes:
    return (
        "%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        f"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
        f"3 0 obj<</Type/Page/Parent 2 0 R{page_entries}>>endobj\n"
        "trailer<</Root 1 0 R/Size 4>>\n%%EOF\n"
    ).encode()


@pytest.mark.parametrize("entries", ["/MediaBox[0 0]", ""])
def test_malformed_page_box_is_a_pdf_error(entries: str) -> None:
    """A bad or missing MediaBox must not leak IndexError or TypeError."""
    with pytest.raises(FabraryPdfError) as info:
        parse_pdf_export(_minimal_pdf(entries))
    assert info.value.errors[0].startswith("not a PDF file, or a damaged one")
