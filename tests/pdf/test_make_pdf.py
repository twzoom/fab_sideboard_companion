"""``make_pdf`` tests: real layouts, read back with pdfplumber.

They need Pango (``scripts/setup_pango.py`` on Windows) and fail without it.
"""

from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.pdf import render
from fab_sideboard_companion.pdf.render import long_matchups, make_pdf
from fab_sideboard_companion.pdf.settings import PdfSettings
from tests.pdf.pdf_checks import (
    assert_words_inside,
    position,
    printed_words,
    read_pages,
    split_matchups,
)
from tests.pdf.sheets import INFO, mid_sized, tall

if TYPE_CHECKING:
    from weasyprint.document import Document

    from fab_sideboard_companion.pdf.sheet import MatchupSheet

pytestmark = pytest.mark.slow

PINNED = PdfSettings.defaults().model_copy(update={"font_pt": 10, "columns": 2})
"""The geometry these tests are tuned to, whatever the defaults are."""


def _long_case() -> tuple[list[MatchupSheet], list[str], list[tuple[str, str]]]:
    """Return two fillers, a matchup longer than a column and a short tail.

    Also every note word, and each matchup's heading with its last word.
    """
    blocks = [
        tall("Filler", "f", 12),
        tall("Fillerb", "g", 12),
        tall("Longhero", "w", 70),
        tall("Tailhero", "t", 10),
    ]
    sheets = [sheet for sheet, _words in blocks]
    every = [word for _sheet, words in blocks for word in words]
    ends = [(sheet.hero, words[-1]) for sheet, words in blocks]
    return sheets, every, ends


def _count_layouts(monkeypatch: pytest.MonkeyPatch) -> list[Document]:
    """Return the list every later ``render._layout`` result is appended to."""
    layout = render._layout
    documents: list[Document] = []

    def counting(html: str) -> Document:
        documents.append(layout(html))
        return documents[-1]

    monkeypatch.setattr(render, "_layout", counting)
    return documents


def test_lays_out_once(monkeypatch: pytest.MonkeyPatch) -> None:
    sheets = mid_sized(24)[0]
    assert long_matchups(sheets, PINNED, INFO) == frozenset()
    documents = _count_layouts(monkeypatch)
    made = make_pdf(sheets, PINNED, INFO)
    assert len(documents) == 1
    assert made.page_count == len(documents[0].pages) == len(read_pages(made.pdf))


def test_lays_out_twice_with_a_long_matchup(monkeypatch: pytest.MonkeyPatch) -> None:
    sheets = _long_case()[0]
    assert long_matchups(sheets, PINNED, INFO) == {2}
    documents = _count_layouts(monkeypatch)
    made = make_pdf(sheets, PINNED, INFO)
    assert len(documents) == 2
    assert made.page_count == len(documents[1].pages) == len(read_pages(made.pdf))


@pytest.mark.parametrize("font_pt", [7, 11.5])
def test_prints_at_the_font_size(font_pt: float) -> None:
    sheets, ends = mid_sized(3)
    settings = PINNED.model_copy(update={"font_pt": font_pt})
    made = make_pdf(sheets, settings, INFO)
    word = position(made.pdf, settings, ends[0][1])[2]
    assert word.size == pytest.approx(font_pt, abs=0.1)


def test_keeps_matchups_together() -> None:
    sheets, ends = mid_sized(17)
    made = make_pdf(sheets, PINNED, INFO)
    assert made.page_count > 1
    assert long_matchups(sheets, PINNED, INFO) == frozenset()
    assert split_matchups(made.pdf, PINNED, ends) == []
    assert_words_inside(made.pdf, PINNED)


def test_long_matchup_splits_in_place() -> None:
    # Two fillers share the first column; the long matchup starts below them
    # and goes on in the second column; the tail follows it.
    sheets, every, ends = _long_case()
    made = make_pdf(sheets, PINNED, INFO)
    assert printed_words(made.pdf, PINNED, every) == sorted(every)
    assert_words_inside(made.pdf, PINNED)
    assert split_matchups(made.pdf, PINNED, ends) == ["Longhero"]
    assert position(made.pdf, PINNED, ends[1][1])[:2] == (0, 0)
    assert position(made.pdf, PINNED, "Longhero")[:2] == (0, 0)
    assert position(made.pdf, PINNED, ends[2][1])[:2] == (0, 1)


def test_note_with_breaks() -> None:
    """Notes with breaks, blank lines and indentation stay whole and print."""
    sheets, ends = mid_sized(24)
    broken = []
    for sheet in sheets:
        words = sheet.note.split()
        groups = [
            " ".join(words[start : start + 4]) for start in range(0, len(words), 4)
        ]
        broken.append(replace(sheet, note="\n\n  ".join(groups)))
    # At 10 pt some of them are longer than a column.
    settings = PINNED.model_copy(update={"font_pt": 8})
    assert long_matchups(broken, settings, INFO) == frozenset()
    made = make_pdf(broken, settings, INFO)
    assert split_matchups(made.pdf, settings, ends) == []
    last = [end for _, end in ends]
    assert printed_words(made.pdf, settings, last) == sorted(last)
