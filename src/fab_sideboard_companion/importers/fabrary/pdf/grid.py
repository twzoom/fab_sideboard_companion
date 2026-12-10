"""The matchup pages' columns (the 2- or 3-column grid) and the text lines in them."""

import itertools
import math
from collections import Counter
from typing import TYPE_CHECKING, NamedTuple

from fab_sideboard_companion.importers.fabrary.pdf.models import TURN_ORDERS
from fab_sideboard_companion.importers.fabrary.pdf.words import (
    MATCHUP_HEADING,
    Line,
    join_words,
    word_rows,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from fab_sideboard_companion.importers.fabrary.pdf.models import (
        PdfDot,
        PdfImage,
        PdfPage,
        PdfWord,
    )
    from fab_sideboard_companion.importers.fabrary.pdf.words import Errors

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
_DENSE_BODY_MAX = 9.5
"""A body font up to this size is the denser grid's (9 pt; the normal one's is
10 pt): it tells the grids apart when only the first column has names."""
_COLUMN_GUTTER = 17.0
"""The gap between two matchup columns (both grids). Columns have equal widths
and the page equal margins (the first column's x), so the column starts of
an N-column grid are ``margin + i * (width - 2 * margin + gutter) / N``."""
COLUMN_TOLERANCE = 3.0
"""Matchup column starts this close are one; a word, dot or image starting this
far left of a column start is in that column; a found start may be this far
from where its grid puts it."""
_MATCHUP_SUBHEADING = "(relative to default deck configuration)"
_BODY_PHRASES = (
    *(tuple(order.casefold().split()) for order in TURN_ORDERS),
    ("cards", "in", "deck"),
)
"""Words of the turn order and size lines (casefolded): their font is the body's."""


class _Grid(NamedTuple):
    """The matchup columns of the matchup pages: where each starts (x).

    ``count`` is the grid's number of columns (2 or 3), which may be more than
    the starts found; ``page_width`` is the matchup pages' width.
    """

    starts: tuple[float, ...]
    labels: tuple[str, ...]
    count: int
    page_width: float

    def column(self, x: float) -> int:
        """Return the column of a word, dot or image starting at ``x``."""
        return sum(1 for start in self.starts[1:] if x + COLUMN_TOLERANCE >= start)

    def end(self, column: int) -> float:
        """Return where the next column starts (infinity for the last one)."""
        return self.starts[column + 1] if column + 1 < len(self.starts) else math.inf

    def wrap_width(self) -> float:
        """Return a column's width, where Fabrary wraps a note's lines.

        Measured: 260.8 pt in the 2-column grid (10 pt text), 168.2 pt in the
        3-column one (9 pt text); a printed line may reach up to 0.8 pt past it.
        """
        step = (self.page_width - 2 * self.starts[0] + _COLUMN_GUTTER) / self.count
        return step - _COLUMN_GUTTER


class MatchupColumn(NamedTuple):
    """One matchup column's lines, page after page, with its start and wrap width (x, points)."""

    lines: list[Line]
    start: float
    wrap_width: float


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
    """Return column starts sorted, those within ``COLUMN_TOLERANCE`` as one."""
    starts: list[float] = []
    for start in sorted(found):
        if not starts or start - starts[-1] > COLUMN_TOLERANCE:
            starts.append(start)
    return starts


def _name_starts(words: Iterable[PdfWord], name_size: float) -> list[float]:
    """Return where the matchup names of a page start (x).

    Names in one row are told apart by the gap between them.
    """
    found: list[float] = []
    for row in word_rows(word for word in words if word.size > name_size):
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
            abs(start - (margin + index * step)) <= COLUMN_TOLERANCE
            for index, start in enumerate(starts)
        ):
            return count
    return None


def _grid(
    pages: Sequence[tuple[int, PdfPage, list[PdfWord]]],
    name_size: float,
    errors: Errors,
) -> _Grid | None:
    """Find the matchup columns: where the matchup names start, on any page.

    Every column has names (blocks fill rows left to right), so a page that
    only continues blocks uses the columns found on the others. The starts of
    all pages together must fit one of Fabrary's grids (``_grid_size``):
    ``None``, with an error on the page whose names break it, otherwise. No
    names at all give one column (its lines are then errors). Columns are never
    split at a fixed x. A matchup name drawn entirely as an image gives no
    name-size word, so its column start can be missed (the parse still fails,
    with a less clear message). One start fits both grids: the body size
    (``_DENSE_BODY_MAX``) picks the grid, whose width the notes need.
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
    if len(starts) == 1:
        count = 3 if name_size - _NAME_SIZE_STEP <= _DENSE_BODY_MAX else 2
    starts = starts or [0.0]
    width = pages[0][1].width
    return _Grid(tuple(starts), _GRID_LABELS[count][: len(starts)], count, width)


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
    errors: Errors,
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


def matchup_lines(
    pages: Sequence[PdfPage], first: int, errors: Errors
) -> tuple[list[MatchupColumn], float]:
    """Return each matchup column (its lines, page after page) and the name size.

    ``first`` is the page number of ``pages[0]``, which must carry the
    "Matchup configurations" heading. Words go to the column (``_grid``)
    they start in; a line running into the next column is an error.
    """
    read: list[tuple[int, PdfPage, list[PdfWord]]] = []
    for page_number, page in enumerate(pages, first):
        rows = word_rows(page.words)
        texts = [join_words(row).casefold() for row in rows]
        if page_number == first and MATCHUP_HEADING not in texts:
            errors.page(
                first,
                "expected the 'Matchup configurations' heading; print the registration sheet again from Fabrary",
            )
            return [], 0.0
        words = [
            word
            for row, text in zip(rows, texts, strict=True)
            if text not in {MATCHUP_HEADING, _MATCHUP_SUBHEADING}
            for word in row
        ]
        read.append((page_number, page, words))
    if not any(words for _, _, words in read):
        return [], 0.0
    name_size = _name_size(row for _, _, words in read for row in word_rows(words))
    grid = _grid(read, name_size, errors)
    if grid is None:
        return [], name_size
    wrap_width = grid.wrap_width()
    columns = [MatchupColumn([], start, wrap_width) for start in grid.starts]
    for page_number, page, words in read:
        placed: set[PdfDot] = set()
        pictured: set[PdfImage] = set()
        for column, (lines, _, _) in enumerate(columns):
            mine = [word for word in words if grid.column(word.x0) == column]
            for number, row in enumerate(word_rows(mine), 1):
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
                line = Line(
                    page_number,
                    column,
                    grid.labels[column],
                    number,
                    row[0].top,
                    size,
                    join_words(row),
                    row[0].x1,
                    row[-1].x0,
                    dots,
                    images,
                    row[0].x0,
                    row[-1].x1,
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
