"""Matchup sheets to HTML and PDF (``make_pdf``).

``templates/sheet.html.j2`` holds the layout and its CSS: the matchup blocks
flow through the page's columns and each is kept together unless it is longer
than a whole column. Such a long matchup fills the rest of its column and goes
on in the next (owner decision). WeasyPrint's ``break-inside: avoid`` would
move it to the next column first, and it splits an ``avoid`` block only when
the block is taller than a fresh column: so the first layout keeps every
matchup together, the matchups it split are the long ones, and only when there
are any is the page laid out again with just those allowed to split in place.
The PDF prints at one font size (``PdfSettings.font_pt``, owner decision: no
shrinking to fit). Only the body text has a size in points; everything else but
the footer is relative to it. WeasyPrint is imported only when something is
laid out: importing this module does not load Pango.
"""

import importlib
import io
from dataclasses import dataclass
from typing import TYPE_CHECKING

from jinja2 import Environment, PackageLoader, StrictUndefined
from markupsafe import Markup

from fab_sideboard_companion.domain.enums import DOT_COLORS, TurnOrder
from fab_sideboard_companion.domain.icons import ICONS, UNKNOWN, VIEW_BOX
from fab_sideboard_companion.domain.loadout_totals import Amount
from fab_sideboard_companion.pdf.native import configure_weasyprint
from fab_sideboard_companion.pdf.settings import PdfPitch, SheetField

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
_NUMBER_DOT = Markup('<span class="dot number pitch-{0}">{0}</span>')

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
class SheetPdf:
    """The PDF ``make_pdf`` made: its bytes and page count."""

    pdf: bytes
    page_count: int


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


def _label(key: CardKey, display: PdfPitch) -> tuple[str, str]:
    """Return the card's name with its pitch as words, dots or a number.

    The second part is the dots or the numbered dot (``Markup``), else the last
    word. Neither is escaped: the template does that.
    """
    # A white (pitchless) card has no pitch text and no dots.
    if display is PdfPitch.TEXT or key.pitch not in DOT_COLORS:
        head, space, tail = str(key).rpartition(" ")
        return head + space, tail
    if display is PdfPitch.NUMBER:
        return f"{key.name} ", _NUMBER_DOT.format(key.pitch.value)
    dots = Markup().join([_DOT.format(key.pitch.value)] * key.pitch.value)
    return f"{key.name} ", dots


def _line(sign: str, line: SheetLine, display: PdfPitch) -> _Line:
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
    return tuple(_line(sign, line, settings.pitch) for line in shown)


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
    if SheetField.DECK_SIZE in fields:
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


def _context(
    sheets: Sequence[MatchupSheet], settings: PdfSettings, info: PrintInfo
) -> dict[str, object]:
    """Return what the template renders."""
    return {
        "settings": settings,
        "info": info,
        "blocks": [_block(sheet, settings) for sheet in sheets],
        "font_pt": settings.font_pt,
        "icon_pt": max(settings.font_pt, ICON_MIN_PT),
        "bottom_margin_mm": _bottom_margin_mm(settings),
        "column_gap_px": COLUMN_GAP_PX,
        "dot_colors": DOT_COLORS,
    }


def render_html(
    sheets: Sequence[MatchupSheet],
    settings: PdfSettings,
    info: PrintInfo,
    *,
    long: Collection[int] = frozenset(),
) -> str:
    """Return the HTML of ``sheets``, in their order, laid out by ``settings``.

    ``long`` holds the indexes of the matchups longer than a column
    (``long_matchups``): only they may split in place. All names and notes are
    escaped.
    """
    return _ENVIRONMENT.get_template(_TEMPLATE).render(
        _context(sheets, settings, info), long=long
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


def _split(document: Document, count: int) -> frozenset[int]:
    """Return the indexes of the matchups ``document`` split over columns.

    A matchup's start anchor (``m``, on every page it covers: the first counts)
    and its end marker (``e``) are in the same column exactly when it was not
    split: on one page, at the same left x (columns are far more than 1 px
    apart). An anchor's value is its box, left x first.
    """
    starts: dict[str, tuple[int, float]] = {}
    for number, page in enumerate(document.pages):
        for anchor, box in page.anchors.items():
            starts.setdefault(anchor, (number, box[0]))
    split: set[int] = set()
    for index in range(count):
        page, x = starts[f"m{index}"]
        end_page, end_x = starts[f"e{index}"]
        if page != end_page or abs(x - end_x) > 1:
            split.add(index)
    return frozenset(split)


def long_matchups(
    sheets: Sequence[MatchupSheet], settings: PdfSettings, info: PrintInfo
) -> frozenset[int]:
    """Return the indexes of the matchups taller than one column.

    Lays the page out with every matchup kept together: WeasyPrint splits only
    those taller than a column. Needs the Pango libraries.
    """
    return _split(_layout(render_html(sheets, settings, info)), len(sheets))


def _write(document: Document) -> bytes:
    """Return the PDF of a laid out ``document``."""
    target = io.BytesIO()
    document.write_pdf(target)
    return target.getvalue()


def make_pdf(
    sheets: Sequence[MatchupSheet], settings: PdfSettings, info: PrintInfo
) -> SheetPdf:
    """Return the PDF of ``sheets`` at ``settings.font_pt``.

    One layout keeps every matchup together; when it split long ones
    (``long_matchups``), a second one lets just those split in place. Needs
    the Pango libraries.
    """
    document = _layout(render_html(sheets, settings, info))
    long = _split(document, len(sheets))
    if long:
        document = _layout(render_html(sheets, settings, info, long=long))
    return SheetPdf(_write(document), len(document.pages))
