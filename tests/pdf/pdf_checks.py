"""Read rendered PDFs back with pdfplumber and check where the text landed.

Fonts differ between systems, so nothing here depends on exact text widths.
"""

import importlib
import io
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pdfplumber

from fab_sideboard_companion.pdf.render import (
    COLUMN_GAP_PX,
    FOOTER_MARGIN_MM,
    fit_pdf,
    load_weasyprint,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from fab_sideboard_companion.pdf.render import PrintInfo
    from fab_sideboard_companion.pdf.settings import PdfSettings
    from fab_sideboard_companion.pdf.sheet import MatchupSheet

POINTS_PER_MM = 72 / 25.4
COLUMN_GAP = COLUMN_GAP_PX * 0.75
"""The template's column gap, in points."""
FOOTER_PT = 7
TOLERANCE = 1.0


def render_pdf(html: str) -> tuple[bytes, int]:
    """Return the PDF of ``html`` and its page count (needs Pango)."""
    load_weasyprint()
    weasyprint = importlib.import_module("weasyprint")
    document = weasyprint.HTML(string=html).render()
    target = io.BytesIO()
    document.write_pdf(target)
    return target.getvalue(), len(document.pages)


def render_sheets(
    sheets: Sequence[MatchupSheet],
    settings: PdfSettings,
    info: PrintInfo,
    *,
    font_pt: float | None = None,
) -> tuple[bytes, int]:
    """Return the PDF of ``sheets`` at one font size and its page count."""
    size = settings.base_font_pt if font_pt is None else font_pt
    pinned = settings.model_copy(update={"base_font_pt": size, "min_font_pt": size})
    fit = fit_pdf(sheets, pinned, info)
    return fit.pdf, fit.page_count


@dataclass(frozen=True, slots=True)
class Word:
    """One extracted word: its page (from 0), box and font size, in points."""

    page: int
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    size: float


@dataclass(frozen=True, slots=True)
class Page:
    """One page's size and words."""

    width: float
    height: float
    words: tuple[Word, ...]


def _word(page: int, word: dict[str, Any]) -> Word:
    return Word(
        page,
        word["text"],
        word["x0"],
        word["x1"],
        word["top"],
        word["bottom"],
        word["size"],
    )


def read_pages(pdf: bytes) -> list[Page]:
    """Return the pages of ``pdf`` with their words in reading order."""
    with pdfplumber.open(io.BytesIO(pdf)) as document:
        return [
            Page(
                page.width,
                page.height,
                tuple(
                    _word(number, word)
                    for word in page.extract_words(extra_attrs=["size"])
                ),
            )
            for number, page in enumerate(document.pages)
        ]


def content_bottom(page: Page, settings: PdfSettings) -> float:
    """Return where the body text must end, from the top of the page."""
    margin = settings.margin_mm
    if settings.footer:
        margin = max(margin, FOOTER_MARGIN_MM)
    return page.height - margin * POINTS_PER_MM


def column_ranges(page: Page, settings: PdfSettings) -> list[tuple[float, float]]:
    """Return the x range of every column of ``page``."""
    margin = settings.margin_mm * POINTS_PER_MM
    gaps = COLUMN_GAP * (settings.columns - 1)
    width = (page.width - 2 * margin - gaps) / settings.columns
    starts = (margin + i * (width + COLUMN_GAP) for i in range(settings.columns))
    return [(start, start + width) for start in starts]


def column_of(word: Word, page: Page, settings: PdfSettings) -> int:
    """Return the column ``word`` lies in; fail if it is in none."""
    for index, (left, right) in enumerate(column_ranges(page, settings)):
        if word.x0 >= left - TOLERANCE and word.x1 <= right + TOLERANCE:
            return index
    msg = f"not inside one column: {word}"
    raise AssertionError(msg)


def is_footer(word: Word, page: Page, settings: PdfSettings) -> bool:
    """Whether ``word`` is footer text: 7 pt, below the content box."""
    return (
        settings.footer
        and word.top >= content_bottom(page, settings) - TOLERANCE
        and abs(word.size - FOOTER_PT) < 0.1
    )


def assert_words_inside(pdf: bytes, settings: PdfSettings) -> None:
    """Fail unless every word is on its page, in the content box and a column.

    Footer words only have to lie inside the page.
    """
    top = settings.margin_mm * POINTS_PER_MM
    for page in read_pages(pdf):
        for word in page.words:
            assert word.x0 >= -TOLERANCE, word
            assert word.x1 <= page.width + TOLERANCE, word
            assert word.bottom <= page.height + TOLERANCE, word
            if is_footer(word, page, settings):
                continue
            assert word.top >= top - TOLERANCE, word
            assert word.bottom <= content_bottom(page, settings) + TOLERANCE, word
            column_of(word, page, settings)


def position(pdf: bytes, settings: PdfSettings, text: str) -> tuple[int, int, Word]:
    """Return page, column and box of the one word ``text``."""
    pages = read_pages(pdf)
    found = [word for page in pages for word in page.words if word.text == text]
    assert len(found) == 1, f"{text!r} found {len(found)} times"
    word = found[0]
    return word.page, column_of(word, pages[word.page], settings), word


def split_matchups(
    pdf: bytes,
    settings: PdfSettings,
    ends: Sequence[tuple[str, str]],
    *,
    skip: Collection[int] = (),
) -> list[str]:
    """Return the matchups that are not kept together.

    ``ends`` holds each matchup's heading word and the last word of its note,
    both unique in the document. A matchup is split when the two are not on the
    same page and in the same column. ``skip`` holds the indexes of the
    matchups that may split (the long ones).
    """
    pages = read_pages(pdf)
    places: dict[str, list[tuple[int, int]]] = {}
    for page in pages:
        for word in page.words:
            if not is_footer(word, page, settings):
                place = (word.page, column_of(word, page, settings))
                places.setdefault(word.text, []).append(place)
    split: list[str] = []
    for index, (heading, last) in enumerate(ends):
        if index in skip:
            continue
        assert len(places[heading]) == 1, heading
        assert len(places[last]) == 1, last
        if places[heading] != places[last]:
            split.append(heading)
    return split


def printed_words(data: bytes, settings: PdfSettings, words: list[str]) -> list[str]:
    """Return ``words`` sorted, one entry per time they are printed."""
    wanted = set(words)
    return sorted(
        word.text
        for page in read_pages(data)
        for word in page.words
        if word.text in wanted and not is_footer(word, page, settings)
    )
