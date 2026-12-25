"""Tests for the Fabrary decklist registration pdf parser."""

import io
from collections import Counter
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch, TurnOrder
from fab_sideboard_companion.importers.fabrary.pdf import (
    IMAGE_NAME,
    ChangeAction,
    FabraryPdfError,
    FabraryPdfExport,
    PdfDot,
    PdfImage,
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
from tests.factories import export_cards

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from syrupy.assertion import SnapshotAssertion

    from fab_sideboard_companion.cards.database import CardDatabase
    from tests.importers.conftest import PdfExport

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


def _fields(values: dict[str, object]) -> str:
    return " ".join(f"{name}={value!r}" for name, value in values.items())


def one_per_line(export: FabraryPdfExport) -> str:
    """Return the export for a snapshot: a line per card, matchup and change.

    Fields at their default value are left out, so any other value shows.
    """
    data = export.model_dump(mode="json", exclude_defaults=True)
    lines, matchups = data.pop("lines"), data.pop("matchups")
    out = [_fields(data), *(_fields(line) for line in lines)]
    for matchup in matchups:
        changes = matchup.pop("changes")
        out.append(f"matchup {_fields(matchup)}")
        out.extend(f"  {_fields(change)}" for change in changes)
    return "\n".join(out)


@pytest.fixture(scope="module")
def deck1(deck1_pdf_path: Path, pdf_export: PdfExport) -> FabraryPdfExport:
    """Return Deck 1's parsed decklist registration pdf."""
    return pdf_export(deck1_pdf_path)


def test_parse_deck1_pdf(deck1: FabraryPdfExport, snapshot: SnapshotAssertion) -> None:
    assert deck1.hero == "Zyggy Starlight"
    assert len(deck1.matchups) == 22
    assert sum(line.count for line in deck1.lines) == 80
    assert not deck1.warnings
    assert one_per_line(deck1) == snapshot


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


def test_pdf_decklist_matches_card_list_txt(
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
        "hero: decklist registration pdf 'Zyggy Starlight', card list txt 'Zyggy'",
        "Haze Bending (blue): decklist registration pdf 3, card list txt 0",
        "Sink Below (white or red): decklist registration pdf 3, card list txt 2",
        "Snatch (white or red): decklist registration pdf 0, card list txt 1",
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
    """Every card's largest add equals its sideboard count (the split inference)."""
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
        "hero_image_box",
        "hero_image_text",
        "hero_image_problem",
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
    assert boltyn.note == "note first\n+3x looks like a change but is note text"
    assert arakni.turn_order is PdfTurnOrder.SECOND
    assert arakni.note == "a note"
    assert kano.changes == ()
    assert kano.note == ""
    assert kano.turn_order.preference is None


def test_block_continued_on_next_page() -> None:
    first = matchup_page(["# Boltyn", "Go first", "60 cards in deck", "+1x Sigil"])
    second = matchup_page(
        [
            "-1x Helm",
            "short line",
            "kept apart",
            "# Kano",
            "Go first",
            "60 cards in deck",
        ],
        heading=False,
    )
    boltyn, kano = parse_pdf_pages([sheet(), first, second]).matchups
    assert [change.delta for change in boltyn.changes] == [1, -1]
    assert boltyn.note == "short line\nkept apart"
    assert kano.name == "Kano"


def test_continuation_in_the_right_column_only() -> None:
    """A standard-grid page whose only lines continue a right-column block."""
    first = matchup_page(
        ["# Boltyn", "Go first", "60 cards in deck"],
        ("# Kano", "Go second", "60 cards in deck", "+1x Sigil"),
    )
    second = matchup_page([], ("-1x Helm", "a note"), heading=False)
    boltyn, kano = parse_pdf_pages([sheet(), first, second]).matchups
    assert boltyn.changes == ()
    assert [change.delta for change in kano.changes] == [1, -1]
    assert kano.note == "a note"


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
            "page 2: expected the 'Matchup configurations' heading; print the registration sheet again from Fabrary"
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


def test_parse_sage_pdf(
    sage_pdf_path: Path, snapshot: SnapshotAssertion, pdf_export: PdfExport
) -> None:
    export = pdf_export(sage_pdf_path)
    assert export.hero == "Fai"
    assert [matchup.name for matchup in export.matchups] == [
        "Fatigue",
        "Runeblade",
        "Wax On",
        "Wizard",
    ]
    assert sum(line.count for line in export.lines) == 55
    assert one_per_line(export) == snapshot


def test_sage_pdf_matches_card_list_txt(
    sage_pdf_path: Path, sage_text: str, pdf_export: PdfExport
) -> None:
    pdf = pdf_export(sage_pdf_path)
    assert compare_decklists(pdf, parse_text_export(sage_text)).matches


def test_cards_unchanged_line_dropped(
    sage_pdf_path: Path, pdf_export: PdfExport
) -> None:
    runeblade = pdf_export(sage_pdf_path).matchups[1]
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
    assert boltyn.note == "a note\nCards unchanged"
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
    pinned_card_db: CardDatabase,
    fabrary_dir: Path,
    name: str,
    default_size: int,
    pdf_export: PdfExport,
) -> None:
    """Size - added deck cards + removed deck cards is the default deck size."""
    database = pinned_card_db
    export = pdf_export(fabrary_dir / name)
    assert export.matchups
    for matchup in export.matchups:
        deck_delta = sum(
            change.delta
            for change in matchup.changes
            if database.get(change.key).counts_in_match_deck
        )
        assert matchup.deck_size - deck_delta == default_size, matchup.name


def test_parse_overflow_pdf(
    cindra_pdf_path: Path, snapshot: SnapshotAssertion, pdf_export: PdfExport
) -> None:
    """The decklist continues on page 2; the matchups start on page 3."""
    export = pdf_export(cindra_pdf_path)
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
    assert one_per_line(export) == snapshot


def test_overflow_pdf_matches_card_list_txt(
    cindra_pdf_path: Path, cindra_text: str, pdf_export: PdfExport
) -> None:
    pdf = pdf_export(cindra_pdf_path)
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
    expected = "page {}: the decklist ends on the matchup page (unknown layout); print the registration sheet again from Fabrary"
    assert errors_of([sheet(NO_TOTALS), page2]) == (expected.format(2),)
    page1 = sheet(NO_TOTALS)
    page1 = PdfPage(WIDTH, page1.words + tuple(heading))
    assert errors_of([page1]) == (expected.format(1),)


def test_parse_levia_pdf(
    levia_pdf_path: Path, snapshot: SnapshotAssertion, pdf_export: PdfExport
) -> None:
    """The Demi-Hero is printed "Front / Back", cut short; no matchup pages."""
    export = pdf_export(levia_pdf_path)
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
    assert one_per_line(export) == snapshot


def test_levia_pdf_matches_card_list_txt(
    levia_pdf_path: Path, deck2_text: str, pdf_export: PdfExport
) -> None:
    pdf = pdf_export(levia_pdf_path)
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
        "Bazooka Lon... (blue): decklist registration pdf 1, card list txt 0",
        "Bazooka Lonely (blue): decklist registration pdf 0, card list txt 1",
        "Bazooka Long Name (blue): decklist registration pdf 0, card list txt 1",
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
def test_pinned_card_names_pass_unchanged(pinned_card_db: CardDatabase) -> None:
    """Every real name without " / " comes back as is (incl. " // ", "...")."""
    names = {card.key.name for card in pinned_card_db}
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
        "And Again Twice (blue): decklist registration pdf 0, card list txt 1",
    )


def test_parse_soul_of_existence_pdf(
    soul_pdf_path: Path, snapshot: SnapshotAssertion, pdf_export: PdfExport
) -> None:
    """Fabrary lists the purple card in the blue column."""
    export = pdf_export(soul_pdf_path)
    assert export.matchups == ()
    assert sum(line.count for line in export.lines) == 80
    columns = {line.name: line.column for line in export.lines}
    assert columns["Soul of Existence"] is SheetColumn.PURPLE
    assert SheetColumn.PURPLE.pitches == (Pitch.PURPLE,)
    assert columns["Doomsday"] is SheetColumn.BLUE
    assert columns["Soul Harvest"] is SheetColumn.BLUE
    assert one_per_line(export) == snapshot


def test_soul_of_existence_pdf_matches_card_list_txt(
    soul_pdf_path: Path, soul_text: str, pdf_export: PdfExport
) -> None:
    """The PDF's blue-column purple card matches the text's "(purple)" line."""
    text = parse_text_export(soul_text)
    assert export_cards(text)[CardKey("Soul of Existence", Pitch.PURPLE)] == 1
    pdf = pdf_export(soul_pdf_path)
    assert compare_decklists(pdf, text).matches
    blue = parse_text_export(
        soul_text.replace("Soul of Existence (purple)", "Soul of Existence (blue)")
    )
    assert compare_decklists(pdf, blue).messages() == (
        "Soul of Existence (blue): decklist registration pdf 0, card list txt 1",
        "Soul of Existence (purple): decklist registration pdf 1, card list txt 0",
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


# --- Pitch dots and names printed as images -----------------------------------------

DOT = 4.5
DOT_GAP = 2.0
COLORS = {
    1: (0.81, 0.07, 0.07),
    2: (1.0, 0.93, 0.0),
    3: (0.0, 0.63, 0.9),
    4: (0.75, 0.58, 0.75),  # purple is unseen: an unknown color
}
"""Fabrary's dot colors (RGB 0-1), as read from a dot-style export."""
MATCHUP = ["# Boltyn", "Go first", "60 cards in deck"]


def dots_after(
    page: PdfPage,
    line: int,
    count: int,
    color: tuple[float, ...] | None = None,
    *,
    spacing: tuple[float, float] = (3.2, DOT_GAP),
) -> PdfPage:
    """Add ``count`` dots after the end of left-column line ``line``.

    Lines are numbered from 0 as passed to ``matchup_page``. ``spacing`` is
    the gap before the first dot and the gap between dots.
    """
    shift, gap = spacing
    top = 93.0 + 13.0 * line
    end = max(w.x1 for w in page.words if w.top == top and w.x0 < WIDTH / 2)
    start = end + shift
    dots = tuple(
        PdfDot(
            x0=start + index * (DOT + gap),
            x1=start + index * (DOT + gap) + DOT,
            top=top + 2.0,
            bottom=top + 2.0 + DOT,
            color=COLORS[count] if color is None else color,
        )
        for index in range(count)
    )
    return page._replace(dots=page.dots + dots)


def dotted(lines: list[str], *dots: tuple[int, int]) -> PdfPage:
    """Return a matchup page with ``(line, count)`` dots after its lines."""
    page = matchup_page(lines)
    for line, count in dots:
        page = dots_after(page, line, count)
    return page


def test_dot_style_pdf_parses_like_the_text_style(
    cindra_dots_pdf_path: Path, cindra_pdf_path: Path, pdf_export: PdfExport
) -> None:
    """The same deck exported with pitch dots gives the same export."""
    dots = pdf_export(cindra_dots_pdf_path)
    assert dots == pdf_export(cindra_pdf_path)
    pitches = Counter(
        change.key.pitch for matchup in dots.matchups for change in matchup.changes
    )
    assert pitches == Counter({Pitch.RED: 15, Pitch.BLUE: 1})


def test_dots_and_images_are_read(
    cindra_dots_pdf_path: Path, cindra_pdf_path: Path
) -> None:
    """Dots are small filled circles; page 1's images are the heading icons."""
    pages = read_pdf_pages(cindra_dots_pdf_path)
    assert [len(page.dots) for page in pages] == [0, 0, 18]
    assert Counter(dot.color for dot in pages[2].dots) == Counter(
        {COLORS[1]: 15, COLORS[3]: 3}
    )
    assert len(pages[0].images) == 4
    assert [len(page.dots) for page in read_pdf_pages(cindra_pdf_path)] == [0, 0, 0]


def _circle(x: float, y: float, size: float) -> str:
    """Return a PDF path drawing a circle of diameter ``size`` (4 Beziers)."""
    r = size / 2
    k = r * 0.5523
    cx, cy = x + r, y + r
    return (
        f"{cx - r} {cy} m {cx - r} {cy + k} {cx - k} {cy + r} {cx} {cy + r} c "
        f"{cx + k} {cy + r} {cx + r} {cy + k} {cx + r} {cy} c "
        f"{cx + r} {cy - k} {cx + k} {cy - r} {cx} {cy - r} c "
        f"{cx - k} {cy - r} {cx - r} {cy - k} {cx - r} {cy} c"
    )


def _pdf_drawing(content: str) -> bytes:
    """Return a one-page PDF whose page draws ``content``."""
    data = content.encode("latin-1")
    return (
        b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
        b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 595.28 841.89]"
        b"/Contents 4 0 R>>endobj\n"
        + f"4 0 obj<</Length {len(data)}>>stream\n".encode()
        + data
        + b"\nendstream endobj\ntrailer<</Root 1 0 R/Size 5>>\n%%EOF\n"
    )


def test_only_small_filled_circles_are_dots() -> None:
    content = " ".join(
        [
            f"0.81 0.07 0.07 rg {_circle(100, 700, DOT)} f",
            f"0.5 g {_circle(110, 700, DOT)} f",  # gray: one component
            f"0 0 1 RG {_circle(120, 700, DOT)} S",  # outline only
            f"0 1 0 rg {_circle(130, 600, 40)} f",  # too big
            f"0 1 1 0 k {_circle(140, 700, DOT)} f",  # CMYK: four components
            f"/Pattern cs /P1 scn {_circle(150, 700, DOT)} f",  # no color values
            "q 50 0 0 10 200 600 cm BI /W 1 /H 1 /CS /G /BPC 8 ID \xff EI Q",
        ]
    )
    (page,) = read_pdf_pages(_pdf_drawing(content))
    top = 841.89 - 700 - DOT
    assert [(dot.x0, dot.x1, dot.color) for dot in page.dots] == [
        (100.0, 104.5, COLORS[1]),
        (110.0, 114.5, (0.5,)),
        (140.0, 144.5, (0.0, 1.0, 1.0, 0.0)),
        (150.0, 154.5, ()),
    ]
    assert [dot.top for dot in page.dots] == pytest.approx([top] * 4)
    (image,) = page.images
    assert (image.x0, image.x1) == (200.0, 250.0)
    assert (image.top, image.bottom) == pytest.approx((231.89, 241.89))


def test_dots_give_the_pitch() -> None:
    page = dotted(
        [
            *MATCHUP,
            "+1x Sink Below",
            "+2x Glistening Steelblade",
            "-3x Haze Bending",
            "-1x Helm",
            "+1x Enlightened Strike",
            "note",
        ],
        (3, 1),
        (4, 2),
        (5, 3),
        (7, 1),
    )
    (boltyn,) = parse_pdf_pages([sheet(), page]).matchups
    assert [(change.key, change.delta) for change in boltyn.changes] == [
        (CardKey("Sink Below", Pitch.RED), 1),
        (CardKey("Glistening Steelblade", Pitch.YELLOW), 2),
        (CardKey("Haze Bending", Pitch.BLUE), -3),
        (CardKey("Helm"), -1),
        (CardKey("Enlightened Strike", Pitch.RED), 1),
    ]
    assert boltyn.note == "note"


def test_dots_right_after_the_name_and_in_the_right_column() -> None:
    """The first dot may touch the text; right-column dots go to that column."""
    page = matchup_page(
        [*MATCHUP, "+1x Avast Ye!"],
        ("# Kano", "No preference", "60 cards in deck", "-1x Sink Below"),
    )
    page = dots_after(page, 3, 3, spacing=(-1.5, DOT_GAP))
    top = 93.0 + 13.0 * 3
    right = [w for w in page.words if w.top == top and w.x0 > WIDTH / 2]
    start = right[-1].x1 + 3.0
    dot = PdfDot(start, start + DOT, top + 2.0, top + 2.0 + DOT, COLORS[1])
    page = page._replace(dots=(*page.dots, dot))
    boltyn, kano = parse_pdf_pages([sheet(), page]).matchups
    assert boltyn.changes[0].key == CardKey("Avast Ye!", Pitch.BLUE)
    assert kano.changes[0].key == CardKey("Sink Below", Pitch.RED)


def test_dots_placed_from_a_kerned_width_estimate() -> None:
    """Fabrary places the dots from an estimated width: they may overlap the text.

    Measured gaps run from 3.2 pt down to 0.6 pt; a name with more kerning
    pairs could put the first dot inside its last word, which is accepted.
    """
    page = dotted([*MATCHUP, "+3x Warmonger's Diplomacy"])
    page = dots_after(page, 3, 3, spacing=(-6.0, DOT_GAP))
    (boltyn,) = parse_pdf_pages([sheet(), page]).matchups
    assert boltyn.changes[0].key == CardKey("Warmonger's Diplomacy", Pitch.BLUE)


def test_purple_dots() -> None:
    """Four dots are purple; the purple card with three blue dots is too."""
    page = dotted(
        [
            *MATCHUP,
            "+1x Soul of Existence",
            "-1x Soul of Existence",
            "+1x Foo",
            "+1x Bar",
        ],
        (3, 4),
        (4, 3),
    )
    # Unknown colors, or not RGB: the number of dots decides.
    page = dots_after(page, 5, 1, (0.2, 0.3, 0.4))
    page = dots_after(page, 6, 2, (0.0, 1.0, 1.0, 0.0))
    (boltyn,) = parse_pdf_pages([sheet(), page]).matchups
    assert [change.key for change in boltyn.changes] == [
        CardKey("Soul of Existence", Pitch.PURPLE),
        CardKey("Soul of Existence", Pitch.PURPLE),
        CardKey("Foo", Pitch.RED),
        CardKey("Bar", Pitch.YELLOW),
    ]


def _five(page: PdfPage) -> PdfPage:
    return dots_after(page, 3, 5, COLORS[3])


def _red_pair(page: PdfPage) -> PdfPage:
    return dots_after(page, 3, 2, COLORS[1])


def _blue_one(page: PdfPage) -> PdfPage:
    return dots_after(page, 3, 1, COLORS[3])


def _mixed(page: PdfPage) -> PdfPage:
    page = dots_after(page, 3, 1, COLORS[2])
    return dots_after(page, 3, 1, COLORS[1], spacing=(3.2 + DOT + DOT_GAP, DOT_GAP))


def _inside(page: PdfPage) -> PdfPage:
    return dots_after(page, 3, 2, spacing=(-17.0, DOT_GAP))


def _spread(page: PdfPage) -> PdfPage:
    return dots_after(page, 3, 2, spacing=(3.2, 10.0))


def _one(page: PdfPage) -> PdfPage:
    return dots_after(page, 3, 1)


@pytest.mark.parametrize(
    ("change", "add", "problem"),
    [
        ("+1x Foo", _five, "5 dots (expected 1 to 4)"),
        ("+1x Foo", _red_pair, "2 dots (pitch 2, yellow) drawn in red"),
        ("+1x Foo", _blue_one, "1 dot (pitch 1, red) drawn in blue"),
        ("+1x Foo", _mixed, "they have different colors"),
        ("+1x Foo", _inside, "they are not after the card name"),
        ("+1x Foo", _spread, "they are not in one row"),
        ("+1x Foo (Red)", _one, "it has both a color word and pitch dots"),
    ],
)
def test_bad_dots_fail(
    change: str, add: Callable[[PdfPage], PdfPage], problem: str
) -> None:
    page = add(matchup_page([*MATCHUP, change]))
    assert errors_of([sheet(), page]) == (
        (
            f"page 2, left column, line 4: matchup 'Boltyn': change line "
            f"{change!r}: cannot read its pitch dots: {problem}; print the registration sheet again from Fabrary"
        ),
    )


def test_dots_off_change_lines_fail() -> None:
    page = dotted([*MATCHUP, "+1x Foo", "a note"], (1, 1), (4, 2))
    stray = PdfDot(100.0, 104.5, 500.0, 504.5, COLORS[1])
    page = page._replace(dots=(*page.dots, stray))
    again = "(unknown layout); print the registration sheet again from Fabrary"
    off = "which is not a change line"
    assert errors_of([sheet(), page]) == (
        f"page 2: pitch dots next to no text line {again}",
        f"page 2, left column, line 2: pitch dots on 'Go first', {off} {again}",
        f"page 2, left column, line 5: pitch dots on 'a note', {off} {again}",
    )


def test_dots_on_the_sheet_fail() -> None:
    page = sheet()._replace(dots=(PdfDot(100.0, 104.5, 300.0, 304.5, COLORS[1]),))
    assert errors_of([page]) == (
        (
            "page 1: pitch dots on the decklist (unknown layout); print the registration sheet again from Fabrary"
        ),
    )


CHANGE_IMAGE = PdfImage(48.2, 147.7, 130.0, 144.8)
"""A name image on the left column's line 3 (the change line after ``MATCHUP``)."""


def image_line_page(line: str, image: PdfImage = CHANGE_IMAGE) -> PdfPage:
    """Return a matchup page whose change line ``"+1x (Yellow)"`` ends in the image.

    The count is drawn first, then the image, then the color word after the
    image (as Fabrary does); a line of just the count has no color word.
    """
    count, _, color = line.partition(" ")
    page = matchup_page([*MATCHUP, count])._replace(images=(image,))
    if color:
        word = PdfWord(
            color, image.x1 + 3.0, image.x1 + 3.0 + CHAR * len(color), 132.0, 10.0
        )
        page = page._replace(words=(*page.words, word))
    return page


def pictured_changes(*lines: str, image: PdfImage = CHANGE_IMAGE) -> tuple:
    """Return the pictured changes of ``MATCHUP`` plus one change line with an image."""
    (line,) = lines
    export = parse_pdf_pages([sheet(), image_line_page(line, image)])
    (matchup,) = export.matchups
    assert not matchup.changes
    return matchup.pictured


@pytest.mark.parametrize(
    ("line", "pitch", "action"),
    [
        ("+1x (Yellow)", Pitch.YELLOW, ChangeAction.ADD),
        ("-1x", Pitch.WHITE, ChangeAction.REMOVE),
    ],
)
def test_name_image_on_a_change_line_is_kept(
    line: str, pitch: Pitch, action: ChangeAction
) -> None:
    """Count, sign and color are read; the name stays an image (box, no reading yet)."""
    (change,) = pictured_changes(line)
    assert (change.count, change.action, change.pitch) == (1, action, pitch)
    assert change.image_box == (48.2, 147.7, 130.0, 144.8)
    assert change.where == "page 2, left column, line 4"
    assert change.image_text is None


def test_name_image_on_a_change_line_reads_dots() -> None:
    page = image_line_page("+2x")
    page = dots_after(
        page, 3, 2, COLORS[2], spacing=(CHANGE_IMAGE.x1 - 43.0 + 3.2, DOT_GAP)
    )
    (matchup,) = parse_pdf_pages([sheet(), page]).matchups
    (change,) = matchup.pictured
    assert (change.count, change.pitch) == (2, Pitch.YELLOW)


@pytest.mark.parametrize("line", ["+1x Boltyn", "+1x Boltyn (Red)", "+1x 2"])
def test_name_image_with_other_text_fails(line: str) -> None:
    """A line mixing name text and an image, or an odd color, fails loudly."""
    page = matchup_page([*MATCHUP, line])._replace(images=(CHANGE_IMAGE,))
    (error,) = errors_of([sheet(), page])
    assert error.startswith("page 2, left column, line 4: ")
    assert "expected '+Nx' or '-Nx' and then one image" in error


def test_unknown_color_word_after_the_name_image_fails() -> None:
    (error,) = errors_of([sheet(), image_line_page("+1x (Mauve)")])
    assert "unknown color word 'Mauve'" in error


def test_color_word_before_the_name_image_fails() -> None:
    """The color word (or dots) comes after the image, not before it."""
    page = matchup_page([*MATCHUP, "+1x (Yellow)"])._replace(images=(CHANGE_IMAGE,))
    (error,) = errors_of([sheet(), page])
    assert "the color word is not after the card name image" in error


def test_dots_before_the_name_image_fail() -> None:
    page = matchup_page([*MATCHUP, "+2x"])._replace(images=(CHANGE_IMAGE,))
    page = dots_after(page, 3, 2, COLORS[2])  # right after the count, before the image
    (error,) = errors_of([sheet(), page])
    assert "they are not after the card name" in error


def test_name_image_before_the_count_ends_fails() -> None:
    early = CHANGE_IMAGE._replace(x0=30.0)
    (error,) = errors_of([sheet(), image_line_page("-1x", early)])
    assert "the image starts before the count ends" in error


@pytest.mark.parametrize("line", [0, 1, 2])
def test_image_on_a_line_that_is_no_change_line_fails(line: int) -> None:
    """An image on the name, turn order or size line is an unknown layout."""
    top = 93.0 + 13.0 * line
    image = CHANGE_IMAGE._replace(top=top - 2.0, bottom=top + 10.0)
    page = matchup_page(MATCHUP)._replace(images=(image,))
    (error,) = errors_of([sheet(), page])
    assert f"line {line + 1}: an image on " in error
    assert "which is not a change line" in error


def test_image_on_a_note_line_fails() -> None:
    top = 93.0 + 13.0 * 4
    image = CHANGE_IMAGE._replace(top=top - 2.0, bottom=top + 10.0)
    page = matchup_page([*MATCHUP, "+1x", "a note"])._replace(images=(image,))
    errors = errors_of([sheet(), page])
    assert any("an image on 'a note', which is not a change line" in e for e in errors)


def test_image_next_to_no_line_fails() -> None:
    floating = CHANGE_IMAGE._replace(top=400.0, bottom=414.8)
    page = matchup_page(MATCHUP)._replace(images=(floating,))
    (error,) = errors_of([sheet(), page])
    assert error.startswith("page 2: an image next to no text line")


def test_two_images_on_a_change_line_fail() -> None:
    other = CHANGE_IMAGE._replace(x0=150.0, x1=200.0)
    page = matchup_page([*MATCHUP, "+1x"])._replace(images=(CHANGE_IMAGE, other))
    (error,) = errors_of([sheet(), page])
    assert error.startswith("page 2, left column, line 4: ")


def test_name_image_running_into_the_next_column_fails() -> None:
    wide = CHANGE_IMAGE._replace(x1=320.0)
    page = matchup_page([*MATCHUP, "+1x"], ("# Other", *MATCHUP[1:]))._replace(
        images=(wide,)
    )
    (error,) = errors_of([sheet(), page])
    assert "runs into the next column" in error


NAME_IMAGES = {
    "2 Total Pitch 2": "4 Total Pitch 2",
    "2 Total Weapon / Equipment": "3 Total Weapon / Equipment",
    "Total cards: 12": "Total cards: 15",
}
"""Totals for the sheet with ``NAME_IMAGE_ROWS``."""
NAME_IMAGE_TOPS = (160.0, 308.0, 326.0)
NAME_IMAGE_ROWS: tuple[Row, ...] = tuple(
    (top, [(205.7, "1")]) for top in NAME_IMAGE_TOPS
)
"""A lone count in the equipment table and two in the yellow column."""


def name_images(page: PdfPage) -> PdfPage:
    """Add the images of the names of ``NAME_IMAGE_ROWS``."""
    images = tuple(
        PdfImage(223.4, 322.9, top - 2.8, top + 12.0) for top in NAME_IMAGE_TOPS
    )
    return page._replace(images=page.images + images)


def test_names_printed_as_images_on_the_sheet() -> None:
    page = name_images(sheet(NAME_IMAGES, NAME_IMAGE_ROWS))
    export = parse_pdf_pages([page])
    pictured = [line for line in export.lines if line.name_as_image]
    assert [(line.name, line.count, line.column, line.line) for line in pictured] == [
        ("", 1, SheetColumn.EQUIPMENT, 7),
        ("", 1, SheetColumn.YELLOW, 12),
        ("", 1, SheetColumn.YELLOW, 13),
    ]
    assert not export.warnings  # never merged
    assert sum(line.count for line in export.lines) == 15
    assert [line.image_box for line in pictured] == [
        (223.4, 322.9, top - 2.8, top + 12.0) for top in NAME_IMAGE_TOPS
    ]
    assert all(line.image_box is None for line in export.lines if line.name)
    zero = tuple(w._replace(text="0") if w.top == 160.0 else w for w in page.words)
    errors = errors_of([page._replace(words=zero)])
    assert "page 1, line 7: count must be at least 1: '0'" in errors


@pytest.mark.parametrize(
    "image",
    [
        PdfImage(393.4, 492.9, 305.2, 320.0),  # in the next column
        PdfImage(223.4, 322.9, 330.0, 344.8),  # on another line
        PdfImage(260.0, 360.0, 305.2, 320.0),  # too far from the count
    ],
)
def test_lone_count_without_its_image_fails(image: PdfImage) -> None:
    swap = {"2 Total Pitch 2": "3 Total Pitch 2", "Total cards: 12": "Total cards: 13"}
    page = sheet(swap, ((308.0, [(205.7, "1")]),))._replace(images=(image,))
    assert "page 1, line 11: cannot parse '1'" in errors_of([page])


def _read_as(pdf: FabraryPdfExport, reading: str) -> FabraryPdfExport:
    """Return ``pdf`` with every yellow image name read as ``reading``."""
    lines = tuple(
        line.model_copy(update={"image_text": reading})
        if line.name_as_image and line.column is SheetColumn.YELLOW
        else line
        for line in pdf.lines
    )
    return pdf.model_copy(update={"lines": lines})


IMAGE_TEXT_EXPORT = """Name: X
Hero: Dorinthea Ironsong
Format: Classic Constructed

Arena cards
1x Dawnblade
1x Helm
1x Twelve Petal Kāṣāya

Deck cards
3x Foo (red)
2x Bar (yellow)
1x Baz (blue)
1x Qux (red)
3x Foo (blue)
2x Riches of Trōpal-Dhani (yellow)
1x Tremor of íArathael (yellow)
1x Potion of Déjà Vu (blue)
"""
"""Matches the ``NAME_IMAGES`` sheet with Tremor and Potion printed as text."""


def test_image_name_compared_with_the_card_list_txt() -> None:
    """Text names the PDF font can print (é, í) are never image candidates."""
    rows = (
        *NAME_IMAGE_ROWS,
        (344.0, [(205.7, "1 Tremor of íArathael")]),
        (344.0, [(375.8, "1 Potion of Déjà Vu")]),
    )
    swap = {
        **NAME_IMAGES,
        "2 Total Pitch 2": "5 Total Pitch 2",
        "4 Total Pitch 3": "5 Total Pitch 3",
        "Total cards: 12": "Total cards: 17",
    }
    pdf = parse_pdf_pages([name_images(sheet(swap, rows))])
    text = parse_text_export(IMAGE_TEXT_EXPORT)
    # Unread (no OCR): the one such text name of the pitch, Tremor excluded.
    assert compare_decklists(pdf, text).matches
    assert compare_decklists(_read_as(pdf, "Riches of Tropal-Dhani"), text).matches
    misread = compare_decklists(_read_as(pdf, "Riches of Tropal-Dhanu"), text)
    unread = f"{IMAGE_NAME.removesuffix(')')} reading 'Riches of Tropal-Dhanu')"
    assert misread.messages() == (
        f"{unread} (yellow): decklist registration pdf 2, card list txt 0",
        "Riches of Trōpal-Dhani (yellow): decklist registration pdf 0, card list txt 2",
    )
    other = IMAGE_TEXT_EXPORT.replace(
        "2x Riches of Trōpal-Dhani (yellow)",
        "1x Riches of Trōpal-Dhani (yellow)\n1x Ōna (yellow)",
    )
    assert compare_decklists(pdf, parse_text_export(other)).messages() == (
        f"{IMAGE_NAME} (yellow): decklist registration pdf 2, card list txt 0",
        "Riches of Trōpal-Dhani (yellow): decklist registration pdf 0, card list txt 1",
        "Ōna (yellow): decklist registration pdf 0, card list txt 1",
    )
    read = compare_decklists(_read_as(pdf, "Riches of Tropal-Dhani"), text)
    assert read.matches


# --- Denser matchup grid and color words glued to the name ---------------------------

DENSE = (28.3, 213.5, 398.7)
"""Where the three columns of Fabrary's "denser matchup grid" start (points)."""
DENSE_DOT = 4.54
DENSE_DOT_GAP = 1.98
"""Dot size and spacing measured on a dense-grid export (the same as standard)."""


def dense_page(*columns: list[str], heading: bool = True) -> PdfPage:
    """Return a dense-grid matchup page (body 9 pt, names 14 pt).

    Lines starting with ``# `` are names; a removal line starts 2.1 points
    right of its column, as in the real export.
    """
    words: list[PdfWord] = []
    if heading:
        words += cell(221.1, 38.4, "Matchup configurations", 16.0)
        words += cell(210.8, 57.6, "(Relative to default deck configuration)", 11.0)
    for x, lines in zip(DENSE, columns, strict=False):
        for number, line in enumerate(lines):
            name = line.startswith("# ")
            text = line.removeprefix("# ")
            shift = 2.1 if text.startswith("-") else 0.0
            words += cell(x + shift, 93.0 + 13.0 * number, text, 14.0 if name else 9.0)
    return PdfPage(WIDTH, tuple(words))


def dense_dots(page: PdfPage, column: int, line: int, count: int) -> PdfPage:
    """Add ``count`` dots (measured size and spacing) after a dense-grid line."""
    top = 93.0 + 13.0 * line
    end = max(
        word.x1
        for word in page.words
        if word.top == top and DENSE[column] - 3 <= word.x0 < DENSE[column] + 180
    )
    start = end + 3.0
    step = DENSE_DOT + DENSE_DOT_GAP
    dots = tuple(
        PdfDot(
            start + index * step,
            start + index * step + DENSE_DOT,
            top + 1.6,
            top + 1.6 + DENSE_DOT,
            COLORS[count],
        )
        for index in range(count)
    )
    return page._replace(dots=page.dots + dots)


def test_dense_grid() -> None:
    """Three columns; blocks read row by row, a block continues on the next page."""
    first = dense_page(
        [
            "# Aggro",
            "No preference",
            "63 cards in deck",
            "Cards unchanged",
            "# Betsy",
            "Go first",
            "62 cards in deck",
            "+2x Astral Etchings",
            "-1x Balance of Justice",
        ],
        [
            "# Arakni, Huntsman",
            "Go second",
            "67 cards in deck",
            "+1x Enigma Chimera",
            "-2x Enlightened Strike",
            "You want to go 2nd. Block them on",
            "turn one. Mask of momentum.",
        ],
        [
            "# Arakni,",
            "# Marionette",
            "No preference",
            "59 cards in deck",
            "+1x Enigma Chimera",
            "-1x Iris of Reality",
        ],
    )
    first = dense_dots(first, 0, 7, 1)
    first = dense_dots(first, 1, 3, 3)
    first = dense_dots(first, 1, 4, 1)
    first = dense_dots(first, 2, 4, 3)
    second = dense_page(
        ["# Zyggy", "No preference", "66 cards in deck", "+1x Pierce Reality"],
        [],
        ["-3x Shimmers of Silver", "1st bring pierce"],
        heading=False,
    )
    second = dense_dots(second, 0, 3, 3)
    second = dense_dots(second, 2, 0, 3)
    matchups = parse_pdf_pages([sheet(), first, second]).matchups
    assert [matchup.name for matchup in matchups] == [
        "Aggro",
        "Arakni, Huntsman",
        "Arakni, Marionette",
        "Betsy",
        "Zyggy",
    ]
    aggro, huntsman, marionette, betsy, zyggy = matchups
    assert (aggro.deck_size, aggro.changes, aggro.note) == (63, (), "")
    assert huntsman.turn_order is PdfTurnOrder.SECOND
    assert [(change.key, change.delta) for change in huntsman.changes] == [
        (CardKey("Enigma Chimera", Pitch.BLUE), 1),
        (CardKey("Enlightened Strike", Pitch.RED), -2),
    ]
    # The first line is full: the next word would pass the 168.2 pt column.
    assert (
        huntsman.note == "You want to go 2nd. Block them on turn one. Mask of momentum."
    )
    assert [(change.key, change.delta) for change in marionette.changes] == [
        (CardKey("Enigma Chimera", Pitch.BLUE), 1),
        (CardKey("Iris of Reality"), -1),
        (CardKey("Shimmers of Silver", Pitch.BLUE), -3),
    ]
    assert marionette.note == "1st bring pierce"
    assert [(change.key, change.delta) for change in betsy.changes] == [
        (CardKey("Astral Etchings", Pitch.RED), 2),
        (CardKey("Balance of Justice"), -1),
    ]
    assert zyggy.changes[0].key == CardKey("Pierce Reality", Pitch.BLUE)


def test_dense_grid_with_one_column_wraps_notes_at_its_width() -> None:
    """Only the first column has names: the 9 pt body still means the dense grid."""
    note = ["You want to go 2nd. Block them on", "turn one. Mask of momentum."]
    head = ["# Arakni, Huntsman", "Go second", "60 cards in deck"]
    (huntsman,) = parse_pdf_pages([sheet(), dense_page([*head, *note])]).matchups
    assert huntsman.note == " ".join(note)
    # The same lines at the normal grid's 10 pt keep the short line's break.
    (normal,) = parse_pdf_pages([sheet(), matchup_page([*head, *note])]).matchups
    assert normal.note == "\n".join(note)


def test_dense_grid_errors_name_the_column() -> None:
    page = dense_page(
        ["# Aggro", "No preference", "63 cards in deck"],
        ["# Betsy", "60 cards in deck"],
        ["# Fang", "Go second", "60 cards in deck", "+1x"],
    )
    assert errors_of([sheet(), page]) == (
        (
            "page 2, middle column, line 2: matchup 'Betsy': expected a turn order "
            "(Go first, Go second or No preference), found '60 cards in deck'"
        ),
        (
            "page 2, right column, line 4: matchup 'Fang': cannot parse change line "
            "'+1x' (expected '+Nx Name (Color)' or '-Nx Name', N at least 1)"
        ),
    )


NO_GRID = (
    "which fits neither of Fabrary's matchup grids (2 or 3 columns): unknown layout; "
    "print the registration sheet again from Fabrary"
)


def with_names(page: PdfPage, *xs: float) -> PdfPage:
    """Add a matchup name starting at each x on the first row of names."""
    words = [word for x in xs for word in cell(x, 93.0, "Kano", 14.0)]
    return page._replace(words=page.words + tuple(words))


def test_more_than_three_columns_fail() -> None:
    page = with_names(matchup_page(MATCHUP), 170.0, 306.1, 450.0)
    assert errors_of([sheet(), page]) == (
        (
            "page 2: matchup names start at x = 28.3, 170.0, 306.1, 450.0 pt here, "
            f"{NO_GRID}"
        ),
    )


@pytest.mark.parametrize("xs", [(150.0,), (213.5, 306.1), (306.1, 398.7)])
def test_names_off_the_grid_fail(xs: tuple[float, ...]) -> None:
    """Starts must be where a 2- or 3-column grid puts its columns."""
    page = with_names(matchup_page(MATCHUP), *xs)
    places = ", ".join(f"{x:.1f}" for x in (28.3, *xs))
    assert errors_of([sheet(), page]) == (
        f"page 2: matchup names start at x = {places} pt here, {NO_GRID}",
    )


def test_pages_of_different_grids_fail() -> None:
    """A standard page and a dense page together fit no grid: the second fails."""
    standard = matchup_page(MATCHUP, ("# Kano", "Go first", "60 cards in deck"))
    dense = dense_page(
        ["# Lyath", "Go first", "60 cards in deck"],
        ["# Rhinar", "Go first", "60 cards in deck"],
        heading=False,
    )
    assert errors_of([sheet(), standard, dense]) == (
        (
            "page 3: matchup names start at x = 28.3, 213.5 pt here and at x = "
            f"28.3, 306.1 pt on page 2, {NO_GRID}"
        ),
    )


def test_line_running_into_the_next_column_fails() -> None:
    page = dense_page(
        ["# Aggro", "Go first", "60 cards in deck", "+1x Foo"],
        ["# Betsy", "Go first", "60 cards in deck"],
    )
    top = 93.0 + 13.0 * 3
    page = page._replace(words=(*page.words, PdfWord("Hell", 195.0, 220.0, top, 9.0)))
    assert errors_of([sheet(), page]) == (
        (
            "page 2, left column, line 4: '+1x Foo Hell' runs into the next column "
            "(unknown layout); print the registration sheet again from Fabrary"
        ),
    )


def test_two_columns_of_a_dense_grid_are_left_and_middle() -> None:
    """With two matchups the dense grid has two columns; labels follow the x."""
    page = dense_page(["# Aggro", "Go first", "60 cards in deck"], ["# Betsy"])
    assert errors_of([sheet(), page])[0].startswith("page 2, middle column, line 1:")


def test_color_word_glued_to_the_name() -> None:
    """The color word may follow the name without a space ("Ye!(Blue)")."""
    page = matchup_page(
        [
            *MATCHUP,
            "-1x Avast Ye!(Blue)",
            "+2x Hunter or Hunted?(Red)",
            "+1x Olé(Yellow)",
            "+1x Soul of Existence(Purple)",
            "+1x Soul of Existence(Blue)",
            "+1x Sink Below (red)",
            "+1x Foo(Green)",
            "+1x Bar(Blue",
        ]
    )
    (boltyn,) = parse_pdf_pages([sheet(), page]).matchups
    assert [change.key for change in boltyn.changes] == [
        CardKey("Avast Ye!", Pitch.BLUE),
        CardKey("Hunter or Hunted?", Pitch.RED),
        CardKey("Olé", Pitch.YELLOW),
        CardKey("Soul of Existence", Pitch.PURPLE),
        CardKey("Soul of Existence", Pitch.PURPLE),
        CardKey("Sink Below", Pitch.RED),
        # Not a color: the text stays the name (an unknown card later).
        CardKey("Foo(Green)"),
        CardKey("Bar(Blue"),
    ]


def test_glued_color_word_and_dots_fail() -> None:
    page = dots_after(matchup_page([*MATCHUP, "+1x Foo(Red)"]), 3, 1)
    (error,) = errors_of([sheet(), page])
    assert error.endswith(
        "cannot read its pitch dots: it has both a color word and pitch dots; "
        "print the registration sheet again from Fabrary"
    )


# --- A hero name printed as an image ----------------------------------------------

HERO_IMAGE = PdfImage(64.4, 159.7, 113.0, 127.7)
"""An image on the Hero row (top 116, 10.5 pt) after the "Hero" label."""


def test_hero_image_is_kept() -> None:
    """A Hero field with an image and no text is a pictured hero with its box."""
    page = sheet({"Dorinthea Ironsong": ""})._replace(images=(HERO_IMAGE,))
    export = parse_pdf_pages([page])
    assert export.hero == ""
    assert export.hero_image_box == (64.4, 159.7, 113.0, 127.7)
    assert export.hero_image_text is None


def test_image_elsewhere_in_the_header_is_not_the_hero() -> None:
    """Only an image on the Hero row counts; the field is still empty without one."""
    elsewhere = PdfImage(64.4, 159.7, 60.0, 80.0)
    page = sheet({"Dorinthea Ironsong": ""})._replace(images=(elsewhere,))
    assert errors_of([page]) == ("page 1, line 5: empty Hero field",)


def test_hero_image_with_text_fails() -> None:
    page = sheet()._replace(images=(HERO_IMAGE,))
    (error,) = errors_of([page])
    assert error.startswith("page 1, line 5: the Hero field holds an image")


def test_image_right_of_event_is_not_the_hero() -> None:
    """The hero image is bounded like the hero text: it must start before "Event"."""
    beyond = HERO_IMAGE._replace(x0=300.0, x1=380.0)
    page = sheet({"Dorinthea Ironsong": ""})._replace(images=(beyond,))
    assert errors_of([page]) == ("page 1, line 5: empty Hero field",)


CUT_NAME = "Time Flies When You're Havi..."


def test_cut_change_name_with_a_color_word_is_kept_as_printed() -> None:
    """The dots stay in the name; the color word gives the pitch."""
    page = matchup_page([*MATCHUP, f"-1x {CUT_NAME} (red)"])
    (matchup,) = parse_pdf_pages([sheet(), page]).matchups
    (change,) = matchup.changes
    assert change.key == CardKey(CUT_NAME, Pitch.RED)
    assert change.action is ChangeAction.REMOVE


def test_cut_change_name_with_pitch_dots_is_kept_as_printed() -> None:
    page = dots_after(matchup_page([*MATCHUP, f"-1x {CUT_NAME}"]), 3, 1)
    (matchup,) = parse_pdf_pages([sheet(), page]).matchups
    (change,) = matchup.changes
    assert change.key == CardKey(CUT_NAME, Pitch.RED)


# --- Goldfin Harpoon: a yellow card that pitches for 0, printed under yellow -------------


def test_goldfin_harpoon_in_the_yellow_column_is_pitchless() -> None:
    """The yellow column means ``Pitch.WHITE`` for the named card only."""
    export = parse_pdf_pages([sheet({"2 Bar": "2 Goldfin Harpoon"})])
    columns = {line.name: line.column for line in export.lines}
    assert columns["Goldfin Harpoon"] is SheetColumn.YELLOW_PITCHLESS
    assert SheetColumn.YELLOW_PITCHLESS.pitches == (Pitch.WHITE,)
    assert columns["Qux"] is SheetColumn.WHITE_OR_RED
    other = parse_pdf_pages([sheet({"2 Bar": "2 Cure-All Elixir"})])
    assert {line.name: line.column for line in other.lines}["Cure-All Elixir"] is (
        SheetColumn.YELLOW
    )


def test_goldfin_harpoon_in_change_lines() -> None:
    page = matchup_page(
        [
            *MATCHUP,
            "+1x Goldfin Harpoon (Yellow)",
            "-1x Goldfin Harpoon",
            "-1x Cure-All Elixir (Yellow)",
        ]
    )
    (boltyn,) = parse_pdf_pages([sheet(), page]).matchups
    assert [change.key for change in boltyn.changes] == [
        CardKey("Goldfin Harpoon", Pitch.WHITE),
        CardKey("Goldfin Harpoon", Pitch.WHITE),
        CardKey("Cure-All Elixir", Pitch.YELLOW),
    ]


def test_goldfin_harpoon_with_yellow_dots() -> None:
    page = dotted(
        [*MATCHUP, "-1x Goldfin Harpoon", "-1x Cure-All Elixir"], (3, 2), (4, 2)
    )
    (boltyn,) = parse_pdf_pages([sheet(), page]).matchups
    assert [change.key for change in boltyn.changes] == [
        CardKey("Goldfin Harpoon", Pitch.WHITE),
        CardKey("Cure-All Elixir", Pitch.YELLOW),
    ]
