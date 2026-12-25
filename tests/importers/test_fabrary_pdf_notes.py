"""A registration pdf note's soft wraps and kept line breaks (``pdf/notes.py``).

The unit tests place lines like Fabrary does: 13.04 pt apart, words 0.25 em
apart, ``CHAR`` points per character, in the normal grid (10 pt text, 260.8 pt
columns) and the dense one (9 pt, 168.2 pt). The fixture tests read real
exports of both modes.
"""

import re
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.importers.fabrary.pdf import (
    FabraryPdfError,
    read_pdf_pages,
)
from fab_sideboard_companion.importers.fabrary.pdf.grid import matchup_lines
from fab_sideboard_companion.importers.fabrary.pdf.notes import join_note_lines
from fab_sideboard_companion.importers.fabrary.pdf.words import (
    MATCHUP_HEADING,
    Errors,
    Line,
    join_words,
    word_rows,
)

if TYPE_CHECKING:
    from tests.importers.conftest import PdfExport

CHAR = 5.0
STEP = 13.04
START = 28.35
GRIDS = {"normal": (10.0, 260.84), "dense": (9.0, 168.23)}
"""Font size and wrap width of each grid."""
FABRARY_DIR = Path(__file__).parents[1] / "fixtures" / "fabrary"
CHANGE = re.compile(r"[+-][0-9]+\s*x", re.IGNORECASE)


def line(
    text: str, number: int, size: float, *, indent: float = 0.0, page: int = 2
) -> Line:
    """Return a note line of ``text`` on line ``number`` of a column."""
    words = text.split()
    x0 = START + indent
    space = 0.25 * size
    x1 = x0 + CHAR * sum(len(word) for word in words) + space * (len(words) - 1)
    first_end = x0 + CHAR * len(words[0])
    top = 100.0 + STEP * number
    return Line(
        page, 0, "left column", number, top, size, text, first_end, 0.0, (), (), x0, x1
    )


def fill(size: float, width: float, word: str = "word") -> str:
    """Return a line of ``word``s as full as fits ``width`` (one more would not)."""
    words = [word]
    step = CHAR * len(word) + 0.25 * size
    while CHAR * len(word) + step * len(words) <= width:
        words.append(word)
    return " ".join(words)


def join(lines: list[Line], width: float) -> str:
    return join_note_lines(lines, START, width)


@pytest.fixture(params=sorted(GRIDS))
def grid(request: pytest.FixtureRequest) -> tuple[float, float]:
    """Return a grid's font size and wrap width."""
    return GRIDS[request.param]


def test_note_wrap_joined(grid: tuple[float, float]) -> None:
    size, width = grid
    full = fill(size, width)
    note = join([line(full, 0, size), line("goes on", 1, size)], width)
    assert note == f"{full} goes on"


def test_note_short_line_kept(grid: tuple[float, float]) -> None:
    size, width = grid
    lines = [line("Go second.", 0, size), line("Block early", 1, size)]
    assert join(lines, width) == "Go second.\nBlock early"


def test_note_close_fit_joined(grid: tuple[float, float]) -> None:
    """A next word fitting with less than 0.5 pt to spare is a wrap."""
    size, width = grid
    first = line("x", 0, size)
    room = width - (first.x1 - START) - 0.25 * size
    # A last word that leaves exactly 0.4 pt for the next one.
    chars = (room - 0.4 - CHAR) / CHAR
    first = first._replace(x1=first.x1 + chars * CHAR)
    assert join([first, line("y", 1, size)], width) == "x y"
    first = first._replace(x1=first.x1 - 0.2)
    assert join([first, line("y", 1, size)], width) == "x\ny"


def test_note_blank_line_kept(grid: tuple[float, float]) -> None:
    size, width = grid
    full = fill(size, width)
    lines = [line(full, 0, size), line(full, 2, size), line("end", 5, size)]
    assert join(lines, width) == f"{full}\n\n{full}\n\n\nend"


@pytest.mark.parametrize(
    "item", ["3x Card (Red)", "1. First", "- dash", "• dot", "* star"]
)
def test_note_marker_kept(grid: tuple[float, float], item: str) -> None:
    """A list item after a full line keeps its break."""
    size, width = grid
    full = fill(size, width, "a")
    assert join([line(full, 0, size), line(item, 1, size)], width) == f"{full}\n{item}"


def test_note_dash_without_space_joined(grid: tuple[float, float]) -> None:
    size, width = grid
    full = fill(size, width)
    lines = [line(full, 0, size), line("-ish word", 1, size)]
    assert join(lines, width) == f"{full} -ish word"


def test_note_indent_kept(grid: tuple[float, float]) -> None:
    size, width = grid
    full = fill(size, width)
    space = 0.25 * size
    lines = [line(full, 0, size), line("inner", 1, size, indent=4 * space)]
    assert join(lines, width) == f"{full}\n    inner"


def test_note_small_offset_is_no_indent(grid: tuple[float, float]) -> None:
    """Fabrary draws some lines 2.1-2.35 pt right of the column start."""
    size, width = grid
    full = fill(size, width)
    lines = [line(full, 0, size), line("goes on", 1, size, indent=2.35)]
    assert join(lines, width) == f"{full} goes on"


def test_note_across_pages(grid: tuple[float, float]) -> None:
    """On the next page only the width and markers count (no blank-line gap)."""
    size, width = grid
    full = fill(size, width)
    wrapped = [line(full, 40, size), line("goes on", 0, size, page=3)]
    assert join(wrapped, width) == f"{full} goes on"
    short = [line("Short.", 40, size), line("Next", 0, size, page=3)]
    assert join(short, width) == "Short.\nNext"


def matchup_columns(path: Path) -> list[tuple[list[Line], float, float]]:
    """Return a fixture's matchup columns: lines, start, wrap width (none: no matchups)."""
    pages = read_pdf_pages(path)
    for index, page in enumerate(pages):
        if MATCHUP_HEADING in {
            join_words(row).casefold() for row in word_rows(page.words)
        }:
            columns, _ = matchup_lines(pages[index:], index + 1, Errors())
            return [
                (column.lines, column.start, column.wrap_width) for column in columns
            ]
    return []


PDFS = sorted(
    path.relative_to(FABRARY_DIR).as_posix() for path in FABRARY_DIR.rglob("*.pdf")
)


@pytest.mark.parametrize("name", PDFS)
def test_note_lines_within_wrap_width(name: str, pdf_export: PdfExport) -> None:
    """Fabrary wraps at the computed width in both grids; no note gets a false indent."""
    for lines, start, width in matchup_columns(FABRARY_DIR / name):
        # Change lines are not wrapped (a long card name runs past the width).
        for found in lines:
            if not CHANGE.match(found.text):
                assert found.x1 - start <= width + 1.0, (name, str(found))
    for matchup in pdf_export(FABRARY_DIR / name).matchups:
        assert all(not text.startswith(" ") for text in matchup.note.splitlines())


def test_dense_and_normal_notes_agree(pdf_export: PdfExport) -> None:
    """One deck exported in both grids (wrapped at different points) gives the same notes."""
    cases = FABRARY_DIR / "cases"
    normal = pdf_export(cases / "zyggy_standard_text.pdf").matchups
    dense = pdf_export(cases / "zyggy_dense_dots.pdf").matchups
    assert any("\n" not in m.note and len(m.note) > 200 for m in normal)
    # Long names are cut at different lengths in each grid: compare notes only.
    assert [m.note for m in normal] == [m.note for m in dense]


def test_long_notes_keep_intentional_breaks(pdf_export: PdfExport) -> None:
    by_name = {
        m.name: m.note for m in pdf_export(FABRARY_DIR / "long_notes.pdf").matchups
    }
    note = by_name["Dorinthea, P01xxxx"]
    # Fabrary's wraps are joined into flowing text.
    assert note.startswith(
        "Try to set up to block one turn and get counters off. Arsenal D reacts "
        "before playing them to avoid reprise."
    )
    # Typed breaks after a sentence and blank lines are kept.
    assert (
        "Don\N{RIGHT SINGLE QUOTATION MARK}t block a naked dawnblade.\n14 action go again"
        in note
    )
    assert "9 Reactions give go again\n\nDisruption\n1x Emboldened Blade" in note
    # Card lines after full lines are kept; a card line that wraps is joined.
    assert "\n3x Dauntless (makes d-reacts cost 1 more)\n" in note
    assert (
        "\nHelm of Astral Sanctuary (prevent 1) but could be on Balance instead\n"
        in note
    )
    for text in by_name.values():
        lines = text.split("\n")
        assert all(part == part.strip() for part in lines)


@pytest.mark.parametrize("far", [1e9, 1e300, float("inf")])
def test_a_line_off_the_page_is_a_pdf_error(far: float) -> None:
    size, width = GRIDS["normal"]
    first = line("one", 0, size)
    for damaged in (
        line("two", 1, size, indent=far),
        line("two", 1, size)._replace(top=far),
        line("two", 1, size, indent=5.0)._replace(size=0.0),
    ):
        with pytest.raises(FabraryPdfError, match=r"page 2.*not on the page"):
            join([first, damaged], width)
