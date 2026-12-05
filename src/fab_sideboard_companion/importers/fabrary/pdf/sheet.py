"""Parser of the registration sheet: page 1 and the pages its decklist continues on."""

import re
from typing import TYPE_CHECKING

from fab_sideboard_companion.importers.fabrary.pdf.models import (
    PURPLE_CARD_NAMES,
    YELLOW_PITCHLESS_NAMES,
    PdfCardLine,
    SheetColumn,
)
from fab_sideboard_companion.importers.fabrary.pdf.words import (
    MATCHUP_HEADING,
    join_words,
    word_rows,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from fab_sideboard_companion.importers.fabrary.pdf.models import (
        PdfImage,
        PdfPage,
        PdfWord,
    )
    from fab_sideboard_companion.importers.fabrary.pdf.words import Errors

# Layout constants, measured on Deck 1's export (jsPDF, points).
_CELL_GAP = 20.0
"""A horizontal gap wider than this starts a new cell on page 1."""
_COUNT_GAP = 6.0
"""A gap wider than this before an all-digit word also starts a new cell."""
_LABEL_TOLERANCE = 3.0
"""The "Hero" label starts within this of the "Full Name" label's left edge;
a wrapped card name starts within this of its column's name start."""
_TITLE = "deck registration sheet"
_EQUIPMENT_LABEL = "Weapon / Equipment"
_PITCH_HEADINGS = ("Pitch 0 / Pitch 1 (Red)", "Pitch 2 (Yellow)", "Pitch 3 (Blue)")
_PITCH_TOTALS = ("Total Pitch 0 / Pitch 1", "Total Pitch 2", "Total Pitch 3")
_MADE_WITH = "made with love at the fabrary"
_ENTRY = re.compile(r"(?P<count>[0-9]+) (?P<name>\S.*)")
_EQUIPMENT_TOTAL = re.compile(r"(?P<count>[0-9]+) Total Weapon / Equipment")
_PITCH_TOTAL = re.compile(r"(?P<count>[0-9]+) (?P<label>Total Pitch .*)")
_TOTAL_CARDS = re.compile(r"Total cards:\s*(?P<count>[0-9]+)")
_PITCH_COLUMNS = (SheetColumn.WHITE_OR_RED, SheetColumn.YELLOW, SheetColumn.BLUE)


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
    return any(join_words(row).casefold() == MATCHUP_HEADING for row in rows)


class SheetParser:
    """Reads the sheet: hero, equipment table, pitch columns and totals.

    The sheet starts on page 1; the pitch columns may continue on the next
    pages (no headings there), up to the page with "Total cards".
    """

    def __init__(self, pages: Sequence[PdfPage], errors: Errors) -> None:
        """Start on page 1, collecting problems in ``errors``."""
        self.pages = pages
        self.page = pages[0]
        self.current = 1
        self.used = 1
        self.mixed = False
        self.name_x: dict[int, float] = {}
        self.errors = errors
        self.rows = word_rows(self.page.words)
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
        if not self.rows or join_words(self.rows[0]).casefold() != _TITLE:
            self.errors.page(
                1,
                "not a Fabrary deck registration sheet (no 'DECK REGISTRATION "
                "SHEET' title); print the registration sheet again from Fabrary",
            )
            return
        self.check_no_dots(1)
        label = self.find(lambda cells: join_words(cells[0]) == _EQUIPMENT_LABEL)
        if label is None:
            self.errors.page(1, f"no '{_EQUIPMENT_LABEL}' table")
            return
        self.read_hero(label)
        headings = self.find(
            lambda cells: tuple(join_words(cell) for cell in cells) == _PITCH_HEADINGS
        )
        if headings is None or headings < label:
            quoted = ", ".join(f"'{heading}'" for heading in _PITCH_HEADINGS)
            self.errors.page(1, f"no pitch column headings ({quoted})")
            return
        self.centers = tuple(_center(cell) for cell in _cells(self.rows[headings]))
        equipment = self.read_equipment(label, headings)
        self.read_pitch_columns(headings + 1, equipment)

    def find(self, test: Callable[[list[list[PdfWord]]], bool]) -> int | None:
        """Return the index of the first row whose cells pass ``test``."""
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
            (row[0].x0 for row in rows if join_words(row[:2]) == "Full Name"), None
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
        self.hero = join_words(words)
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
        """Add the entry of an ``N Name`` match."""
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
                text, column = join_words(cell), self.column(cell)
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
            following = word_rows(self.pages[self.used].words)
            if _is_matchup_page(following):
                if join_words(following[0]).casefold() != MATCHUP_HEADING:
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
            text, column = join_words(cell), self.column(cell)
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
        text = join_words(cell)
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
        """Record a column's total line, checking it is under its own column."""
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
        """Check the column totals and "Total cards" against the entries."""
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


ELLIPSES = ("...", "\u2026")


def split_sheet_name(printed: str) -> tuple[str, bool]:
    """Return a sheet name's card name and whether it may be cut short.

    "Front / Back" (one slash with spaces around it) is a double-faced card:
    the front face is returned, complete even when the back face is cut. A
    single card's name can contain " // " ("Arcane Seeds // Life"), which is
    kept. Otherwise the printed text is returned as is; ending in "..." (or
    "\u2026") it may be cut (or be a real name such as "And Again...").
    """
    visible = printed
    for ellipsis in ELLIPSES:
        visible = visible.removesuffix(ellipsis)
    front, slash, _ = visible.partition(" / ")
    if slash:
        return front, False
    if visible.endswith(" /") and not visible.endswith("//"):
        return visible.removesuffix(" /"), False
    return printed, printed.endswith(ELLIPSES)
