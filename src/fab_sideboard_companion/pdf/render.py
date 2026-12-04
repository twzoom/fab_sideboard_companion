"""Matchup sheets to HTML and PDF (``fit_pdf``, ``render_sheets``).

``templates/sheet.html.j2`` holds the layout and its CSS: the matchup blocks
flow through the page's columns and each is kept together unless it is longer
than a whole column. Such a long matchup fills the rest of its column and goes
on in the next (owner's mockup). WeasyPrint's ``break-inside: avoid`` would
move it to the next column first, so a first layout (``long_matchups``) finds
the long ones and only they are rendered without that rule. Only the body text
has a size in points; everything else but the footer is relative to it, so it
shrinks with the font. ``fit_pdf`` uses that to print on the fewest pages the
minimum font size reaches, at the largest size that reaches it. WeasyPrint is
imported only when something is laid out: importing this module does not load
Pango.
"""

import importlib
import io
import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

from jinja2 import Environment, PackageLoader, StrictUndefined
from markupsafe import Markup

from fab_sideboard_companion.domain.enums import DOT_COLORS, PitchDisplay, TurnOrder
from fab_sideboard_companion.domain.icons import ICONS, UNKNOWN, VIEW_BOX
from fab_sideboard_companion.domain.loadout_totals import Amount
from fab_sideboard_companion.pdf.native import configure_weasyprint
from fab_sideboard_companion.pdf.settings import PageSize, SheetField

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Collection, Iterable, Sequence

    from weasyprint.document import Document

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.pdf.settings import PdfSettings
    from fab_sideboard_companion.pdf.sheet import MatchupSheet, SheetLine, TagStat

FOOTER_MARGIN_MM = 8
"""The smallest bottom page margin that holds the footer."""
COLUMN_GAP_PX = 14
"""The space between two columns, in CSS pixels."""
ICON_MIN_PT = 11
"""Icons are as large as the body text, but never smaller than this."""
_MM_PER_PX = 25.4 / 96
_FIT_STEP_PT = 0.25
"""The grid of the font sizes ``fit_pdf`` tries between base and minimum."""
_PAGE_SIZES_MM = {PageSize.LETTER: (215.9, 279.4), PageSize.A4: (210, 297)}
_TEMPLATE = "sheet.html.j2"
_MINUS = "\N{MINUS SIGN}"
_TURN_ORDERS = {
    TurnOrder.FIRST: "Go First",
    TurnOrder.SECOND: "Go Second",
    TurnOrder.NO_PREFERENCE: "No Preference",
}
_ICON = Markup(
    '<svg class="icon" viewBox="{}" fill="currentColor"><path d="{}"/></svg>'
)
_DOT = Markup('<span class="dot pitch-{}"></span>')

_ENVIRONMENT = Environment(
    loader=PackageLoader("fab_sideboard_companion.pdf", "templates"),
    autoescape=True,
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)


@dataclass(frozen=True, slots=True)
class PrintInfo:
    """What the footer says about the printed deck."""

    deck_name: str
    hero: str
    printed: dt.date


@dataclass(frozen=True, slots=True)
class FittedPdf:
    """The PDF ``fit_pdf`` made: its bytes, page count and body font size."""

    pdf: bytes
    page_count: int
    font_pt: float


@dataclass(frozen=True, slots=True)
class _Line:
    """One change line: ``head`` and ``tail`` make up the card's label.

    With an icon, ``tail`` is the end of the label the icon never wraps away
    from; without one the whole label is in ``head``.
    """

    sign: str
    head: str
    tail: str
    icon: Markup | None


@dataclass(frozen=True, slots=True)
class _Block:
    hero: str
    attention: bool
    meta: str
    added: tuple[_Line, ...]
    removed: tuple[_Line, ...]
    unchanged: bool
    stats: str
    note: str
    marker: str = ""


def _label(key: CardKey, display: PitchDisplay) -> tuple[str, str]:
    """Return the card's name with its pitch as words or dots, in two parts.

    The second part is the dots (``Markup``), else the last word. Neither is
    escaped: the template does that.
    """
    # A white (pitchless) card has no pitch text and no dots.
    if display is PitchDisplay.TEXT or key.pitch not in DOT_COLORS:
        head, space, tail = str(key).rpartition(" ")
        return head + space, tail
    dots = Markup().join([_DOT.format(key.pitch.value)] * key.pitch.value)
    return f"{key.name} ", dots


def _line(sign: str, line: SheetLine, display: PitchDisplay) -> _Line:
    """Return the printed line of one change, signed and counted."""
    head, tail = _label(line.key, display)
    if not line.icon:
        # ``Markup`` dots stay unescaped; the name is escaped here.
        return _Line(f"{sign}{line.count}", Markup("{}{}").format(head, tail), "", None)
    icon = _ICON.format(VIEW_BOX, ICONS.get(line.icon, ICONS[UNKNOWN]))
    return _Line(f"{sign}{line.count}", head, tail, icon)


def _lines(
    sign: str,
    equipment: Iterable[SheetLine],
    cards: Iterable[SheetLine],
    settings: PdfSettings,
) -> tuple[_Line, ...]:
    """Return one side's printed lines, each with its count: equipment first."""
    shown: list[SheetLine] = []
    if SheetField.EQUIPMENT in settings.fields:
        shown += equipment
    if SheetField.CARDS in settings.fields:
        shown += cards
    return tuple(_line(sign, line, settings.pitch_display) for line in shown)


def _stats_text(stats: Iterable[TagStat]) -> str:
    """Return the statistics line; ``""`` without statistics."""
    return " \N{MIDDLE DOT} ".join(
        f"{stat.label}: {Amount(stat.count, stat.unresolved_x).text()}"
        if stat.percent is None
        else f"{stat.label}: {stat.count} ({stat.percent}%)"
        for stat in stats
    )


def _block(sheet: MatchupSheet, settings: PdfSettings) -> _Block:
    fields = settings.fields
    meta: list[str] = []
    if SheetField.TURN_ORDER in fields:
        order = _TURN_ORDERS[sheet.turn_order]
        meta.append(f"Prefer: {order}" if sheet.preference else order)
    if SheetField.DECK_SIZE in fields and sheet.deck_size is not None:
        meta.append(f"Deck {sheet.deck_size}")
    changes_shown = bool(fields & {SheetField.CARDS, SheetField.EQUIPMENT})
    note = sheet.note if SheetField.NOTE in fields and sheet.note.strip() else ""
    return _Block(
        hero=sheet.hero,
        marker=sheet.marker,
        attention=sheet.needs_attention and settings.needs_attention,
        meta=" \N{MIDDLE DOT} ".join(meta),
        added=_lines("+", sheet.equipment_in, sheet.cards_in, settings),
        removed=_lines(_MINUS, sheet.equipment_out, sheet.cards_out, settings),
        unchanged=changes_shown and not sheet.has_changes,
        stats=_stats_text(sheet.stats),
        note=note,
    )


def _bottom_margin_mm(settings: PdfSettings) -> float:
    """Return the bottom page margin: with the footer, large enough for it."""
    if settings.footer:
        return max(settings.margin_mm, FOOTER_MARGIN_MM)
    return settings.margin_mm


def _column_size_mm(settings: PdfSettings) -> tuple[float, float]:
    """Return the width and height of one column of the page, in millimeters."""
    width, height = _PAGE_SIZES_MM[settings.page_size]
    gaps = (settings.columns - 1) * COLUMN_GAP_PX * _MM_PER_PX
    return (
        (width - 2 * settings.margin_mm - gaps) / settings.columns,
        height - settings.margin_mm - _bottom_margin_mm(settings),
    )


def _context(
    sheets: Sequence[MatchupSheet],
    settings: PdfSettings,
    info: PrintInfo,
    font_pt: float | None,
) -> dict[str, object]:
    """Return what the template renders, for the real page and for the probe."""
    column_width, column_height = _column_size_mm(settings)
    body_pt = settings.base_font_pt if font_pt is None else font_pt
    return {
        "settings": settings,
        "info": info,
        "blocks": [_block(sheet, settings) for sheet in sheets],
        "font_pt": body_pt,
        "icon_pt": max(body_pt, ICON_MIN_PT),
        "bottom_margin_mm": _bottom_margin_mm(settings),
        "column_gap_px": COLUMN_GAP_PX,
        "column_width_mm": column_width,
        "column_height_mm": column_height,
        "dot_colors": DOT_COLORS,
    }


def render_html(
    sheets: Sequence[MatchupSheet],
    settings: PdfSettings,
    info: PrintInfo,
    *,
    font_pt: float | None = None,
    long: Collection[int] = frozenset(),
) -> str:
    """Return the HTML of ``sheets``, in their order, laid out by ``settings``.

    ``font_pt`` is the body text size in points (``None``:
    ``settings.base_font_pt``). ``long`` holds the indexes of the matchups
    longer than a column (``long_matchups``): only they may split in place. All
    names and notes are escaped.
    """
    return _ENVIRONMENT.get_template(_TEMPLATE).render(
        _context(sheets, settings, info, font_pt), probe=False, long=long
    )


def load_weasyprint() -> None:
    """Load WeasyPrint and the Pango libraries (see ``pdf/native.py``).

    Raises:
        OSError: the libraries can't be loaded.

    """
    configure_weasyprint()
    importlib.import_module("weasyprint")


def _layout(html: str) -> Document:
    """Lay ``html`` out with WeasyPrint (needs Pango, see ``pdf/native.py``)."""
    load_weasyprint()
    import weasyprint

    return weasyprint.HTML(string=html).render()


def long_matchups(
    sheets: Sequence[MatchupSheet],
    settings: PdfSettings,
    info: PrintInfo,
    *,
    font_pt: float | None = None,
) -> frozenset[int]:
    """Return the indexes of the matchups taller than one column at ``font_pt``.

    Lays out a probe whose pages are one column large, with every matchup
    starting a new page: a matchup that covers two or more pages is long.
    Needs the Pango libraries.
    """
    html = _ENVIRONMENT.get_template(_TEMPLATE).render(
        _context(sheets, settings, info, font_pt), probe=True, long=()
    )
    pages = _layout(html).pages
    starts: dict[str, int] = {}
    for number, page in enumerate(pages):
        # A split article's anchor is on every page it covers: keep the first.
        for anchor in page.anchors:
            starts.setdefault(anchor, number)
    firsts = [starts[f"m{index}"] for index in range(len(sheets))]
    ends = [*firsts[1:], len(pages)]
    return frozenset(
        index for index, first in enumerate(firsts) if ends[index] - first > 1
    )


def _write(document: Document) -> bytes:
    """Return the PDF of a laid out ``document``."""
    target = io.BytesIO()
    document.write_pdf(target)
    return target.getvalue()


def _layout_sheets(
    sheets: Sequence[MatchupSheet],
    settings: PdfSettings,
    info: PrintInfo,
    font_pt: float | None,
) -> Document:
    """Lay ``sheets`` out at ``font_pt`` in two passes (see ``render_sheets``)."""
    long = long_matchups(sheets, settings, info, font_pt=font_pt)
    return _layout(render_html(sheets, settings, info, font_pt=font_pt, long=long))


def render_pdf(html: str) -> tuple[bytes, int]:
    """Return the PDF of ``html`` and its number of pages.

    Needs the Pango libraries (see ``pdf/native.py``).
    """
    document = _layout(html)
    return _write(document), len(document.pages)


def render_sheets(
    sheets: Sequence[MatchupSheet],
    settings: PdfSettings,
    info: PrintInfo,
    *,
    font_pt: float | None = None,
) -> tuple[bytes, int]:
    """Return the PDF of ``sheets`` and its number of pages, at one font size.

    Two passes: ``long_matchups`` finds the matchups longer than a column, then
    the pages are rendered with only those allowed to split in place. Needs the
    Pango libraries.
    """
    document = _layout_sheets(sheets, settings, info, font_pt)
    return _write(document), len(document.pages)


def _font_sizes(settings: PdfSettings) -> list[float]:
    """Return the sizes ``fit_pdf`` may use, largest first.

    The base size, the 0.25 pt grid values below it and above the minimum, and
    the minimum.
    """
    base, minimum = settings.base_font_pt, settings.min_font_pt
    sizes = [base]
    step = math.ceil(base / _FIT_STEP_PT) - 1
    while step * _FIT_STEP_PT > minimum:
        sizes.append(step * _FIT_STEP_PT)
        step -= 1
    if minimum < base:
        sizes.append(minimum)
    return sizes


def fit_pdf(
    sheets: Sequence[MatchupSheet], settings: PdfSettings, info: PrintInfo
) -> FittedPdf:
    """Return the PDF of ``sheets`` on the fewest pages, with the largest text.

    The page count at ``settings.min_font_pt`` is the target; the text gets the
    largest size from ``settings.base_font_pt`` down that needs no more pages,
    so it shrinks only when that saves a page and never below the minimum.
    Each size is laid out in two passes like ``render_sheets``. Needs the Pango
    libraries.
    """
    *larger, minimum = _font_sizes(settings)
    smallest = _layout_sheets(sheets, settings, info, minimum)
    # Every size is tried in turn: with matchups kept together the page count
    # need not be monotonic in the size, so no binary search.
    for font_pt in larger:
        document = _layout_sheets(sheets, settings, info, font_pt)
        if len(document.pages) <= len(smallest.pages):
            break
    else:
        font_pt, document = minimum, smallest
    return FittedPdf(_write(document), len(document.pages), font_pt)
