"""Shrink-to-fit tests (``fit_pdf``): real layouts, read back with pdfplumber.

They need Pango (``scripts/setup_pango.py`` on Windows) and fail without it.
"""

from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.pdf import render
from fab_sideboard_companion.pdf.render import (
    fit_pdf,
    long_matchups,
    render_html,
    render_pdf,
    render_sheets,
)
from fab_sideboard_companion.pdf.settings import PdfSettings, PdfVersion
from fab_sideboard_companion.pdf.sheet import TagStat
from tests.pdf.pdf_checks import (
    assert_words_inside,
    content_bottom,
    position,
    printed_words,
    read_pages,
    split_matchups,
)
from tests.pdf.sheets import INFO, mid_sized, tall

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from weasyprint.document import Document

    from fab_sideboard_companion.pdf.render import PrintInfo
    from fab_sideboard_companion.pdf.sheet import MatchupSheet

pytestmark = pytest.mark.slow

FULL = PdfSettings.defaults(PdfVersion.FULL)


def _grid(top: float, bottom: float) -> list[float]:
    """Return the 0.25 pt steps from ``top`` down to ``bottom``."""
    return [top - 0.25 * step for step in range(round((top - bottom) / 0.25) + 1)]


def _pages(sheets: Sequence[MatchupSheet], settings: PdfSettings, size: float) -> int:
    return render_sheets(sheets, settings, INFO, font_pt=size)[1]


def test_shrinks_to_save_a_page() -> None:
    sheets, ends = mid_sized(24)
    smallest = _pages(sheets, FULL, FULL.min_font_pt)
    assert _pages(sheets, FULL, FULL.base_font_pt) > smallest
    fit = fit_pdf(sheets, FULL, INFO)
    assert FULL.min_font_pt <= fit.font_pt < FULL.base_font_pt
    assert fit.page_count == smallest == len(read_pages(fit.pdf))
    # It is the largest: the next candidate above it needs more pages.
    assert _pages(sheets, FULL, fit.font_pt + 0.25) > fit.page_count
    assert split_matchups(fit.pdf, FULL, ends) == []


def test_keeps_base_when_shrinking_saves_nothing() -> None:
    fit = fit_pdf(mid_sized(2)[0], FULL, INFO)
    assert fit.pdf.startswith(b"%PDF")
    assert (fit.font_pt, fit.page_count) == (FULL.base_font_pt, 1)


def test_stats_take_part_in_shrink_to_fit() -> None:
    def pair(count: int) -> list[MatchupSheet]:
        return [tall("Alpha", "a", count)[0], tall("Beta", "b", count)[0]]

    # The longest notes that still print on one page at the base size.
    for count in range(70, 30, -1):
        if (
            not long_matchups(pair(count), FULL, INFO)
            and _pages(pair(count), FULL, FULL.base_font_pt) == 1
        ):
            break
    else:
        pytest.fail("no pair of matchups fits one page")
    fit = fit_pdf(pair(count), FULL, INFO)
    assert (fit.font_pt, fit.page_count) == (FULL.base_font_pt, 1)
    stats = (TagStat("kw:go-again", "go again", 18, 30),)
    with_stats = [replace(sheet, stats=stats) for sheet in pair(count)]
    fit = fit_pdf(with_stats, FULL, INFO)
    assert fit.font_pt < FULL.base_font_pt or fit.page_count > 1
    assert_words_inside(fit.pdf, FULL)


def test_never_below_minimum() -> None:
    sheets, ends = mid_sized(60)
    smallest = _pages(sheets, FULL, FULL.min_font_pt)
    assert smallest > 1
    fit = fit_pdf(sheets, FULL, INFO)
    assert fit.font_pt >= FULL.min_font_pt
    assert fit.page_count == smallest
    words = [word for end in ends for word in end]
    assert printed_words(fit.pdf, FULL, words) == sorted(words)
    assert_words_inside(fit.pdf, FULL)


def test_prints_at_the_minimum_when_only_it_reaches_the_target() -> None:
    settings = FULL.model_copy(update={"base_font_pt": FULL.min_font_pt + 0.25})
    for count in range(1, 80):
        sheets = mid_sized(count)[0]
        smallest = _pages(sheets, settings, settings.min_font_pt)
        if _pages(sheets, settings, settings.base_font_pt) > smallest:
            break
    else:
        pytest.fail("no set needs more pages at the base than at the minimum")
    fit = fit_pdf(sheets, settings, INFO)
    assert (fit.font_pt, fit.page_count) == (settings.min_font_pt, smallest)


def test_fit_both_versions() -> None:
    sheets = [
        replace(sheet, short_note=f"Short note {number}.")
        for number, sheet in enumerate(mid_sized(24)[0])
    ]
    compact_settings = PdfSettings.defaults(PdfVersion.COMPACT)
    full = fit_pdf(sheets, FULL, INFO)
    compact = fit_pdf(sheets, compact_settings, INFO)
    assert compact.page_count <= full.page_count
    assert compact.font_pt >= compact_settings.min_font_pt
    assert_words_inside(full.pdf, FULL)
    assert_words_inside(compact.pdf, compact_settings)


def test_fit_keeps_matchups_together() -> None:
    sheets, ends = mid_sized(17)
    fit = fit_pdf(sheets, FULL, INFO)
    assert fit.font_pt < FULL.base_font_pt
    assert long_matchups(sheets, FULL, INFO, font_pt=fit.font_pt) == frozenset()
    assert split_matchups(fit.pdf, FULL, ends) == []
    assert_words_inside(fit.pdf, FULL)


def test_fit_long_matchup_per_size() -> None:
    # Two fillers share the first column; the long note is longer than a column
    # at the base size only; the tail follows it in the second column.
    blocks = [
        tall("Filler", "f", 30),
        tall("Fillerb", "g", 30),
        tall("Longhero", "w", 58),
        tall("Tailhero", "t", 10),
    ]
    sheets = [sheet for sheet, _words in blocks]
    ends = [(sheet.hero, words[-1]) for sheet, words in blocks]
    assert long_matchups(sheets, FULL, INFO) == {2}
    fit = fit_pdf(sheets, FULL, INFO)
    assert fit.font_pt < FULL.base_font_pt
    assert long_matchups(sheets, FULL, INFO, font_pt=fit.font_pt) == frozenset()
    assert fit.page_count == 1
    every = [word for _sheet, words in blocks for word in words]
    assert printed_words(fit.pdf, FULL, every) == sorted(every)
    assert_words_inside(fit.pdf, FULL)
    assert split_matchups(fit.pdf, FULL, ends) == []
    # The first column has room below the fillers, but not enough for all of it.
    page, column, above = position(fit.pdf, FULL, ends[1][1])
    assert (page, column) == (0, 0)
    room = content_bottom(read_pages(fit.pdf)[0], FULL) - above.bottom
    page, column, heading = position(fit.pdf, FULL, "Longhero")
    assert (page, column) == (0, 1)
    height = position(fit.pdf, FULL, ends[2][1])[2].bottom - heading.top
    assert 5 * fit.font_pt < room < height
    # The control: with the base size's long set it would split.
    html = render_html(sheets, FULL, INFO, font_pt=fit.font_pt, long={2})
    assert split_matchups(render_pdf(html)[0], FULL, ends) == ["Longhero"]


@pytest.mark.parametrize(
    ("base", "minimum", "larger"),
    [
        (10, 7, _grid(10, 7.25)),
        (9.9, 8.1, [9.9, *_grid(9.75, 8.25)]),
        (8, 8, []),
    ],
)
def test_fit_lays_out_each_size_once(
    monkeypatch: pytest.MonkeyPatch,
    base: float,
    minimum: float,
    larger: list[float],
) -> None:
    settings = FULL.model_copy(update={"base_font_pt": base, "min_font_pt": minimum})
    probe = render.long_matchups
    html = render.render_html
    probed: list[float | None] = []
    rendered: list[float | None] = []

    def counting_probe(
        sheets: Sequence[MatchupSheet],
        settings: PdfSettings,
        info: PrintInfo,
        *,
        font_pt: float | None = None,
    ) -> frozenset[int]:
        probed.append(font_pt)
        return probe(sheets, settings, info, font_pt=font_pt)

    def counting_html(
        sheets: Sequence[MatchupSheet],
        settings: PdfSettings,
        info: PrintInfo,
        *,
        font_pt: float | None = None,
        long: Collection[int] = frozenset(),
    ) -> str:
        rendered.append(font_pt)
        return html(sheets, settings, info, font_pt=font_pt, long=long)

    documents: list[Document] = []
    layout = render._layout_sheets

    def counting_layout(
        sheets: Sequence[MatchupSheet],
        settings: PdfSettings,
        info: PrintInfo,
        font_pt: float | None,
    ) -> Document:
        documents.append(layout(sheets, settings, info, font_pt))
        return documents[-1]

    monkeypatch.setattr(render, "long_matchups", counting_probe)
    monkeypatch.setattr(render, "render_html", counting_html)
    monkeypatch.setattr(render, "_layout_sheets", counting_layout)
    fit = fit_pdf(mid_sized(24)[0], settings, INFO)
    # The minimum first, then downward from the base to the chosen size.
    tried = (
        larger if fit.font_pt == minimum else larger[: larger.index(fit.font_pt) + 1]
    )
    assert probed == rendered == [minimum, *tried]
    assert len(documents) == len(probed)
