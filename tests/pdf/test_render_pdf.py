"""Rendering tests: matchup sheets to real PDFs, read back with pdfplumber.

They need Pango (``scripts/setup_pango.py`` on Windows) and fail without it.
"""

import io
from dataclasses import replace

import pdfplumber
import pytest

from fab_sideboard_companion.domain.enums import DOT_COLORS, Pitch, PitchDisplay
from fab_sideboard_companion.pdf.render import (
    long_matchups,
    render_html,
    render_pdf,
    render_sheets,
)
from fab_sideboard_companion.pdf.settings import PageSize, PdfSettings, PdfVersion
from fab_sideboard_companion.pdf.sheet import MatchupSheet, SheetLine
from tests.pdf.pdf_checks import (
    TOLERANCE,
    assert_words_inside,
    content_bottom,
    is_footer,
    position,
    read_pages,
    split_matchups,
)
from tests.pdf.sheets import (
    BLANK,
    BLUE,
    DAGGER,
    INFO,
    PURPLE,
    RED,
    ROBE,
    STAFF,
    TUNIC,
    YELLOW,
)

pytestmark = pytest.mark.slow

FULL = PdfSettings.defaults(PdfVersion.FULL)
KEEP_TOGETHER = "break-inside: avoid;"


def _render(sheets: list[MatchupSheet], settings: PdfSettings = FULL) -> bytes:
    return render_pdf(render_html(sheets, settings, INFO))[0]


def _mid_sized(count: int) -> tuple[list[MatchupSheet], list[tuple[str, str]]]:
    """Return ``count`` matchups of varied lengths and their end words."""
    sheets: list[MatchupSheet] = []
    ends: list[tuple[str, str]] = []
    for number in range(count):
        heading, last = f"Hero{number:02d}", f"end{number:02d}"
        words = 20 + number * 37 % 90
        sheets.append(
            replace(
                BLANK,
                hero=heading,
                cards_in=(SheetLine(2, BLUE, ""),),
                cards_out=(SheetLine(2, RED, ""),),
                full_note=" ".join(["pressure"] * words + [last]),
            )
        )
        ends.append((heading, last))
    return sheets, ends


def test_render_page_count() -> None:
    counts: list[int] = []
    for size in (1, 8, 24):
        data, pages = render_pdf(render_html(_mid_sized(size)[0], FULL, INFO))
        assert data.startswith(b"%PDF")
        assert pages == len(read_pages(data))
        counts.append(pages)
    assert counts == sorted(counts)
    assert counts[0] == 1
    assert counts[-1] > 1


@pytest.mark.parametrize(
    ("page_size", "width", "height"),
    [(PageSize.LETTER, 612, 792), (PageSize.A4, 595, 842)],
)
def test_page_sizes(page_size: PageSize, width: int, height: int) -> None:
    settings = FULL.model_copy(update={"page_size": page_size})
    pages = read_pages(_render([replace(BLANK, hero="Kano")], settings))
    assert pages[0].width == pytest.approx(width, abs=1)
    assert pages[0].height == pytest.approx(height, abs=1)


def test_matchups_kept_together() -> None:
    for count in range(6, 21):
        sheets, ends = _mid_sized(count)
        assert long_matchups(sheets, FULL, INFO) == frozenset(), count
        data = render_sheets(sheets, FULL, INFO)[0]
        assert split_matchups(data, FULL, ends) == [], count
        assert_words_inside(data, FULL)


def test_without_break_rule_a_matchup_splits() -> None:
    # The control of the test above: it proves that check can fail.
    sheets, ends = _mid_sized(20)
    html = render_html(sheets, FULL, INFO)
    assert KEEP_TOGETHER in html
    data = render_pdf(html.replace(KEEP_TOGETHER, ""))[0]
    assert_words_inside(data, FULL)
    assert split_matchups(data, FULL, ends)


def _tall(hero: str, prefix: str, count: int) -> tuple[MatchupSheet, list[str]]:
    """Return a matchup with a note of ``count`` one-word lines, and the words.

    One word per line: its height does not depend on the font's text widths.
    """
    words = [f"{prefix}{number:03d}" for number in range(count)]
    return replace(BLANK, hero=hero, full_note="\n".join(words)), words


def _printed(data: bytes, settings: PdfSettings, words: list[str]) -> list[str]:
    """Return ``words`` sorted, one entry per time they are printed."""
    wanted = set(words)
    return sorted(
        word.text
        for page in read_pages(data)
        for word in page.words
        if word.text in wanted and not is_footer(word, page, settings)
    )


def _place(data: bytes, settings: PdfSettings, text: str) -> tuple[int, int]:
    """Return the page and column of the one word ``text``."""
    return position(data, settings, text)[:2]


@pytest.mark.parametrize("page_size", list(PageSize))
@pytest.mark.parametrize("columns", [1, 2, 3])
def test_long_matchups_found(columns: int, page_size: PageSize) -> None:
    settings = FULL.model_copy(update={"columns": columns, "page_size": page_size})
    # About 56 lines of 10 pt text fill a column.
    sheets = [
        _tall("Short", "a", 2)[0],
        _tall("Half", "b", 30)[0],
        _tall("Long", "c", 90)[0],
        _tall("Last", "d", 2)[0],
    ]
    assert long_matchups(sheets, settings, INFO, font_pt=10) == {2}
    assert long_matchups(sheets, settings, INFO, font_pt=22) == {1, 2}
    # The last matchup is found too.
    assert long_matchups(sheets[:3], settings, INFO, font_pt=10) == {2}


def test_long_matchups_of_nothing() -> None:
    assert long_matchups([], FULL, INFO) == frozenset()


@pytest.mark.parametrize("page_size", list(PageSize))
@pytest.mark.parametrize("footer", [True, False])
def test_long_matchups_column_boundary(page_size: PageSize, *, footer: bool) -> None:
    settings = FULL.model_copy(update={"footer": footer, "page_size": page_size})
    count = next(
        count
        for count in range(40, 80)
        if long_matchups([_tall("Edge", "e", count)[0]], settings, INFO)
    )
    assert count > 40
    shorter, words = _tall("Edge", "e", count - 1)
    data = _render([shorter], settings)
    assert _place(data, settings, "Edge") == (0, 0)
    assert _place(data, settings, words[-1]) == (0, 0)
    longer, words = _tall("Edge", "e", count)
    data = _render([longer], settings)
    places = {_place(data, settings, word) for word in ("Edge", words[-1])}
    assert places != {(0, 0)}


def test_long_matchup_splits_without_loss() -> None:
    long, words = _tall("Longhero", "w", 80)
    sheets = [
        replace(BLANK, hero="Shorthero", full_note="brief endshort"),
        long,
        replace(BLANK, hero="Afterhero", full_note="brief endafter"),
    ]
    ends = [
        ("Shorthero", "endshort"),
        ("Longhero", words[-1]),
        ("Afterhero", "endafter"),
    ]
    assert long_matchups(sheets, FULL, INFO) == {1}
    data = render_sheets(sheets, FULL, INFO)[0]
    assert_words_inside(data, FULL)
    assert _printed(data, FULL, words) == words
    assert split_matchups(data, FULL, ends, skip={1}) == []
    # It starts right below the short matchup (mockups board 4)...
    above_end = position(data, FULL, "endshort")[2]
    page, column, heading = position(data, FULL, "Longhero")
    assert _place(data, FULL, "endshort") == (page, column) == (0, 0)
    assert 0 < heading.top - above_end.bottom < 30
    # ... fills that column and goes on at the top of the next.
    assert _place(data, FULL, words[0]) == (0, 0)
    assert _place(data, FULL, words[-1]) == (0, 1)
    tops = [
        position(data, FULL, word)[2].top
        for word in words
        if _place(data, FULL, word) == (0, 1)
    ]
    assert min(tops) < above_end.bottom
    # The control: without ``long`` it moves to the next column first.
    assert _place(_render(sheets), FULL, "Longhero") == (0, 1)


def test_long_heading_not_stranded() -> None:
    long, words = _tall("Longhero", "w", 80)
    long = replace(long, cards_in=(SheetLine(1, RED, ""),))
    columns: set[int] = set()
    for count in range(38, 54):
        filler, filler_words = _tall("Filler", "f", count)
        sheets = [filler, long]
        assert long_matchups(sheets, FULL, INFO) == {1}, count
        data = render_sheets(sheets, FULL, INFO)[0]
        assert_words_inside(data, FULL)
        assert _printed(data, FULL, words) == words, count
        assert _printed(data, FULL, filler_words) == filler_words, count
        ends = [("Filler", filler_words[-1])]
        assert split_matchups(data, FULL, ends) == [], count
        # "Below" (Sink Below) is on the change line, the first after the meta.
        page, column = _place(data, FULL, "Longhero")
        assert _place(data, FULL, "Below") == (page, column), count
        columns.add(column)
        if column == 1:
            # Moved on only because too little room was left for the heading,
            # meta, change line and two note lines (about 90 pt with spacing).
            filler_end = position(data, FULL, filler_words[-1])[2]
            bottom = content_bottom(read_pages(data)[0], FULL)
            assert bottom - filler_end.bottom < 100, count
    assert columns == {0, 1}


def test_long_matchups_at_column_and_page_breaks() -> None:
    first, first_words = _tall("Fillerone", "f", 40)
    one, one_words = _tall("Longone", "a", 80)
    two, two_words = _tall("Longtwo", "b", 80)
    tail, tail_words = _tall("Tailhero", "t", 3)
    starts: set[tuple[int, int]] = set()
    for count in range(38, 54):
        second, second_words = _tall("Fillertwo", "g", count)
        sheets = [first, second, one, two, tail]
        assert long_matchups(sheets, FULL, INFO) == {2, 3}, count
        data = render_sheets(sheets, FULL, INFO)[0]
        assert_words_inside(data, FULL)
        every = first_words + second_words + one_words + two_words + tail_words
        assert _printed(data, FULL, every) == sorted(every), count
        ends = [
            ("Fillerone", first_words[-1]),
            ("Fillertwo", second_words[-1]),
            ("Longone", one_words[-1]),
            ("Longtwo", two_words[-1]),
            ("Tailhero", tail_words[-1]),
        ]
        assert split_matchups(data, FULL, ends, skip={2, 3}) == [], count
        # The second filler is in the last column of the first page.
        assert _place(data, FULL, "Fillertwo") == (0, 1), count
        # The first long one starts below it, or on the next page.
        start = _place(data, FULL, "Longone")
        assert start in {(0, 1), (1, 0)}, count
        # Its note may start there or, below "No changes", in the next column.
        assert _place(data, FULL, one_words[0]) >= start, count
        starts.add(start)
        # Each continues in a later column or page.
        for heading, words in (("Longone", one_words), ("Longtwo", two_words)):
            assert _place(data, FULL, words[-1]) > _place(data, FULL, heading)
    assert starts == {(0, 1), (1, 0)}


def test_long_unbroken_word_wraps() -> None:
    settings = PdfSettings.defaults(PdfVersion.COMPACT)
    note = "https://example.invalid/" + "x" * 176
    assert len(note) == 200
    data = _render([replace(BLANK, hero=note[:60], short_note=note)], settings)
    assert_words_inside(data, settings)
    text = "".join(word.text for word in read_pages(data)[0].words)
    assert text.count("x") >= 176


def _page_texts(data: bytes) -> list[str]:
    with pdfplumber.open(io.BytesIO(data)) as document:
        return [page.extract_text() for page in document.pages]


def test_footer_on_every_page() -> None:
    sheets, _ends = _mid_sized(24)
    texts = _page_texts(_render(sheets))
    assert len(texts) > 1
    for number, text in enumerate(texts, start=1):
        assert "Test Deck · Test Hero" in text
        assert f"Printed 2026-11-25 · Page {number} of {len(texts)}" in text
    off = FULL.model_copy(update={"footer": False})
    for text in _page_texts(_render(sheets, off)):
        assert "Test Deck" not in text
        assert "Printed" not in text


@pytest.mark.parametrize("page_size", list(PageSize))
def test_footer_fits(page_size: PageSize) -> None:
    settings = FULL.model_copy(update={"margin_mm": 0, "page_size": page_size})
    info = replace(INFO, deck_name=("Very Long Deck Name " * 8)[:150])
    data = render_pdf(render_html(_mid_sized(12)[0], settings, info))[0]
    assert_words_inside(data, settings)
    for page in read_pages(data):
        footer = [word for word in page.words if abs(word.size - 7) < 0.1]
        printed = next(word for word in footer if word.text == "Printed")
        left = [word for word in footer if word.x0 < printed.x0]
        assert left
        assert left[0].text == "Very"
        assert max(word.x1 for word in left) <= printed.x0
        # One line, inside the page.
        assert max(w.top for w in footer) - min(w.top for w in footer) < 1
        assert all(w.bottom <= page.height + TOLERANCE for w in footer)
        assert all(w.x1 <= page.width + TOLERANCE for w in footer)


def _fills(data: bytes) -> list[tuple[tuple[float, ...], float, float]]:
    """Return color, top and bottom of every filled shape on the first page."""
    with pdfplumber.open(io.BytesIO(data)) as document:
        page = document.pages[0]
        # A round dot's background is a rectangle clipped to the circle.
        return [
            (tuple(shape["non_stroking_color"]), shape["top"], shape["bottom"])
            for shape in [*page.curves, *page.rects]
            if shape["fill"]
        ]


def _rgb(color: str) -> tuple[float, ...]:
    return tuple(int(color[i : i + 2], 16) / 255 for i in (1, 3, 5))


def test_dots_render() -> None:
    keys = (RED, YELLOW, BLUE, PURPLE)
    settings = FULL.model_copy(update={"pitch_display": PitchDisplay.DOTS})
    data = _render(
        [replace(BLANK, cards_in=tuple(SheetLine(1, k, "") for k in keys))], settings
    )
    text = _page_texts(data)[0]
    for pitch in Pitch:
        assert f"({pitch.name.lower()})" not in text
    fills = _fills(data)
    words = read_pages(data)[0].words
    for key in keys:
        expected = _rgb(DOT_COLORS[key.pitch])
        dots = [
            (top, bottom)
            for color, top, bottom in fills
            if color == pytest.approx(expected, abs=0.01)
        ]
        assert len(dots) == key.pitch.value, key
        # The count is joined to the first word of the name: "+1Sink Below".
        name = next(w for w in words if w.text.endswith(key.name.split()[-1]))
        for top, bottom in dots:
            assert name.top < (top + bottom) / 2 < name.bottom, key


def test_icons_render() -> None:
    with_icons = replace(
        BLANK,
        equipment_in=(SheetLine(1, ROBE, "chest"), SheetLine(2, DAGGER, "dagger")),
        equipment_out=(SheetLine(1, TUNIC, "chest"), SheetLine(1, STAFF, "staff")),
    )
    without = replace(
        with_icons,
        equipment_in=tuple(replace(x, icon="") for x in with_icons.equipment_in),
        equipment_out=tuple(replace(x, icon="") for x in with_icons.equipment_out),
    )
    shapes: list[int] = []
    for one in (with_icons, without):
        data = _render([one])
        with pdfplumber.open(io.BytesIO(data)) as document:
            page = document.pages[0]
            shapes.append(len(page.curves) + len(page.lines))
            text = page.extract_text()
        for key in (ROBE, DAGGER, TUNIC, STAFF):
            assert key.name in text
    assert shapes[0] - shapes[1] >= 4


def test_card_count_clear_of_the_name() -> None:
    # The sign column leaves a visible gap in wide fonts too (Verdana on Windows).
    sheet = replace(
        BLANK,
        cards_in=(SheetLine(3, BLUE, ""),),
        cards_out=(SheetLine(2, RED, ""),),
    )
    words = read_pages(_render([sheet]))[0].words
    for count, first in (("+3", "Remembrance"), ("\N{MINUS SIGN}2", "Sink")):
        sign = next(word for word in words if word.text == count)
        name = next(word for word in words if word.text == first)
        assert name.x0 - sign.x1 >= 0.25 * sign.size, count
