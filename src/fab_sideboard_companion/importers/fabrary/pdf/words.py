"""Text lines of PDF words and located errors, shared by the sheet, matchup and reader code."""

from typing import TYPE_CHECKING, NamedTuple

from fab_sideboard_companion.importers.fabrary.pdf.models import FabraryPdfError

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fab_sideboard_companion.importers.fabrary.pdf.models import (
        PdfDot,
        PdfImage,
        PdfWord,
    )

_ROW_TOLERANCE = 2.0
"""Words whose tops differ by at most this much are on the same line."""
DOT_ROUNDNESS = 1.0
"""A pitch dot's width and height differ by at most this much."""
MATCHUP_HEADING = "matchup configurations"


class Errors:
    """Errors sorted by (page, column, line) when raised."""

    def __init__(self) -> None:
        """Start with no errors."""
        self.found: list[tuple[tuple[int, int, int], str]] = []

    def page(self, page: int, message: str) -> None:
        """Report a problem with a page."""
        self.found.append(((page, -1, 0), f"page {page}: {message}"))

    def sheet(self, page: int, line: int, message: str) -> None:
        """Report a problem on a line of a sheet page."""
        self.found.append(((page, 0, line), f"page {page}, line {line}: {message}"))

    def at(self, line: Line, message: str) -> None:
        """Report a problem on a matchup page line."""
        where = (line.page, line.column, line.number)
        self.found.append((where, f"{line}: {message}"))

    def raise_if_any(self) -> None:
        """Raise ``FabraryPdfError`` with every problem, if there is one."""
        if self.found:
            raise FabraryPdfError(
                [message for _, message in sorted(self.found, key=_location)]
            )


def _location(error: tuple[tuple[int, int, int], str]) -> tuple[int, int, int]:
    """Sort errors by where they are; errors at one place keep their order."""
    return error[0]


class Line(NamedTuple):
    """A text line of a matchup page column, with the dots and images on it.

    ``column`` counts from 0 (left); ``label`` names it ("left column").
    ``first_end`` is where its first word ends and ``last_word`` where its
    last word starts (x); ``x0`` is where it starts and ``x1`` where it ends.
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
    x0: float
    x1: float

    def __str__(self) -> str:
        """Return the line's place, as errors name it."""
        return f"page {self.page}, {self.label}, line {self.number}"


def word_rows(words: Iterable[PdfWord]) -> list[list[PdfWord]]:
    """Group words into lines (by top), each sorted left to right."""
    rows: list[list[PdfWord]] = []
    for word in sorted(words, key=lambda word: (word.top, word.x0)):
        if rows and abs(word.top - rows[-1][0].top) <= _ROW_TOLERANCE:
            rows[-1].append(word)
        else:
            rows.append([word])
    return [sorted(row, key=lambda word: word.x0) for row in rows]


def join_words(words: Iterable[PdfWord]) -> str:
    """Return the words' texts, separated by single spaces."""
    return " ".join(word.text for word in words)
