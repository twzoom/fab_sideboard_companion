"""Read a PDF with pdfplumber into ``PdfPage``s: words, pitch dots and images.

Any new reading of shapes or images must keep failing loudly on what it doesn't
recognize (dots off change lines are errors).
"""

import io
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO

import pdfplumber
from pdfplumber.utils.exceptions import MalformedPDFException, PdfminerException

from fab_sideboard_companion.importers.fabrary.pdf.models import (
    FabraryPdfError,
    PdfDot,
    PdfImage,
    PdfPage,
    PdfWord,
)
from fab_sideboard_companion.importers.fabrary.pdf.words import DOT_ROUNDNESS

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pdfplumber.page import Page

_DOT_SIZES = (2.0, 8.0)
"""A filled, round shape this wide and high is a pitch dot (Fabrary: 4.5 pt)."""


_DAMAGED_PDF = (
    MalformedPDFException,
    PdfminerException,
    ValueError,
    TypeError,
    IndexError,
    KeyError,
    AttributeError,
)
"""What pdfplumber raises for damaged PDFs (a bad MediaBox leaks a raw
IndexError or TypeError from page construction)."""


def read_pdf_pages(source: Path | bytes | BinaryIO) -> tuple[PdfPage, ...]:
    """Return the words of every page of a PDF (a path, its bytes or a file).

    Page 1's words include the personal fields: never store or log them; pass
    them to ``parse_pdf_pages``, which drops them.

    Raises:
        FabraryPdfError: the data is not a readable PDF.
        OSError: the file can't be read.

    """
    data = pdf_bytes(source)
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return tuple(_page(page) for page in pdf.pages)
    except _DAMAGED_PDF as error:
        msg = f"not a PDF file, or a damaged one ({error}); print the registration sheet again"
        raise FabraryPdfError([msg]) from error


def pdf_bytes(source: Path | bytes | BinaryIO) -> bytes:
    """Return the bytes of a PDF given as a path, its bytes or a file."""
    if isinstance(source, Path):
        return source.read_bytes()
    if isinstance(source, bytes):
        return source
    return source.read()


def _page(page: Page) -> PdfPage:
    words = tuple(
        PdfWord(
            text=str(word["text"]),
            x0=float(word["x0"]),
            x1=float(word["x1"]),
            top=float(word["top"]),
            size=float(word["size"]),
        )
        for word in page.extract_words(extra_attrs=["size"])
    )
    dots = tuple(dot for curve in page.curves if (dot := _dot(curve)) is not None)
    images = tuple(
        PdfImage(
            x0=float(image["x0"]),
            x1=float(image["x1"]),
            top=float(image["top"]),
            bottom=float(image["bottom"]),
        )
        for image in page.images
    )
    return PdfPage(width=float(page.width), words=words, dots=dots, images=images)


def _dot(curve: Mapping[str, Any]) -> PdfDot | None:
    """Return a pdfplumber curve as a pitch dot: small, round and filled."""
    x0, x1 = float(curve["x0"]), float(curve["x1"])
    top, bottom = float(curve["top"]), float(curve["bottom"])
    width, height = x1 - x0, bottom - top
    low, high = _DOT_SIZES
    if (
        not curve.get("fill")
        or not low <= width <= high
        or abs(width - height) > DOT_ROUNDNESS
    ):
        return None
    return PdfDot(x0, x1, top, bottom, _color(curve.get("non_stroking_color")))


def _color(value: object) -> tuple[float, ...]:
    """Return a fill color's components; ``()`` for anything else (a pattern)."""
    if isinstance(value, int | float):
        return (float(value),)
    if isinstance(value, tuple | list) and all(
        isinstance(part, int | float) for part in value
    ):
        return tuple(float(part) for part in value)
    return ()
