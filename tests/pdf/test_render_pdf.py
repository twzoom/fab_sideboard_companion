"""Rendering tests: matchup sheets to real PDFs, read back with pdfplumber.

They need Pango (``scripts/setup_pango.py`` on Windows) and fail without it.
"""

import io
from dataclasses import replace

import pdfplumber
import pytest

from fab_sideboard_companion.domain.enums import DOT_COLORS, Pitch
from fab_sideboard_companion.pdf.render import (
    long_matchups,
    render_html,
)
from fab_sideboard_companion.pdf.settings import PageSize, PdfPitch, PdfSettings
from fab_sideboard_companion.pdf.sheet import MatchupSheet, SheetLine, TagStat
from tests.pdf.pdf_checks import (
    TOLERANCE,
    assert_words_inside,
    column_ranges,
    content_bottom,
    position,
    printed_words,
    read_pages,
    render_pdf,
    render_sheets,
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
    mid_sized,
    tall,
)

pytestmark = pytest.mark.slow

PINNED = PdfSettings.defaults().model_copy(update={"font_pt": 10, "columns": 2})
"""The geometry these tests are tuned to, whatever the defaults are."""
KEEP_TOGETHER = "break-inside: avoid;"


def _render(sheets: list[MatchupSheet], settings: PdfSettings = PINNED) -> bytes:
    return render_pdf(render_html(sheets, settings, INFO))[0]


def test_render_page_count() -> None:
    counts: list[int] = []
    for size in (1, 8, 24):
        data, pages = render_pdf(render_html(mid_sized(size)[0], PINNED, INFO))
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
    settings = PINNED.model_copy(update={"page_size": page_size})
    pages = read_pages(_render([replace(BLANK, hero="Kano")], settings))
    assert pages[0].width == pytest.approx(width, abs=1)
    assert pages[0].height == pytest.approx(height, abs=1)


def test_matchups_kept_together() -> None:
    for count in range(8, 21, 3):
        sheets, ends = mid_sized(count)
        assert long_matchups(sheets, PINNED, INFO) == frozenset(), count
        data = render_sheets(sheets, PINNED, INFO)[0]
        assert split_matchups(data, PINNED, ends) == [], count
        assert_words_inside(data, PINNED)


def test_without_break_rule_a_matchup_splits() -> None:
    # The control of the test above: it proves that check can fail.
    sheets, ends = mid_sized(20)
    html = render_html(sheets, PINNED, INFO)
    assert KEEP_TOGETHER in html
    data = render_pdf(html.replace(KEEP_TOGETHER, ""))[0]
    assert_words_inside(data, PINNED)
    assert split_matchups(data, PINNED, ends)


def _place(data: bytes, settings: PdfSettings, text: str) -> tuple[int, int]:
    """Return the page and column of the one word ``text``."""
    return position(data, settings, text)[:2]


@pytest.mark.parametrize("page_size", list(PageSize))
@pytest.mark.parametrize("columns", [1, 2, 3])
def test_long_matchups_found(columns: int, page_size: PageSize) -> None:
    settings = PINNED.model_copy(update={"columns": columns, "page_size": page_size})
    # About 56 lines of 10 pt text fill a column.
    sheets = [
        tall("Short", "a", 2)[0],
        tall("Half", "b", 30)[0],
        tall("Long", "c", 90)[0],
        tall("Last", "d", 2)[0],
    ]
    larger = settings.model_copy(update={"font_pt": 22})
    assert long_matchups(sheets, settings, INFO) == {2}
    assert long_matchups(sheets, larger, INFO) == {1, 2}
    # The last matchup is found too.
    assert long_matchups(sheets[:3], settings, INFO) == {2}


def test_long_matchups_of_nothing() -> None:
    assert long_matchups([], PINNED, INFO) == frozenset()


@pytest.mark.parametrize("page_size", list(PageSize))
@pytest.mark.parametrize("footer", [True, False])
def test_long_matchups_column_boundary(page_size: PageSize, *, footer: bool) -> None:
    settings = PINNED.model_copy(update={"footer": footer, "page_size": page_size})
    count = next(
        count
        for count in range(40, 80)
        if long_matchups([tall("Edge", "e", count)[0]], settings, INFO)
    )
    assert count > 40
    shorter, words = tall("Edge", "e", count - 1)
    data = _render([shorter], settings)
    assert _place(data, settings, "Edge") == (0, 0)
    assert _place(data, settings, words[-1]) == (0, 0)
    longer, words = tall("Edge", "e", count)
    data = _render([longer], settings)
    places = {_place(data, settings, word) for word in ("Edge", words[-1])}
    assert places != {(0, 0)}


def test_long_matchup_splits_without_loss() -> None:
    long, words = tall("Longhero", "w", 80)
    sheets = [
        replace(BLANK, hero="Shorthero", note="brief endshort"),
        long,
        replace(BLANK, hero="Afterhero", note="brief endafter"),
    ]
    ends = [
        ("Shorthero", "endshort"),
        ("Longhero", words[-1]),
        ("Afterhero", "endafter"),
    ]
    assert long_matchups(sheets, PINNED, INFO) == {1}
    data = render_sheets(sheets, PINNED, INFO)[0]
    assert_words_inside(data, PINNED)
    assert printed_words(data, PINNED, words) == words
    assert split_matchups(data, PINNED, ends, skip={1}) == []
    # It starts right below the short matchup...
    above_end = position(data, PINNED, "endshort")[2]
    page, column, heading = position(data, PINNED, "Longhero")
    assert _place(data, PINNED, "endshort") == (page, column) == (0, 0)
    assert 0 < heading.top - above_end.bottom < 30
    # ... fills that column and goes on at the top of the next.
    assert _place(data, PINNED, words[0]) == (0, 0)
    assert _place(data, PINNED, words[-1]) == (0, 1)
    tops = [
        position(data, PINNED, word)[2].top
        for word in words
        if _place(data, PINNED, word) == (0, 1)
    ]
    assert min(tops) < above_end.bottom
    # The control: without ``long`` it moves to the next column first.
    assert _place(_render(sheets), PINNED, "Longhero") == (0, 1)


def test_long_heading_not_stranded() -> None:
    long, words = tall("Longhero", "w", 80)
    long = replace(long, cards_in=(SheetLine(1, RED, ""),))
    columns: set[int] = set()
    for count in range(38, 54, 2):
        filler, filler_words = tall("Filler", "f", count)
        sheets = [filler, long]
        assert long_matchups(sheets, PINNED, INFO) == {1}, count
        data = render_sheets(sheets, PINNED, INFO)[0]
        assert_words_inside(data, PINNED)
        assert printed_words(data, PINNED, words) == words, count
        assert printed_words(data, PINNED, filler_words) == filler_words, count
        ends = [("Filler", filler_words[-1])]
        assert split_matchups(data, PINNED, ends) == [], count
        # "Below" (Sink Below) is on the change line, the first after the meta.
        page, column = _place(data, PINNED, "Longhero")
        assert _place(data, PINNED, "Below") == (page, column), count
        columns.add(column)
        if column == 1:
            # Moved on only because too little room was left for the heading,
            # meta, change line and two note lines (about 90 pt with spacing).
            filler_end = position(data, PINNED, filler_words[-1])[2]
            bottom = content_bottom(read_pages(data)[0], PINNED)
            assert bottom - filler_end.bottom < 100, count
    assert columns == {0, 1}


STATS = (TagStat("finisher", 18, 30),)


def test_short_matchup_with_stats_moves_whole() -> None:
    short = replace(BLANK, hero="Shorthero", stats=STATS, note="brief endshort")
    columns: set[int] = set()
    for count in range(40, 56, 2):
        filler = tall("Filler", "f", count)[0]
        data = render_sheets([filler, short], PINNED, INFO)[0]
        assert_words_inside(data, PINNED)
        place = _place(data, PINNED, "Shorthero")
        assert _place(data, PINNED, "finisher:") == place, count
        assert _place(data, PINNED, "endshort") == place, count
        columns.add(place[1])
    assert columns == {0, 1}


def test_long_matchup_keeps_stats_with_first_line() -> None:
    long = replace(
        tall("Longhero", "w", 80)[0], stats=STATS, cards_in=(SheetLine(1, BLUE, ""),)
    )
    columns: set[int] = set()
    for count in range(38, 54, 2):
        sheets = [tall("Filler", "f", count)[0], long]
        assert long_matchups(sheets, PINNED, INFO) == {1}, count
        data = render_sheets(sheets, PINNED, INFO)[0]
        assert_words_inside(data, PINNED)
        place = _place(data, PINNED, "Longhero")
        assert _place(data, PINNED, "finisher:") == place, count
        assert _place(data, PINNED, "Remembrance") == place, count
        columns.add(place[1])
    assert columns == {0, 1}


def test_long_matchups_at_column_and_page_breaks() -> None:
    first, first_words = tall("Fillerone", "f", 40)
    one, one_words = tall("Longone", "a", 80)
    two, two_words = tall("Longtwo", "b", 80)
    tail, tail_words = tall("Tailhero", "t", 3)
    starts: set[tuple[int, int]] = set()
    for count in range(38, 54, 2):
        second, second_words = tall("Fillertwo", "g", count)
        sheets = [first, second, one, two, tail]
        assert long_matchups(sheets, PINNED, INFO) == {2, 3}, count
        data = render_sheets(sheets, PINNED, INFO)[0]
        assert_words_inside(data, PINNED)
        every = first_words + second_words + one_words + two_words + tail_words
        assert printed_words(data, PINNED, every) == sorted(every), count
        ends = [
            ("Fillerone", first_words[-1]),
            ("Fillertwo", second_words[-1]),
            ("Longone", one_words[-1]),
            ("Longtwo", two_words[-1]),
            ("Tailhero", tail_words[-1]),
        ]
        assert split_matchups(data, PINNED, ends, skip={2, 3}) == [], count
        # The second filler is in the last column of the first page.
        assert _place(data, PINNED, "Fillertwo") == (0, 1), count
        # The first long one starts below it, or on the next page.
        start = _place(data, PINNED, "Longone")
        assert start in {(0, 1), (1, 0)}, count
        # Its note may start there or, below "No changes", in the next column.
        assert _place(data, PINNED, one_words[0]) >= start, count
        starts.add(start)
        # Each continues in a later column or page.
        for heading, words in (("Longone", one_words), ("Longtwo", two_words)):
            assert _place(data, PINNED, words[-1]) > _place(data, PINNED, heading)
    assert starts == {(0, 1), (1, 0)}


def test_long_unbroken_word_wraps() -> None:
    settings = PdfSettings.defaults()
    note = "https://example.invalid/" + "x" * 176
    assert len(note) == 200
    data = _render([replace(BLANK, hero=note[:60], note=note)], settings)
    assert_words_inside(data, settings)
    text = "".join(word.text for word in read_pages(data)[0].words)
    assert text.count("x") >= 176


def _page_texts(data: bytes) -> list[str]:
    with pdfplumber.open(io.BytesIO(data)) as document:
        return [page.extract_text() for page in document.pages]


def test_footer_on_every_page() -> None:
    sheets, _ends = mid_sized(24)
    texts = _page_texts(_render(sheets))
    assert len(texts) > 1
    for number, text in enumerate(texts, start=1):
        assert "Test Deck · Test Hero" in text
        assert f"Printed 2026-11-25 · Page {number} of {len(texts)}" in text
    off = PINNED.model_copy(update={"footer": False})
    for text in _page_texts(_render(sheets, off)):
        assert "Test Deck" not in text
        assert "Printed" not in text


@pytest.mark.parametrize("page_size", list(PageSize))
def test_footer_fits(page_size: PageSize) -> None:
    settings = PINNED.model_copy(update={"margin_mm": 0, "page_size": page_size})
    info = replace(INFO, deck_name=("Very Long Deck Name " * 8)[:150])
    data = render_pdf(render_html(mid_sized(12)[0], settings, info))[0]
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
    settings = PINNED.model_copy(update={"pitch": PdfPitch.DOTS})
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


def test_pitch_styles() -> None:
    """The number style is one dot per card with its pitch number in it."""
    keys = (RED, YELLOW, BLUE, PURPLE)
    settings = PINNED.model_copy(update={"pitch": PdfPitch.NUMBER})
    data = _render(
        [replace(BLANK, cards_in=tuple(SheetLine(1, k, "") for k in keys))], settings
    )
    text = _page_texts(data)[0]
    for pitch in Pitch:
        assert f"({pitch.name.lower()})" not in text
    fills = _fills(data)
    for key in keys:
        expected = _rgb(DOT_COLORS[key.pitch])
        dots = [c for c, _, _ in fills if c == pytest.approx(expected, abs=0.01)]
        assert len(dots) == 1, key
    # Each number is printed in its dot (a "1" is also in the lines' counts).
    numbers = [w.text for w in read_pages(data)[0].words if w.text.isdigit()]
    assert [numbers.count(n) for n in ("2", "3", "4")] == [1, 1, 1]
    assert "1" in numbers
    # Each digit sits inside its own dot (a text indent once pushed it out), in white or
    # black, so it reads on the dot's grey.
    with pdfplumber.open(io.BytesIO(data)) as document:
        page = document.pages[0]
        for key in keys:
            color = _rgb(DOT_COLORS[key.pitch])
            dot = next(
                shape
                for shape in [*page.curves, *page.rects]
                if shape["fill"]
                and tuple(shape["non_stroking_color"]) == pytest.approx(color, abs=0.01)
            )
            inside = [
                c
                for c in page.chars
                if c["text"] == str(key.pitch.value)
                and dot["x0"] <= c["x0"]
                and c["x1"] <= dot["x1"]
                and dot["top"] <= c["top"]
                and c["bottom"] <= dot["bottom"]
            ]
            assert len(inside) == 1, key


@pytest.mark.parametrize("style", [PdfPitch.DOTS, PdfPitch.NUMBER])
def test_pitchless_card_prints_no_dot(style: PdfPitch) -> None:
    settings = PINNED.model_copy(update={"pitch": style})
    data = _render(
        [replace(BLANK, cards_in=(SheetLine(1, replace(RED, pitch=Pitch.WHITE), ""),))],
        settings,
    )
    dot_colors = [_rgb(color) for color in DOT_COLORS.values()]
    assert not [
        c
        for c, _, _ in _fills(data)
        if any(c == pytest.approx(d, abs=0.01) for d in dot_colors)
    ]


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


def test_equipment_and_card_names_align() -> None:
    sheet = replace(
        BLANK,
        equipment_in=(SheetLine(1, ROBE, "chest"),),
        cards_in=(SheetLine(3, BLUE, ""),),
    )
    words = read_pages(_render([sheet]))[0].words
    equipment = next(word for word in words if word.text == "Nullrune")
    card = next(word for word in words if word.text == "Remembrance")
    assert equipment.x0 == pytest.approx(card.x0, abs=TOLERANCE)


_ICON_INK = "#00ff00"


def _painted(html: str) -> bytes:
    """Render ``html`` with its icon filled in ``_ICON_INK``, to find it again."""
    painted = html.replace('fill="currentColor"', f'fill="{_ICON_INK}"')
    assert painted != html
    return render_pdf(painted)[0]


def _icon_is_beside_its_tail(data: bytes, display: PdfPitch) -> bool:
    """Whether the one icon on the page shares a line with the label's end."""
    with pdfplumber.open(io.BytesIO(data)) as document:
        page = document.pages[0]
        # ``_painted`` gave the icon a color of its own.
        ink = pytest.approx(_rgb(_ICON_INK), abs=0.01)
        icon = [
            c
            for c in page.curves
            if c["fill"] and tuple(c["non_stroking_color"]) == ink
        ]
        assert icon
        middle = (min(c["top"] for c in icon) + max(c["bottom"] for c in icon)) / 2
        if display is not PdfPitch.TEXT:
            color = _rgb(DOT_COLORS[Pitch.RED])
            tail = next(
                (shape["top"], shape["bottom"])
                for shape in [*page.curves, *page.rects]
                if shape["fill"]
                and tuple(shape["non_stroking_color"]) == pytest.approx(color, abs=0.01)
            )
        else:
            word = next(w for w in page.extract_words() if w["text"] == "(red)")
            tail = (word["top"], word["bottom"])
    # The icon sits on the baseline: allow it to reach past the dot.
    reach = 4
    return tail[0] - reach < middle < tail[1] + reach


@pytest.mark.parametrize("display", list(PdfPitch))
def test_icon_never_wraps_alone(display: PdfPitch) -> None:
    settings = PINNED.model_copy(update={"pitch": display})
    unguarded = 0
    # Narrow letters move the end of the line past the edge in small steps.
    for extra in range(1, 60, 2):
        key = replace(RED, name=f"{'pressure ' * 4}{'i' * extra} end")
        sheet = replace(BLANK, cards_in=(SheetLine(1, key, "chest"),))
        html = render_html([sheet], settings, INFO)
        assert _icon_is_beside_its_tail(_painted(html), display), extra
        loose = html.replace(".tail { display: inline-block; text-indent: 0; }", "")
        assert loose != html
        unguarded += not _icon_is_beside_its_tail(_painted(loose), display)
    # The control: without the rule the sweep does catch a lone icon.
    assert unguarded


def test_separator_spans_three_quarters_of_the_column() -> None:
    sheet = replace(
        BLANK, cards_in=(SheetLine(1, BLUE, ""),), cards_out=(SheetLine(1, RED, ""),)
    )
    data = _render([sheet])
    left, right = column_ranges(read_pages(data)[0], PINNED)[0]
    with pdfplumber.open(io.BytesIO(data)) as document:
        page = document.pages[0]
        widths = [
            shape["width"]
            for shape in [*page.lines, *page.rects, *page.curves]
            if shape["x0"] == pytest.approx(left, abs=TOLERANCE)
        ]
    assert any(
        width == pytest.approx(0.75 * (right - left), abs=TOLERANCE) for width in widths
    ), widths


@pytest.mark.parametrize("size", [14, 18, 24])
def test_wide_icon_label_stays_in_its_column(size: int) -> None:
    settings = PINNED.model_copy(update={"columns": 4, "font_pt": size})
    key = replace(ROBE, name="Robe of Resourcefulness")
    sheet = replace(BLANK, equipment_in=(SheetLine(1, key, "chest"),))
    assert_words_inside(_render([sheet], settings), settings)


def test_note_breaks_add_lines() -> None:
    """Breaks, blank lines and indentation print; a long line still wraps."""
    flat = _render([replace(BLANK, note="alpha beta gamma")])
    broken = _render([replace(BLANK, note="alpha\n\nbeta\n    gamma")])
    _, _, alpha = position(broken, PINNED, "alpha")
    _, _, beta = position(broken, PINNED, "beta")
    _, _, gamma = position(broken, PINNED, "gamma")
    # A blank line between alpha and beta: two line heights down.
    assert beta.top - alpha.top > 1.8 * (gamma.top - beta.top)
    assert gamma.x0 > beta.x0 + TOLERANCE
    assert gamma.top > position(flat, PINNED, "gamma")[2].top
    words = [f"w{number:03d}" for number in range(120)]
    long = _render([replace(BLANK, note=" ".join(words))])
    assert_words_inside(long, PINNED)
    assert printed_words(long, PINNED, words) == words
    tops = {position(long, PINNED, word)[2].top for word in words}
    assert len(tops) > 5
