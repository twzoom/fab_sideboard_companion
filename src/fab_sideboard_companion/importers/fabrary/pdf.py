"""Parser for Fabrary's decklist registration pdf, the "deck registration sheet" (``docs/fabrary.md``).

Page 1 holds the decklist (main and sideboard merged; a long list continues
on the next pages) and personal data (full name, GEM ID, pronouns, date,
event). The personal fields are skipped: they are never returned, and error
messages never quote the text above the "Weapon / Equipment" table. The
matchup pages follow the decklist.

The parser is pure: it knows nothing about card data. The "Pitch 0 / Pitch 1
(Red)" column can't tell pitchless from red cards, so its lines keep
``SheetColumn.WHITE_OR_RED``; resolve them with card data later.

Reading the PDF (``read_pdf_pages``) and parsing its words
(``parse_pdf_pages``) are separate, so the parsing can be tested on words.

Fabrary's "pitch as dots" option draws a matchup line's pitch as filled
circles after the name (1 red, 2 yellow, 3 blue) instead of writing
"(Red)"; the sheet is the same in both styles. The reader keeps those dots
(``PdfPage.dots``) and the images (a name the PDF font can't print, such as
"Riches of Trōpal-Dhani", is drawn as a picture; ``PdfPage.images``).
"""

import io
import itertools
import math
import re
from collections import Counter
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO, NamedTuple

import pdfplumber
from pdfplumber.utils.exceptions import MalformedPDFException, PdfminerException
from pydantic import BaseModel, ConfigDict

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch, TurnOrder
from fab_sideboard_companion.importers.fabrary.name_images import (
    normalize_name,
    printed_as_text,
    read_image_names,
)
from fab_sideboard_companion.importers.fabrary.text import PITCH_WORDS

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    from pdfplumber.page import Page

    from fab_sideboard_companion.importers.fabrary.text import FabraryTextExport

# Layout constants, measured on Deck 1's export (jsPDF, points).
_ROW_TOLERANCE = 2.0
"""Words whose tops differ by at most this much are on the same line."""
_CELL_GAP = 20.0
"""A horizontal gap wider than this starts a new cell on page 1."""
_COUNT_GAP = 6.0
"""A gap wider than this before an all-digit word also starts a new cell."""
_LABEL_TOLERANCE = 3.0
"""The "Hero" label starts within this of the "Full Name" label's left edge;
a wrapped card name starts within this of its column's name start."""
_NAME_SIZE_STEP = 1.0
"""A matchup name's font is larger than the body font by more than this (the
body is the turn order and size lines: 10 pt, 9 pt in the denser grid; names
are 14 pt)."""
_COLUMN_GAP = 10.0
"""On a matchup page, a gap wider than this between two words of a row of
matchup names starts the next column's name (a space is 3.5 pt at 14 pt;
columns are 17 pt apart)."""
_GRID_COLUMNS = (2, 3)
"""Matchup blocks flow in 2 columns (starting at x 28.3 and 306.1 pt) or, with
Fabrary's "denser matchup grid" option, in 3 (28.3, 213.5 and 398.7 pt)."""
_COLUMN_GUTTER = 17.0
"""The gap between two matchup columns (both grids). Columns have equal widths
and the page equal margins (the first column's x), so the column starts of
an N-column grid are ``margin + i * (width - 2 * margin + gutter) / N``."""
_COLUMN_TOLERANCE = 3.0
"""Matchup column starts this close are one; a word, dot or image starting this
far left of a column start is in that column; a found start may be this far
from where its grid puts it."""
_DOT_SIZES = (2.0, 8.0)
"""A filled, round shape this wide and high is a pitch dot (Fabrary: 4.5 pt)."""
_DOT_ROUNDNESS = 1.0
"""A pitch dot's width and height differ by at most this much."""
_DOT_SPACING = 4.0
"""Dots of one line are at most this far apart (Fabrary: 2 pt)."""
_COLOR_TOLERANCE = 0.2
"""A dot color this close (RGB distance) to a known one is that color."""
_DOT_COLORS: dict[Pitch, tuple[float, float, float]] = {
    Pitch.RED: (0.81, 0.07, 0.07),
    Pitch.YELLOW: (1.0, 0.93, 0.0),
    Pitch.BLUE: (0.0, 0.63, 0.9),
}
"""The dot colors of Fabrary's export (RGB 0-1); purple is unseen."""

_TITLE = "deck registration sheet"
_EQUIPMENT_LABEL = "Weapon / Equipment"
_PITCH_HEADINGS = ("Pitch 0 / Pitch 1 (Red)", "Pitch 2 (Yellow)", "Pitch 3 (Blue)")
_PITCH_TOTALS = ("Total Pitch 0 / Pitch 1", "Total Pitch 2", "Total Pitch 3")
_MADE_WITH = "made with love at the fabrary"
_MATCHUP_HEADING = "matchup configurations"
_UNCHANGED_TEXT = "Cards unchanged"
"""Printed instead of change lines by a matchup with no changes; dropped."""
_MATCHUP_SUBHEADING = "(relative to default deck configuration)"

_ENTRY = re.compile(r"(?P<count>[0-9]+) (?P<name>\S.*)")
_EQUIPMENT_TOTAL = re.compile(r"(?P<count>[0-9]+) Total Weapon / Equipment")
_PITCH_TOTAL = re.compile(r"(?P<count>[0-9]+) (?P<label>Total Pitch .*)")
_TOTAL_CARDS = re.compile(r"Total cards:\s*(?P<count>[0-9]+)")
_SIZE = re.compile(r"(?P<count>[0-9]+) cards in deck")
_CHANGE_START = re.compile(r"[+-][0-9]+\s*x", re.IGNORECASE)
_CHANGE = re.compile(r"(?P<sign>[+-])(?P<count>[0-9]+)x (?P<rest>\S.*)")
_COLOR = re.compile(r"(?P<name>.*\S)\s*\((?P<color>[^()]+)\)")
"""A change line's name and color word; the PDF may glue them together
("Avast Ye!(Blue)": the word is drawn apart from the name, less than a space
after it). No card name contains "(" (checked on the card data)."""
_PICTURED_CHANGE = re.compile(
    r"(?P<sign>[+-])(?P<count>[0-9]+)x(?: \((?P<color>[^()]+)\))?"
)
"""A change line whose name is an image: ``+Nx`` and at most a color word."""


class FabraryPdfError(ValueError):
    """A decklist registration pdf could not be parsed; ``errors`` lists every problem found.

    Each error starts with where it is: ``page N:``, ``page N, line M:`` or, on
    matchup pages, ``page N, left column, line M:`` (lines counted per column).
    """

    def __init__(self, errors: list[str]) -> None:
        """Join the problems into the message."""
        self.errors = tuple(errors)
        super().__init__("; ".join(errors))


class PdfWord(NamedTuple):
    """One word of a PDF page, with its position (points) and font size."""

    text: str
    x0: float
    x1: float
    top: float
    size: float


class PdfDot(NamedTuple):
    """A small filled circle of a PDF page (a pitch dot), with its fill color.

    ``color`` holds the fill's components as read (3 for RGB, 1 for gray,
    4 for CMYK, none when unknown).
    """

    x0: float
    x1: float
    top: float
    bottom: float
    color: tuple[float, ...] = ()


class PdfImage(NamedTuple):
    """Where an image sits on a PDF page."""

    x0: float
    x1: float
    top: float
    bottom: float


class PdfPage(NamedTuple):
    """The words, pitch dots and images of one PDF page."""

    width: float
    words: tuple[PdfWord, ...]
    dots: tuple[PdfDot, ...] = ()
    images: tuple[PdfImage, ...] = ()


class SheetColumn(StrEnum):
    """Where a page-1 decklist entry is listed, which bounds its pitch."""

    EQUIPMENT = "equipment"
    """The "Weapon / Equipment" table: pitchless."""
    WHITE_OR_RED = "white or red"
    """The "Pitch 0 / Pitch 1 (Red)" column: pitchless or red, unknown which."""
    YELLOW = "yellow"
    BLUE = "blue"
    PURPLE = "purple"
    """A "Pitch 3 (Blue)" entry named in ``PURPLE_CARD_NAMES`` (pitch 4)."""
    YELLOW_PITCHLESS = "yellow (pitchless)"
    """A "Pitch 2 (Yellow)" entry named in ``YELLOW_PITCHLESS_NAMES`` (pitchless)."""

    @property
    def pitches(self) -> tuple[Pitch, ...]:
        """Return the pitches an entry of this column can have."""
        return _COLUMN_PITCHES[self]


_COLUMN_PITCHES: dict[SheetColumn, tuple[Pitch, ...]] = {
    SheetColumn.EQUIPMENT: (Pitch.WHITE,),
    SheetColumn.WHITE_OR_RED: (Pitch.WHITE, Pitch.RED),
    SheetColumn.YELLOW: (Pitch.YELLOW,),
    SheetColumn.BLUE: (Pitch.BLUE,),
    SheetColumn.PURPLE: (Pitch.PURPLE,),
    SheetColumn.YELLOW_PITCHLESS: (Pitch.WHITE,),
}
_PITCH_COLUMNS = (SheetColumn.WHITE_OR_RED, SheetColumn.YELLOW, SheetColumn.BLUE)

PURPLE_CARD_NAMES: frozenset[str] = frozenset({"Soul of Existence"})
"""Cards that pitch for 4 (``Pitch.PURPLE``). Fabrary lists them in the "Pitch 3
(Blue)" column and writes them "(Blue)" or with no color in matchup lines; this
table turns those into purple (owner decision: a special case, purple cards are
rare). Add a name here when a new purple card appears."""
YELLOW_PITCHLESS_NAMES: frozenset[str] = frozenset({"Goldfin Harpoon"})
"""Yellow cards that pitch for 0, so they are pitchless in the card data
(``Pitch.WHITE``). Fabrary lists them in the "Pitch 2 (Yellow)" column and
writes them "(Yellow)" or with yellow dots in matchup lines (owner decision
2026-11-21: not a Fabrary bug); this table turns those into pitchless. For
every other card the column decides the pitch. Add a name here when another
such card appears."""


class PdfCardLine(BaseModel):
    """One decklist entry of the sheet: name, count, column, page and line.

    The sheet starts on page 1 and a long list continues on the next pages.
    A name listed twice in one column is merged: ``count`` is the sum and
    ``page`` and ``line`` are those of its first entry.

    A double-faced card is printed "Front / Back" (Demi-Heroes, in the
    equipment table): ``name`` is the front face (see ``split_sheet_name``).
    Fabrary cuts long names with "...": ``truncated`` is true when ``name``
    (the printed text, dots included) ends in "..." or "\u2026", meaning
    "may be cut": resolve it by exact name first ("And Again..."), then by
    a unique prefix (the name without the dots) with card data.

    A name the PDF font can't print (letters such as "ō") is drawn as an
    image: ``name_as_image`` is true and ``name`` is ``""``; card data
    resolves it (the one such name fitting the column), and such lines are
    never merged. ``image_box`` is the image's ``(x0, x1, top, bottom)`` on
    page ``page`` (points). ``parse_pdf_export`` reads the image with OCR
    (``name_images.read_image_names``): ``image_text`` is the reading, or
    ``None`` with the reason in ``image_problem`` (``parse_pdf_pages`` alone
    leaves both unset).
    """

    model_config = ConfigDict(frozen=True, strict=True)

    name: str
    count: int
    column: SheetColumn
    page: int
    line: int
    truncated: bool = False
    name_as_image: bool = False
    image_box: tuple[float, float, float, float] | None = None
    image_text: str | None = None
    image_problem: str = ""


class PdfTurnOrder(StrEnum):
    """A matchup's turn order line, as written in the PDF."""

    FIRST = "Go first"
    SECOND = "Go second"
    NO_PREFERENCE = "No preference"

    @property
    def preference(self) -> TurnOrder | None:
        """Return the domain turn order; ``None`` for no preference."""
        return _PREFERENCES[self]


_PREFERENCES: dict[PdfTurnOrder, TurnOrder | None] = {
    PdfTurnOrder.FIRST: TurnOrder.FIRST,
    PdfTurnOrder.SECOND: TurnOrder.SECOND,
    PdfTurnOrder.NO_PREFERENCE: None,
}
_TURN_ORDERS = {order.value.casefold(): order for order in PdfTurnOrder}
_BODY_PHRASES = (
    *(tuple(order.casefold().split()) for order in _TURN_ORDERS),
    ("cards", "in", "deck"),
)
"""Words of the turn order and size lines (casefolded): their font is the body's."""


class ChangeAction(StrEnum):
    """Whether a matchup line adds (``+``) or removes (``-``) cards."""

    ADD = "+"
    REMOVE = "-"


class MatchupChange(BaseModel):
    """One ``+Nx Name (Color)`` / ``-Nx Name`` line of a matchup.

    ``key`` has the line's color as pitch, or ``Pitch.WHITE`` without one. In
    an export with pitch dots the color is the number of dots after the name.
    ``count`` is at least 1; ``action`` gives the sign.
    """

    model_config = ConfigDict(frozen=True, strict=True)

    key: CardKey
    count: int
    action: ChangeAction

    @property
    def delta(self) -> int:
        """Return the signed count: positive for adds, negative for removes."""
        return self.count if self.action is ChangeAction.ADD else -self.count


class PicturedChange(BaseModel):
    """A change line whose card name is an image (``name_as_image`` of the sheet).

    Count, sign and pitch (the color word or dots after the image, else
    ``Pitch.WHITE``) are read; the name is the image at ``image_box`` (``(x0,
    x1, top, bottom)`` on page ``page``, points). ``parse_pdf_export`` reads it
    with OCR into ``image_text``, or ``None`` with the reason in
    ``image_problem``. ``where`` is the line's place ("page 2, left column,
    line 19"). Deck import resolves it into an ordinary ``MatchupChange``
    (``deck.py``).
    """

    model_config = ConfigDict(frozen=True, strict=True)

    count: int
    action: ChangeAction
    pitch: Pitch
    page: int
    where: str
    text: str
    image_box: tuple[float, float, float, float]
    image_text: str | None = None
    image_problem: str = ""


class FabraryMatchup(BaseModel):
    """One matchup block: changes against the default configuration.

    ``pictured`` are the change lines naming a card by an image, not yet
    resolved (they are not in ``changes``; only ``deck_from_exports``
    resolves them, so a parsed export keeps them as read). ``note`` is the note's lines stripped and joined by single spaces, or
    ``""`` when the matchup has none.
    """

    model_config = ConfigDict(frozen=True, strict=True)

    name: str
    turn_order: PdfTurnOrder
    deck_size: int
    changes: tuple[MatchupChange, ...]
    note: str
    pictured: tuple[PicturedChange, ...] = ()


class FabraryPdfExport(BaseModel):
    """A parsed decklist registration pdf: hero, page-1 decklist and matchups (in PDF order).

    It holds no personal data and no deck link, deck name or format (the PDF
    has none of them). ``hero`` is the name as written; a hero the PDF font can't
    print (a Greek letter) is an image: ``hero`` is ``""`` and ``hero_image_box`` is the
    image's ``(x0, x1, top, bottom)`` on page 1 (only that area is ever read);
    ``parse_pdf_export`` reads it with OCR into ``hero_image_text``, or leaves
    ``None`` with the reason in ``hero_image_problem``. ``warnings`` reports
    tolerated oddities, such as merged duplicate entries.
    """

    model_config = ConfigDict(frozen=True, strict=True)

    hero: str
    lines: tuple[PdfCardLine, ...]
    matchups: tuple[FabraryMatchup, ...]
    warnings: tuple[str, ...] = ()
    hero_image_box: tuple[float, float, float, float] | None = None
    hero_image_text: str | None = None
    hero_image_problem: str = ""


class _Errors:
    """Errors sorted by (page, column, line) when raised."""

    def __init__(self) -> None:
        self.found: list[tuple[tuple[int, int, int], str]] = []

    def page(self, page: int, message: str) -> None:
        self.found.append(((page, -1, 0), f"page {page}: {message}"))

    def sheet(self, page: int, line: int, message: str) -> None:
        self.found.append(((page, 0, line), f"page {page}, line {line}: {message}"))

    def at(self, line: _Line, message: str) -> None:
        where = (line.page, line.column, line.number)
        self.found.append((where, f"{line}: {message}"))

    def raise_if_any(self) -> None:
        if self.found:
            raise FabraryPdfError(
                [message for _, message in sorted(self.found, key=_location)]
            )


def _location(error: tuple[tuple[int, int, int], str]) -> tuple[int, int, int]:
    """Sort errors by where they are; errors at one place keep their order."""
    return error[0]


class _Line(NamedTuple):
    """A text line of a matchup page column, with the dots and images on it.

    ``column`` counts from 0 (left); ``label`` names it ("left column").
    ``first_end`` is where its first word ends and ``last_word`` where its
    last word starts (x).
    """

    page: int
    column: int
    label: str
    number: int
    top: float
    size: float
    text: str
    first_end: float
    last_word: float
    dots: tuple[PdfDot, ...]
    images: tuple[PdfImage, ...]

    def __str__(self) -> str:
        return f"page {self.page}, {self.label}, line {self.number}"


def _rows(words: Iterable[PdfWord]) -> list[list[PdfWord]]:
    """Group words into lines (by top), each sorted left to right."""
    rows: list[list[PdfWord]] = []
    for word in sorted(words, key=lambda word: (word.top, word.x0)):
        if rows and abs(word.top - rows[-1][0].top) <= _ROW_TOLERANCE:
            rows[-1].append(word)
        else:
            rows.append([word])
    return [sorted(row, key=lambda word: word.x0) for row in rows]


def _text(words: Iterable[PdfWord]) -> str:
    return " ".join(word.text for word in words)


def _cells(row: list[PdfWord]) -> list[list[PdfWord]]:
    """Split a page-1 line into cells at wide gaps (columns of the sheet)."""
    cells: list[list[PdfWord]] = []
    for word in row:
        gap = word.x0 - cells[-1][-1].x1 if cells else 0.0
        if not cells or gap > _CELL_GAP or (gap > _COUNT_GAP and word.text.isdigit()):
            cells.append([word])
        else:
            cells[-1].append(word)
    return cells


def _center(cell: list[PdfWord]) -> float:
    return (cell[0].x0 + cell[-1].x1) / 2


class _Entry:
    """A decklist entry being read (a wrapped name may still grow)."""

    def __init__(
        self,
        name: str,
        count: int,
        column: SheetColumn,
        where: tuple[int, int],
        *,
        image: PdfImage | None = None,
    ) -> None:
        self.name = name
        self.count = count
        self.column = column
        self.page, self.line = where
        self.image = image


def _is_matchup_page(rows: list[list[PdfWord]]) -> bool:
    return any(_text(row).casefold() == _MATCHUP_HEADING for row in rows)


class _SheetParser:
    """Reads the sheet: hero, equipment table, pitch columns and totals.

    The sheet starts on page 1; the pitch columns may continue on the next
    pages (no headings there), up to the page with "Total cards".
    """

    def __init__(self, pages: Sequence[PdfPage], errors: _Errors) -> None:
        self.pages = pages
        self.page = pages[0]
        self.current = 1
        self.used = 1
        self.mixed = False
        self.name_x: dict[int, float] = {}
        self.errors = errors
        self.rows = _rows(self.page.words)
        self.entries: list[_Entry] = []
        self.hero = ""
        self.hero_image: PdfImage | None = None
        self.centers: tuple[float, ...] = ()

    def column(self, cell: list[PdfWord]) -> int:
        """Return the index of the sheet column (0-2) a cell sits in."""
        return self.column_at(_center(cell))

    def column_at(self, x: float) -> int:
        """Return the index of the sheet column (0-2) whose center is nearest."""
        distances = [abs(x - center) for center in self.centers]
        return distances.index(min(distances))

    def check_no_dots(self, number: int) -> None:
        """Report pitch dots on a sheet page (the sheet has pitch columns)."""
        if self.pages[number - 1].dots:
            self.errors.page(
                number,
                "pitch dots on the decklist (unknown layout); print the registration sheet again from Fabrary",
            )

    def pictured(self, cell: list[PdfWord], column: int) -> PdfImage | None:
        """Return the image of a lone count's name, if it has one.

        The image must sit on the count's line (its middle), start after the
        count within a cell gap and lie in the same column.
        """
        count = cell[-1]
        if len(cell) != 1 or not count.text.isdigit():
            return None
        middle = count.top + count.size / 2
        return next(
            (
                image
                for image in self.pages[self.current - 1].images
                if image.top <= middle <= image.bottom
                and 0 <= image.x0 - count.x1 <= _CELL_GAP
                and self.column_at((image.x0 + image.x1) / 2) == column
            ),
            None,
        )

    def error(self, number: int, message: str) -> None:
        """Report a problem on a line of the current sheet page."""
        self.errors.sheet(self.current, number, message)

    def run(self) -> None:
        """Read the sheet; ``used`` is then the number of pages it takes."""
        if not self.rows or _text(self.rows[0]).casefold() != _TITLE:
            self.errors.page(
                1,
                "not a Fabrary deck registration sheet (no 'DECK REGISTRATION "
                "SHEET' title); print the registration sheet again from Fabrary",
            )
            return
        self.check_no_dots(1)
        label = self.find(lambda cells: _text(cells[0]) == _EQUIPMENT_LABEL)
        if label is None:
            self.errors.page(1, f"no '{_EQUIPMENT_LABEL}' table")
            return
        self.read_hero(label)
        headings = self.find(
            lambda cells: tuple(_text(cell) for cell in cells) == _PITCH_HEADINGS
        )
        if headings is None or headings < label:
            quoted = ", ".join(f"'{heading}'" for heading in _PITCH_HEADINGS)
            self.errors.page(1, f"no pitch column headings ({quoted})")
            return
        self.centers = tuple(_center(cell) for cell in _cells(self.rows[headings]))
        equipment = self.read_equipment(label, headings)
        self.read_pitch_columns(headings + 1, equipment)

    def find(self, test: Callable[[list[list[PdfWord]]], bool]) -> int | None:
        for index, row in enumerate(self.rows):
            if test(_cells(row)):
                return index
        return None

    def read_hero(self, label: int) -> None:
        """Read the hero from the header rows above the equipment table.

        The other header fields are personal: a filled value that wraps onto a
        line of its own must never be taken for the hero. So the hero row is
        the first one whose first word "Hero" lines up with the "Full Name"
        label (wrapped values start further right, after their label).
        """
        rows = self.rows[1:label]
        anchor = next(
            (row[0].x0 for row in rows if _text(row[:2]) == "Full Name"), None
        )
        found = None
        if anchor is not None:
            found = next(
                (
                    (index, row)
                    for index, row in enumerate(rows, 2)
                    if row[0].text == "Hero"
                    and abs(row[0].x0 - anchor) <= _LABEL_TOLERANCE
                ),
                None,
            )
        if found is None:
            self.errors.page(
                1,
                "no Hero field (expected 'Hero <name>' under the 'Full Name' label)",
            )
            return
        number, row = found
        words: list[PdfWord] = []
        stop = self.page.width / 2
        for word in row[1:]:
            if word.text == "Event":
                stop = min(stop, word.x0)
            if word.x0 >= stop:
                break
            words.append(word)
        self.hero = _text(words)
        top = row[0].top
        images = [
            image
            for image in self.page.images
            if top <= (image.top + image.bottom) / 2 <= top + row[0].size
            and row[0].x1 - _LABEL_TOLERANCE <= image.x0 < stop
        ]
        if images and (self.hero or len(images) > 1):
            self.error(
                number,
                "the Hero field holds an image together with other text or images",
            )
        elif images:
            self.hero_image = images[0]
        elif not self.hero:
            self.error(number, "empty Hero field")

    def add(self, number: int, match: re.Match[str], column: SheetColumn) -> _Entry:
        count = int(match["count"])
        if count < 1:
            self.error(number, f"count must be at least 1: {match[0]!r}")
        entry = _Entry(match["name"], count, column, (self.current, number))
        self.entries.append(entry)
        return entry

    def add_pictured(
        self, number: int, text: str, column: SheetColumn, image: PdfImage
    ) -> None:
        """Add an entry whose name is ``image`` (``text`` is its count)."""
        count = int(text)
        if count < 1:
            self.error(number, f"count must be at least 1: {text!r}")
        where = (self.current, number)
        self.entries.append(_Entry("", count, column, where, image=image))

    def read_equipment(self, label: int, headings: int) -> int:
        """Read the equipment table; return its cards."""
        last: dict[int, _Entry] = {}
        total: int | None = None
        for index in range(label, headings):
            number = index + 1
            cells = _cells(self.rows[index])
            for cell in cells[1:] if index == label else cells:
                text, column = _text(cell), self.column(cell)
                if total is not None:
                    self.error(number, f"unexpected {text!r} after the total")
                elif found := _EQUIPMENT_TOTAL.fullmatch(text):
                    total = int(found["count"])
                elif found := _ENTRY.fullmatch(text):
                    last[column] = self.add(number, found, SheetColumn.EQUIPMENT)
                elif image := self.pictured(cell, column):
                    self.add_pictured(number, text, SheetColumn.EQUIPMENT, image)
                    last.pop(column, None)
                elif column in last:
                    last[column].name += f" {text}"
                else:
                    self.error(number, f"cannot parse {text!r}")
        cards = sum(entry.count for entry in self.entries)
        if total is None:
            self.errors.page(1, "no 'N Total Weapon / Equipment' line")
        elif total != cards:
            self.errors.page(
                1, f"the equipment table lists {cards} cards but its total says {total}"
            )
        return cards

    def read_pitch_columns(self, start: int, equipment: int) -> None:
        """Read the pitch columns, continuing on the next pages if needed.

        A continuation page has no headings: its cells go to the columns of
        page 1's headings. The sheet ends on the page with "Total cards", or
        before the first matchup page.
        """
        last: dict[int, _Entry] = {}
        totals: dict[int, int] = {}
        total_cards: int | None = None
        rows = list(enumerate(self.rows, 1))[start:]
        while True:
            if _is_matchup_page([row for _, row in rows]):
                self.mixed_page(self.current)
                return
            for number, row in rows:
                total_cards = self.read_pitch_row(
                    number, row, (last, totals), total_cards
                )
            if total_cards is not None or self.used == len(self.pages):
                break
            following = _rows(self.pages[self.used].words)
            if _is_matchup_page(following):
                if _text(following[0]).casefold() != _MATCHUP_HEADING:
                    self.mixed_page(self.used + 1)
                    return
                break
            self.used += 1
            self.current = self.used
            self.check_no_dots(self.current)
            rows = list(enumerate(following, 1))
        self.check_totals(totals, total_cards, equipment)

    def mixed_page(self, page: int) -> None:
        """Report sheet text on a matchup page; matchups are then not read."""
        self.mixed = True
        self.errors.page(
            page,
            "the decklist ends on the matchup page (unknown layout); print the registration sheet again from Fabrary",
        )

    def read_pitch_row(
        self,
        number: int,
        row: list[PdfWord],
        state: tuple[dict[int, _Entry], dict[int, int]],
        total_cards: int | None,
    ) -> int | None:
        """Read one row of the pitch columns; return the "Total cards" so far."""
        last, totals = state
        for cell in _cells(row):
            text, column = _text(cell), self.column(cell)
            if text.casefold() == _MADE_WITH:
                continue
            if found := _TOTAL_CARDS.fullmatch(text):
                if total_cards is not None:
                    self.error(number, "a second 'Total cards' line")
                total_cards = int(found["count"])
            elif found := _PITCH_TOTAL.fullmatch(text):
                self.column_total(number, column, found, totals)
            elif column in totals:
                self.error(number, f"unexpected {text!r} after the total")
            else:
                self.read_pitch_entry(number, cell, column, last)
        return total_cards

    def read_pitch_entry(
        self, number: int, cell: list[PdfWord], column: int, last: dict[int, _Entry]
    ) -> None:
        """Read a pitch column cell: an entry, its name as an image, or a wrap."""
        text = _text(cell)
        if found := _ENTRY.fullmatch(text):
            last[column] = self.add(number, found, _PITCH_COLUMNS[column])
            if len(cell) > 1:
                self.name_x.setdefault(column, cell[1].x0)
        elif image := self.pictured(cell, column):
            self.add_pictured(number, text, _PITCH_COLUMNS[column], image)
            last.pop(column, None)
        elif column in last and self.is_wrapped(column, cell):
            last[column].name += f" {text}"
        else:
            self.error(number, f"cannot parse {text!r}")

    def is_wrapped(self, column: int, cell: list[PdfWord]) -> bool:
        """Return whether a cell without a count continues a name.

        It must start where the column's names start; anything else (a page
        number, a header on a continuation page) is not part of a name.
        """
        start = self.name_x.get(column)
        return start is not None and abs(cell[0].x0 - start) <= _LABEL_TOLERANCE

    def column_total(
        self, number: int, column: int, found: re.Match[str], totals: dict[int, int]
    ) -> None:
        if found["label"] != _PITCH_TOTALS[column]:
            self.error(
                number,
                f"{found[0]!r} is under the '{_PITCH_HEADINGS[column]}' column "
                f"(expected '{_PITCH_TOTALS[column]}')",
            )
        elif column in totals:
            self.error(number, f"a second {found['label']!r} line")
        else:
            totals[column] = int(found["count"])

    def check_totals(
        self, totals: dict[int, int], total_cards: int | None, equipment: int
    ) -> None:
        for column, heading in enumerate(_PITCH_HEADINGS):
            cards = sum(
                entry.count
                for entry in self.entries
                if entry.column is _PITCH_COLUMNS[column]
            )
            if column not in totals:
                self.errors.page(
                    self.current, f"no total line for the '{heading}' column"
                )
            elif totals[column] != cards:
                self.errors.page(
                    self.current,
                    f"the '{heading}' column lists {cards} cards but its total "
                    f"says {totals[column]}",
                )
        cards = sum(entry.count for entry in self.entries)
        if total_cards is None:
            self.errors.page(self.current, "no 'Total cards' line")
        elif total_cards != cards:
            self.errors.page(
                self.current,
                f"the sheet lists {cards} cards ({equipment} equipment) but "
                f"'Total cards' says {total_cards}",
            )

    def lines(self, warnings: list[str]) -> tuple[PdfCardLine, ...]:
        """Return the entries, merging a name listed twice in one column.

        Names drawn as images are unknown here, so they are never merged.
        """
        merged: dict[tuple[str, SheetColumn, int, int], PdfCardLine] = {}
        for entry in self.entries:
            name, truncated = split_sheet_name(entry.name)
            column = entry.column
            if column is SheetColumn.BLUE and name in PURPLE_CARD_NAMES:
                column = SheetColumn.PURPLE
            if column is SheetColumn.YELLOW and name in YELLOW_PITCHLESS_NAMES:
                column = SheetColumn.YELLOW_PITCHLESS
            pictured = entry.image is not None
            page, line = (entry.page, entry.line) if pictured else (0, 0)
            key = (name, column, page, line)
            first = merged.get(key)
            if first is None:
                merged[key] = PdfCardLine(
                    name=name,
                    count=entry.count,
                    column=column,
                    page=entry.page,
                    line=entry.line,
                    truncated=truncated,
                    name_as_image=pictured,
                    image_box=None if entry.image is None else tuple(entry.image),
                )
                continue
            warnings.append(
                f"page {entry.page}, line {entry.line}: {name!r} "
                f"({column}) is listed again (first on page {first.page}, "
                f"line {first.line}); counts merged"
            )
            merged[key] = first.model_copy(update={"count": first.count + entry.count})
        return tuple(merged.values())


_ELLIPSES = ("...", "\u2026")


def split_sheet_name(printed: str) -> tuple[str, bool]:
    """Return a sheet name's card name and whether it may be cut short.

    "Front / Back" (one slash with spaces around it) is a double-faced card:
    the front face is returned, complete even when the back face is cut. A
    single card's name can contain " // " ("Arcane Seeds // Life"), which is
    kept. Otherwise the printed text is returned as is; ending in "..." (or
    "\u2026") it may be cut (or be a real name such as "And Again...").
    """
    visible = printed
    for ellipsis in _ELLIPSES:
        visible = visible.removesuffix(ellipsis)
    front, slash, _ = visible.partition(" / ")
    if slash:
        return front, False
    if visible.endswith(" /") and not visible.endswith("//"):
        return visible.removesuffix(" /"), False
    return printed, printed.endswith(_ELLIPSES)


class _Grid(NamedTuple):
    """The matchup columns of the matchup pages: where each starts (x)."""

    starts: tuple[float, ...]
    labels: tuple[str, ...]

    def column(self, x: float) -> int:
        """Return the column of a word, dot or image starting at ``x``."""
        return sum(1 for start in self.starts[1:] if x + _COLUMN_TOLERANCE >= start)

    def end(self, column: int) -> float:
        """Return where the next column starts (infinity for the last one)."""
        return self.starts[column + 1] if column + 1 < len(self.starts) else math.inf


_GRID_LABELS = {
    2: ("left column", "right column"),
    3: ("left column", "middle column", "right column"),
}
"""How error messages name the columns of each grid."""


def _name_size(rows: Iterable[list[PdfWord]]) -> float:
    """Return the font size above which matchup page words are matchup names.

    It is the body's size (that of the turn order and size lines, else the
    most common one) plus ``_NAME_SIZE_STEP``.
    """
    body: list[float] = []
    every: list[float] = []
    for row in rows:
        texts = [word.text.casefold() for word in row]
        every.extend(word.size for word in row)
        for index, phrase in itertools.product(range(len(row)), _BODY_PHRASES):
            if tuple(texts[index : index + len(phrase)]) == phrase:
                body.extend(word.size for word in row[index : index + len(phrase)])
    return Counter(body or every).most_common(1)[0][0] + _NAME_SIZE_STEP


def _merge_starts(found: Iterable[float]) -> list[float]:
    """Return column starts sorted, those within ``_COLUMN_TOLERANCE`` as one."""
    starts: list[float] = []
    for start in sorted(found):
        if not starts or start - starts[-1] > _COLUMN_TOLERANCE:
            starts.append(start)
    return starts


def _name_starts(words: Iterable[PdfWord], name_size: float) -> list[float]:
    """Return where the matchup names of a page start (x).

    Names in one row are told apart by the gap between them.
    """
    found: list[float] = []
    for row in _rows(word for word in words if word.size > name_size):
        found.append(row[0].x0)
        found.extend(
            right.x0
            for left, right in itertools.pairwise(row)
            if right.x0 - left.x1 > _COLUMN_GAP
        )
    return _merge_starts(found)


def _grid_size(starts: Sequence[float], width: float) -> int | None:
    """Return the number of columns of the Fabrary grid the starts fit, or None.

    The first start is the page margin; the others must be where the grid
    (``_COLUMN_GUTTER``) puts the next columns. Fewer starts than columns fit
    (a grid with few matchups); one start fits the 2-column grid.
    """
    margin = starts[0]
    for count in _GRID_COLUMNS:
        step = (width - 2 * margin + _COLUMN_GUTTER) / count
        if len(starts) <= count and all(
            abs(start - (margin + index * step)) <= _COLUMN_TOLERANCE
            for index, start in enumerate(starts)
        ):
            return count
    return None


def _grid(
    pages: Sequence[tuple[int, PdfPage, list[PdfWord]]],
    name_size: float,
    errors: _Errors,
) -> _Grid | None:
    """Find the matchup columns: where the matchup names start, on any page.

    Every column has names (blocks fill rows left to right), so a page that
    only continues blocks uses the columns found on the others. The starts of
    all pages together must fit one of Fabrary's grids (``_grid_size``):
    ``None``, with an error on the page whose names break it, otherwise. No
    names at all give one column (its lines are then errors).
    """
    starts: list[float] = []
    count = _GRID_COLUMNS[0]
    earlier: list[str] = []
    for page_number, page, words in pages:
        here = _name_starts(words, name_size)
        if not here:
            continue
        starts = _merge_starts([*starts, *here])
        size = _grid_size(starts, page.width)
        places = ", ".join(f"{start:.1f}" for start in here)
        if size is None:
            others = "".join(f" and at {other}" for other in earlier)
            errors.page(
                page_number,
                f"matchup names start at x = {places} pt here{others}, which fits "
                "neither of Fabrary's matchup grids (2 or 3 columns): unknown "
                "layout; print the registration sheet again from Fabrary",
            )
            return None
        count = size
        earlier.append(f"x = {places} pt on page {page_number}")
    starts = starts or [0.0]
    return _Grid(tuple(starts), _GRID_LABELS[count][: len(starts)])


def _on_row(
    item: PdfDot | PdfImage, grid: _Grid, column: int, span: tuple[float, float]
) -> bool:
    """Return whether a dot or image sits on a matchup line.

    The item must start in the line's column and its middle must lie between
    the line's top and bottom (``span``).
    """
    top, bottom = span
    middle = (item.top + item.bottom) / 2
    return grid.column(item.x0) == column and top <= middle <= bottom


def _check_placed(
    number: int,
    page: PdfPage,
    dots: set[PdfDot],
    images: set[PdfImage],
    errors: _Errors,
) -> None:
    """Report the dots and images of a matchup page that sit next to no text line."""
    if len(images) < len(set(page.images)):
        errors.page(
            number,
            "an image next to no text line (unknown layout); print the registration sheet again from Fabrary",
        )
    if len(dots) < len(set(page.dots)):
        errors.page(
            number,
            "pitch dots next to no text line (unknown layout); print the registration sheet again from Fabrary",
        )


def _matchup_lines(
    pages: Sequence[PdfPage], first: int, errors: _Errors
) -> tuple[list[list[_Line]], float]:
    """Return the lines of each matchup column, page after page, and the name size.

    ``first`` is the page number of ``pages[0]``, which must carry the
    "Matchup configurations" heading. Words go to the column (``_grid``)
    they start in; a line running into the next column is an error.
    """
    read: list[tuple[int, PdfPage, list[PdfWord]]] = []
    for page_number, page in enumerate(pages, first):
        rows = _rows(page.words)
        texts = [_text(row).casefold() for row in rows]
        if page_number == first and _MATCHUP_HEADING not in texts:
            errors.page(
                first,
                "expected the 'Matchup configurations' heading; print the registration sheet again from Fabrary",
            )
            return [], 0.0
        words = [
            word
            for row, text in zip(rows, texts, strict=True)
            if text not in {_MATCHUP_HEADING, _MATCHUP_SUBHEADING}
            for word in row
        ]
        read.append((page_number, page, words))
    if not any(words for _, _, words in read):
        return [], 0.0
    name_size = _name_size(row for _, _, words in read for row in _rows(words))
    grid = _grid(read, name_size, errors)
    if grid is None:
        return [], name_size
    columns: list[list[_Line]] = [[] for _ in grid.starts]
    for page_number, page, words in read:
        placed: set[PdfDot] = set()
        pictured: set[PdfImage] = set()
        for column, lines in enumerate(columns):
            mine = [word for word in words if grid.column(word.x0) == column]
            for number, row in enumerate(_rows(mine), 1):
                size = max(word.size for word in row)
                span = (row[0].top, row[0].top + size)
                dots = tuple(
                    sorted(dot for dot in page.dots if _on_row(dot, grid, column, span))
                )
                placed.update(dots)
                images = tuple(
                    image for image in page.images if _on_row(image, grid, column, span)
                )
                pictured.update(images)
                line = _Line(
                    page_number,
                    column,
                    grid.labels[column],
                    number,
                    row[0].top,
                    size,
                    _text(row),
                    row[0].x1,
                    row[-1].x0,
                    dots,
                    images,
                )
                lines.append(line)
                if max(
                    [word.x1 for word in row] + [image.x1 for image in images]
                ) > grid.end(column):
                    errors.at(
                        line,
                        f"{line.text!r} runs into the next column (unknown layout); "
                        "print the registration sheet again from Fabrary",
                    )
        _check_placed(page_number, page, placed, pictured, errors)
    return columns, name_size


class _Block:
    """A matchup block being read."""

    def __init__(self, first: _Line, name: str) -> None:
        self.first = first
        self.name = name
        self.turn_order: PdfTurnOrder | None = None
        self.deck_size: int | None = None
        self.changes: list[MatchupChange] = []
        self.pictured: list[PicturedChange] = []
        self.note: list[str] = []

    def matchup(self) -> FabraryMatchup | None:
        if self.turn_order is None or self.deck_size is None:
            return None
        return FabraryMatchup(
            name=self.name,
            turn_order=self.turn_order,
            deck_size=self.deck_size,
            changes=tuple(self.changes),
            note=" ".join(self.note),
            pictured=tuple(self.pictured),
        )


class _MatchupParser:
    """Reads the matchup blocks of one column (all pages, top to bottom)."""

    def __init__(self, lines: list[_Line], name_size: float, errors: _Errors) -> None:
        self.lines = lines
        self.name_size = name_size
        self.errors = errors
        self.index = 0
        self.blocks: list[_Block] = []

    def is_name(self, index: int) -> bool:
        return index < len(self.lines) and self.lines[index].size > self.name_size

    def next_line(self) -> _Line | None:
        if self.index < len(self.lines):
            return self.lines[self.index]
        return None

    def run(self) -> list[_Block]:
        changes: set[_Line] = set()
        while self.index < len(self.lines):
            line = self.lines[self.index]
            if not self.is_name(self.index):
                self.errors.at(line, f"{line.text!r} before the first matchup name")
                self.index += 1
                continue
            changes.update(self.block())
        for line in self.lines:
            if line.images and line not in changes:
                self.errors.at(
                    line,
                    f"an image on {line.text!r}, which is not a change line "
                    "(unknown layout); print the registration sheet again from Fabrary",
                )
            if line.dots and line not in changes:
                self.errors.at(
                    line,
                    f"pitch dots on {line.text!r}, which is not a change line "
                    "(unknown layout); print the registration sheet again from Fabrary",
                )
        return self.blocks

    def block(self) -> list[_Line]:
        """Read one block; return its change lines."""
        changes: list[_Line] = []
        first = self.lines[self.index]
        names = []
        while self.is_name(self.index):
            names.append(self.lines[self.index].text)
            self.index += 1
        block = _Block(first, " ".join(names))
        self.blocks.append(block)
        self.header(block)
        notes = unchanged = False
        while self.index < len(self.lines) and not self.is_name(self.index):
            line = self.lines[self.index]
            self.index += 1
            if not notes and _CHANGE_START.match(line.text):
                changes.append(line)
                if unchanged:
                    self.errors.at(
                        line,
                        f"matchup {block.name!r}: change line {line.text!r} after "
                        f"'{_UNCHANGED_TEXT}'",
                    )
                else:
                    self.change(block, line)
            elif (
                not (notes or unchanged or block.changes)
                and line.text.casefold() == _UNCHANGED_TEXT.casefold()
            ):
                unchanged = True
            else:
                notes = True
                block.note.append(line.text.strip())
        return changes

    def header(self, block: _Block) -> None:
        where = f"matchup {block.name!r}:"
        line = self.next_line()
        found = "the end" if line is None else repr(line.text)
        order = None if line is None else _TURN_ORDERS.get(line.text.casefold())
        if order is None:
            self.errors.at(
                line or block.first,
                f"{where} expected a turn order (Go first, Go second or No "
                f"preference), found {found}",
            )
        else:
            block.turn_order = order
            self.index += 1
        line = self.next_line()
        found = "the end" if line is None else repr(line.text)
        size = None if line is None else _SIZE.fullmatch(line.text)
        if size is None:
            self.errors.at(
                line or block.first,
                f"{where} expected 'N cards in deck', found {found}",
            )
        else:
            block.deck_size = int(size["count"])
            self.index += 1

    def pictured(self, block: _Block, line: _Line, where: str) -> None:
        """Read a change line whose name is an image: count, sign and pitch.

        Exactly one image and no name text: after ``+Nx`` only a color word
        ("(Yellow)") or, in an export with pitch dots, the dots may follow.
        """
        found = _PICTURED_CHANGE.fullmatch(line.text)
        if found is None or int(found["count"]) < 1 or len(line.images) != 1:
            self.errors.at(
                line,
                f"{where}: expected '+Nx' or '-Nx' and then one image of the card "
                "name (and its color word or pitch dots), nothing else; print the "
                "registration sheet again from Fabrary",
            )
            return
        image = line.images[0]
        if image.x0 < line.first_end - _COLUMN_TOLERANCE:
            self.errors.at(line, f"{where}: the image starts before the count ends")
            return
        pitch = Pitch.WHITE
        if found["color"] is not None:
            if line.last_word < image.x1 - _COLUMN_TOLERANCE:
                self.errors.at(
                    line, f"{where}: the color word is not after the card name image"
                )
                return
            pitch = PITCH_WORDS.get(found["color"].casefold(), Pitch.WHITE)
            if found["color"].casefold() not in PITCH_WORDS:
                self.errors.at(line, f"{where}: unknown color word {found['color']!r}")
                return
        if line.dots:
            dotted = _dot_pitch(line, image.x1 - _COLUMN_TOLERANCE)
            if found["color"] is not None:
                dotted = "it has both a color word and pitch dots"
            if isinstance(dotted, str):
                self.errors.at(
                    line,
                    f"{where}: cannot read its pitch dots: {dotted}; print the registration sheet again from Fabrary",
                )
                return
            pitch = dotted
        block.pictured.append(
            PicturedChange(
                count=int(found["count"]),
                action=ChangeAction(found["sign"]),
                pitch=pitch,
                page=line.page,
                where=str(line),
                text=line.text,
                image_box=(image.x0, image.x1, image.top, image.bottom),
            )
        )

    def change(self, block: _Block, line: _Line) -> None:
        where = f"matchup {block.name!r}: change line {line.text!r}"
        if line.images:
            self.pictured(block, line, where)
            return
        found = _CHANGE.fullmatch(line.text)
        if found is None or int(found["count"]) < 1:
            self.errors.at(
                line,
                f"matchup {block.name!r}: cannot parse change line {line.text!r} "
                "(expected '+Nx Name (Color)' or '-Nx Name', N at least 1)",
            )
            return
        name, pitch = _split_color(found["rest"])
        if line.dots:
            dotted = _dot_pitch(line)
            if name != found["rest"]:
                dotted = "it has both a color word and pitch dots"
            if isinstance(dotted, str):
                self.errors.at(
                    line,
                    f"{where}: cannot read its pitch dots: {dotted}; print the registration sheet again from Fabrary",
                )
                return
            pitch = dotted
        if name in PURPLE_CARD_NAMES and pitch in {Pitch.WHITE, Pitch.BLUE}:
            pitch = Pitch.PURPLE
        if name in YELLOW_PITCHLESS_NAMES and pitch is Pitch.YELLOW:
            pitch = Pitch.WHITE
        block.changes.append(
            MatchupChange(
                key=CardKey(name, pitch),
                count=int(found["count"]),
                action=ChangeAction(found["sign"]),
            )
        )


def _split_color(rest: str) -> tuple[str, Pitch]:
    """Split ``"Name (Red)"`` or a glued ``"Name(Red)"`` into name and pitch.

    Without a known color word (case-insensitive) the whole text is the name,
    white; an unknown word stays in the name (an unknown card later).
    """
    found = _COLOR.fullmatch(rest)
    if found and found["color"].casefold() in PITCH_WORDS:
        return found["name"], PITCH_WORDS[found["color"].casefold()]
    return rest, Pitch.WHITE


def _known_color(color: tuple[float, ...]) -> Pitch | None:
    """Return the pitch whose dot color this is, or ``None`` if unknown."""
    if len(color) != len(_DOT_COLORS[Pitch.RED]):
        return None
    for pitch, known in _DOT_COLORS.items():
        if math.dist(color, known) <= _COLOR_TOLERANCE:
            return pitch
    return None


def _dot_pitch(line: _Line, after: float | None = None) -> Pitch | str:
    """Return the pitch a line's dots give (their number), or the problem.

    The dots must start at or after ``after`` (default: the line's last word;
    a name image's right edge, less the kerning allowance, for an image line) (Fabrary places them
    from a kerned width estimate, so they may overlap it), be in one run, be
    1 to 4 and share one color. A color known for another number of dots
    is a problem; an unknown color (purple is unseen) leaves the number
    alone to decide.
    """
    dots = line.dots
    if dots[0].x0 < (line.last_word if after is None else after):
        return "they are not after the card name"
    if any(
        not -_DOT_ROUNDNESS <= right.x0 - left.x1 <= _DOT_SPACING
        for left, right in itertools.pairwise(dots)
    ):
        return "they are not in one row"
    if len(dots) > Pitch.PURPLE:
        return f"{len(dots)} dots (expected 1 to 4)"
    color = dots[0].color
    if any(
        len(dot.color) != len(color) or math.dist(dot.color, color) > _COLOR_TOLERANCE
        for dot in dots
    ):
        return "they have different colors"
    pitch = Pitch(len(dots))
    known = _known_color(color)
    if known is not None and known is not pitch:
        what = "1 dot" if len(dots) == 1 else f"{len(dots)} dots"
        return (
            f"{what} (pitch {pitch.value}, {pitch.name.lower()}) drawn in "
            f"{known.name.lower()}"
        )
    return pitch


def _parse_matchups(
    pages: Sequence[PdfPage], first: int, errors: _Errors
) -> tuple[FabraryMatchup, ...]:
    columns, name_size = _matchup_lines(pages, first, errors)
    blocks = [
        block
        for column in columns
        for block in _MatchupParser(column, name_size, errors).run()
    ]
    blocks.sort(
        key=lambda block: (block.first.page, block.first.top, block.first.column)
    )
    return tuple(
        matchup for block in blocks if (matchup := block.matchup()) is not None
    )


def parse_pdf_pages(pages: Sequence[PdfPage]) -> FabraryPdfExport:
    """Parse the words of a Fabrary decklist registration pdf (see ``read_pdf_pages``).

    Page 1 must be the registration sheet; its pitch columns may continue on
    the next pages, up to the page with "Total cards". The equipment table,
    pitch columns and "Total cards" are checked against their totals. The
    matchup pages follow (the first carries the "Matchup configurations"
    heading); a PDF without them has no matchups. Blocks flow in 2 columns,
    or 3 with Fabrary's "denser matchup grid"; the columns are found from
    where the matchup names start. Matchups are returned in reading order:
    blocks side by side are read left to right. A block whose lines continue
    at the top of the next page (same column) is joined.

    Raises:
        FabraryPdfError: every problem found, each naming its page and line.

    """
    errors = _Errors()
    if not pages:
        errors.page(1, "the PDF has no pages")
        errors.raise_if_any()
    sheet = _SheetParser(pages, errors)
    sheet.run()
    matchups = (
        ()
        if sheet.mixed
        else _parse_matchups(pages[sheet.used :], sheet.used + 1, errors)
    )
    errors.raise_if_any()
    warnings: list[str] = []
    lines = sheet.lines(warnings)
    return FabraryPdfExport(
        hero=sheet.hero,
        lines=lines,
        matchups=matchups,
        warnings=tuple(warnings),
        hero_image_box=(
            None
            if sheet.hero_image is None
            else (
                sheet.hero_image.x0,
                sheet.hero_image.x1,
                sheet.hero_image.top,
                sheet.hero_image.bottom,
            )
        ),
    )


_DAMAGED_PDF = (
    MalformedPDFException,
    PdfminerException,
    ValueError,
    TypeError,
    IndexError,
    KeyError,
    AttributeError,
)
"""What pdfplumber raises for damaged PDFs (a bad MediaBox leaks a raw
IndexError or TypeError from page construction)."""


def read_pdf_pages(source: Path | bytes | BinaryIO) -> tuple[PdfPage, ...]:
    """Return the words of every page of a PDF (a path, its bytes or a file).

    Page 1's words include the personal fields: never store or log them; pass
    them to ``parse_pdf_pages``, which drops them.

    Raises:
        FabraryPdfError: the data is not a readable PDF.
        OSError: the file can't be read.

    """
    data = _pdf_bytes(source)
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return tuple(_page(page) for page in pdf.pages)
    except _DAMAGED_PDF as error:
        msg = f"not a PDF file, or a damaged one ({error}); print the registration sheet again"
        raise FabraryPdfError([msg]) from error


def _pdf_bytes(source: Path | bytes | BinaryIO) -> bytes:
    if isinstance(source, Path):
        return source.read_bytes()
    if isinstance(source, bytes):
        return source
    return source.read()


def _page(page: Page) -> PdfPage:
    words = tuple(
        PdfWord(
            text=str(word["text"]),
            x0=float(word["x0"]),
            x1=float(word["x1"]),
            top=float(word["top"]),
            size=float(word["size"]),
        )
        for word in page.extract_words(extra_attrs=["size"])
    )
    dots = tuple(dot for curve in page.curves if (dot := _dot(curve)) is not None)
    images = tuple(
        PdfImage(
            x0=float(image["x0"]),
            x1=float(image["x1"]),
            top=float(image["top"]),
            bottom=float(image["bottom"]),
        )
        for image in page.images
    )
    return PdfPage(width=float(page.width), words=words, dots=dots, images=images)


def _dot(curve: Mapping[str, Any]) -> PdfDot | None:
    """Return a pdfplumber curve as a pitch dot: small, round and filled."""
    x0, x1 = float(curve["x0"]), float(curve["x1"])
    top, bottom = float(curve["top"]), float(curve["bottom"])
    width, height = x1 - x0, bottom - top
    low, high = _DOT_SIZES
    if (
        not curve.get("fill")
        or not low <= width <= high
        or abs(width - height) > _DOT_ROUNDNESS
    ):
        return None
    return PdfDot(x0, x1, top, bottom, _color(curve.get("non_stroking_color")))


def _color(value: object) -> tuple[float, ...]:
    """Return a fill color's components; ``()`` for anything else (a pattern)."""
    if isinstance(value, int | float):
        return (float(value),)
    if isinstance(value, tuple | list) and all(
        isinstance(part, int | float) for part in value
    ):
        return tuple(float(part) for part in value)
    return ()


def parse_pdf_export(source: Path | bytes | BinaryIO) -> FabraryPdfExport:
    """Read and parse a Fabrary decklist registration pdf (a path, its bytes or a file).

    Sheet names printed as images are then read with OCR
    (``read_image_names``); a reading problem stays on the line.

    Raises:
        FabraryPdfError: not a PDF, or every problem found in it (see
            ``parse_pdf_pages``).

    """
    data = _pdf_bytes(source)
    return read_image_names(data, parse_pdf_pages(read_pdf_pages(data)))


class DecklistDifference(BaseModel):
    """A name whose count differs between the PDF sheet and the card list txt.

    ``pitches`` are the pitches compared together: the PDF's "white or red"
    column and equipment table are compared with the card list txt's white and
    red versions of the name at once.
    """

    model_config = ConfigDict(frozen=True, strict=True)

    name: str
    pitches: tuple[Pitch, ...]
    pdf_count: int
    text_count: int

    def __str__(self) -> str:
        """Return e.g. ``"Sink Below (white or red): decklist registration pdf 3, card list txt 2"``."""
        colors = " or ".join(pitch.name.lower() for pitch in self.pitches)
        return (
            f"{self.name} ({colors}): decklist registration pdf {self.pdf_count}, card list txt "
            f"{self.text_count}"
        )


class DecklistComparison(BaseModel):
    """The result of ``compare_decklists``; ``matches`` when nothing differs."""

    model_config = ConfigDict(frozen=True, strict=True)

    pdf_hero: str
    text_hero: str
    differences: tuple[DecklistDifference, ...]

    @property
    def matches(self) -> bool:
        """Return whether hero and every count agree."""
        return self.pdf_hero == self.text_hero and not self.differences

    def messages(self) -> tuple[str, ...]:
        """Return one readable line per difference (hero first)."""
        hero = (
            ()
            if self.pdf_hero == self.text_hero
            else (
                f"hero: decklist registration pdf {self.pdf_hero!r}, card list txt {self.text_hero!r}",
            )
        )
        return hero + tuple(str(difference) for difference in self.differences)


IMAGE_NAME = "(a name printed as an image)"
"""How ``compare_decklists`` names a sheet entry drawn as an image that
matches no single card list txt name (with its reading, if any)."""

_Bucket = tuple[str, tuple[Pitch, ...]]


def _pictured_key(
    line: PdfCardLine,
    pitches: tuple[Pitch, ...],
    text_keys: Iterable[_Bucket],
    printed: set[_Bucket],
) -> _Bucket:
    """Return the card list txt name a sheet entry drawn as an image stands for."""
    names = [
        (name, bucket)
        for name, bucket in text_keys
        if bucket == pitches
        and not printed_as_text(name)
        and (name, bucket) not in printed
    ]
    if line.image_text is not None:
        reading = normalize_name(line.image_text)
        names = [key for key in names if normalize_name(key[0]) == reading]
    if len(names) == 1:
        return names[0]
    if line.image_text is None:
        return IMAGE_NAME, pitches
    return f"{IMAGE_NAME.removesuffix(')')} reading {line.image_text!r})", pitches


def _bucket(pitch: Pitch) -> tuple[Pitch, ...]:
    if pitch in {Pitch.WHITE, Pitch.RED}:
        return (Pitch.WHITE, Pitch.RED)
    return (pitch,)


def _pdf_hero(pdf: FabraryPdfExport, text_hero: str) -> str:
    """Return the PDF's hero name for the comparison with the txt's.

    A hero drawn as an image is the txt's hero when its reading equals it
    after ``normalize_name`` (and the PDF font can't print it); unread, the
    txt's hero (as sheet images do); a reading that doesn't fit is shown.
    """
    if pdf.hero_image_box is None:
        return pdf.hero
    reading = pdf.hero_image_text
    if reading is None:
        return text_hero
    if not printed_as_text(text_hero) and normalize_name(reading) == normalize_name(
        text_hero
    ):
        return text_hero
    return f"{IMAGE_NAME.removesuffix(')')} reading {reading!r})"


def compare_decklists(
    pdf: FabraryPdfExport, text: FabraryTextExport
) -> DecklistComparison:
    """Compare the PDF's page-1 decklist with a card list txt of the same deck.

    White and red versions of a name are compared together (the PDF can't
    tell them apart), as are equipment entries. A PDF name that may be cut
    matches the same text name, else the one text name starting with it
    (dots removed, same pitches); with none or several it is reported as
    printed. A name printed as an image (``name_as_image``) matches the
    text names (same pitches) that the PDF font can't print and the sheet
    doesn't list as text; when it was read (``image_text``) only one whose
    ``normalize_name`` equals the reading's. With exactly one match it is
    that name, else it is reported as ``IMAGE_NAME`` (with the reading). It
    never raises: the caller decides what a mismatch means.
    """
    counts: dict[tuple[str, tuple[Pitch, ...]], list[int]] = {}
    for card in text.lines:
        key = (card.key.name, _bucket(card.key.pitch))
        counts.setdefault(key, [0, 0])[1] += card.count
    text_keys = list(counts)
    printed = {
        (line.name, _bucket(line.column.pitches[-1]))
        for line in pdf.lines
        if not line.name_as_image
    }
    for line in pdf.lines:
        key = (line.name, _bucket(line.column.pitches[-1]))
        if line.name_as_image:
            key = _pictured_key(line, key[1], text_keys, printed)
        elif line.truncated and key not in counts:
            prefix = line.name
            for ellipsis in _ELLIPSES:
                prefix = prefix.removesuffix(ellipsis)
            starts = [
                (name, pitches)
                for name, pitches in text_keys
                if pitches == key[1] and name.startswith(prefix)
            ]
            if len(starts) == 1:
                key = starts[0]
        counts.setdefault(key, [0, 0])[0] += line.count
    differences = tuple(
        DecklistDifference(
            name=name, pitches=pitches, pdf_count=pdf_count, text_count=text_count
        )
        for (name, pitches), (pdf_count, text_count) in sorted(counts.items())
        if pdf_count != text_count
    )
    return DecklistComparison(
        pdf_hero=_pdf_hero(pdf, text.hero),
        text_hero=text.hero,
        differences=differences,
    )
