"""Parser for Fabrary's decklist registration pdf, the "deck registration sheet" (``docs/fabrary.md``).

Page 1 holds the decklist (main and sideboard merged; a long list continues
on the next pages) and personal data (full name, GEM ID, pronouns, date,
event). The personal fields are skipped: they are never returned, and error
messages never quote the text above the "Weapon / Equipment" table. The
matchup pages follow the decklist.

The parser is pure: it knows nothing about card data. The "Pitch 0 / Pitch 1
(Red)" column can't tell pitchless from red cards, so its lines keep
``SheetColumn.WHITE_OR_RED``; resolve them with card data later.

Reading the PDF (``read_pdf_pages``) and parsing its words
(``parse_pdf_pages``) are separate, so the parsing can be tested on words.

Fabrary's "pitch as dots" option draws a matchup line's pitch as filled
circles after the name (1 red, 2 yellow, 3 blue) instead of writing
"(Red)"; the sheet is the same in both styles. The reader keeps those dots
(``PdfPage.dots``) and the images (a name the PDF font can't print, such as
"Riches of Trōpal-Dhani", is drawn as a picture; ``PdfPage.images``).

The public names are this package's (``__all__``). Submodules: ``models`` (the
data), ``reader`` (pdfplumber), ``sheet`` (the decklist), ``grid`` and
``blocks`` (the matchup pages' lines and blocks), ``notes`` (a note's wraps
and line breaks), ``compare`` (against a card list txt), ``file_name`` (the
deck name in the file name) and ``words`` (text lines and errors they share).
"""

from typing import TYPE_CHECKING

from fab_sideboard_companion.importers.fabrary.name_images import read_image_names
from fab_sideboard_companion.importers.fabrary.pdf.blocks import (
    parse_matchups,
    split_change_color,
)
from fab_sideboard_companion.importers.fabrary.pdf.compare import (
    IMAGE_NAME,
    DecklistComparison,
    DecklistDifference,
    compare_decklists,
)
from fab_sideboard_companion.importers.fabrary.pdf.file_name import (
    deck_name_from_file_name,
)
from fab_sideboard_companion.importers.fabrary.pdf.models import (
    PURPLE_CARD_NAMES,
    YELLOW_PITCHLESS_NAMES,
    ChangeAction,
    FabraryMatchup,
    FabraryPdfError,
    FabraryPdfExport,
    MatchupChange,
    PdfCardLine,
    PdfDot,
    PdfImage,
    PdfPage,
    PdfTurnOrder,
    PdfWord,
    PicturedChange,
    SheetColumn,
)
from fab_sideboard_companion.importers.fabrary.pdf.reader import (
    pdf_bytes,
    read_pdf_pages,
)
from fab_sideboard_companion.importers.fabrary.pdf.sheet import (
    SheetParser,
    split_sheet_name,
)
from fab_sideboard_companion.importers.fabrary.pdf.words import Errors

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path
    from typing import BinaryIO

__all__ = [
    "IMAGE_NAME",
    "PURPLE_CARD_NAMES",
    "YELLOW_PITCHLESS_NAMES",
    "ChangeAction",
    "DecklistComparison",
    "DecklistDifference",
    "FabraryMatchup",
    "FabraryPdfError",
    "FabraryPdfExport",
    "MatchupChange",
    "PdfCardLine",
    "PdfDot",
    "PdfImage",
    "PdfPage",
    "PdfTurnOrder",
    "PdfWord",
    "PicturedChange",
    "SheetColumn",
    "compare_decklists",
    "deck_name_from_file_name",
    "parse_pdf_export",
    "parse_pdf_pages",
    "read_pdf_pages",
    "split_change_color",
    "split_sheet_name",
]


def parse_pdf_pages(pages: Sequence[PdfPage]) -> FabraryPdfExport:
    """Parse the words of a Fabrary decklist registration pdf (see ``read_pdf_pages``).

    Page 1 must be the registration sheet; its pitch columns may continue on
    the next pages, up to the page with "Total cards". The equipment table,
    pitch columns and "Total cards" are checked against their totals. The
    matchup pages follow (the first carries the "Matchup configurations"
    heading); a PDF without them has no matchups. Blocks flow in 2 columns,
    or 3 with Fabrary's "denser matchup grid"; the columns are found from
    where the matchup names start. Matchups are returned in reading order:
    blocks side by side are read left to right. A block whose lines continue
    at the top of the next page (same column) is joined.

    Raises:
        FabraryPdfError: every problem found, each naming its page and line.

    """
    errors = Errors()
    if not pages:
        errors.page(1, "the PDF has no pages")
        errors.raise_if_any()
    sheet = SheetParser(pages, errors)
    sheet.run()
    matchups = (
        ()
        if sheet.mixed
        else parse_matchups(pages[sheet.used :], sheet.used + 1, errors)
    )
    errors.raise_if_any()
    warnings: list[str] = []
    lines = sheet.lines(warnings)
    return FabraryPdfExport(
        hero=sheet.hero,
        lines=lines,
        matchups=matchups,
        warnings=tuple(warnings),
        hero_image_box=(
            None
            if sheet.hero_image is None
            else (
                sheet.hero_image.x0,
                sheet.hero_image.x1,
                sheet.hero_image.top,
                sheet.hero_image.bottom,
            )
        ),
    )


def parse_pdf_export(source: Path | bytes | BinaryIO) -> FabraryPdfExport:
    """Read and parse a Fabrary decklist registration pdf (a path, its bytes or a file).

    Sheet names printed as images are then read with OCR
    (``read_image_names``); a reading problem stays on the line.

    Raises:
        FabraryPdfError: not a PDF, or every problem found in it (see
            ``parse_pdf_pages``).

    """
    data = pdf_bytes(source)
    return read_image_names(data, parse_pdf_pages(read_pdf_pages(data)))
