"""Read card names that a Fabrary PDF prints as images (``docs/fabrary.md``).

Fabrary's PDF font (Times-Roman, WinAnsi) can't print letters outside
Windows-1252, so a name such as "Riches of Trōpal-Dhani" is drawn as a JPEG
of the name. The PDF parser keeps such a sheet entry as ``name_as_image``
with its ``image_box``; ``read_image_names`` reads that image (its JPEG
pixels, else a render of the box) with Tesseract (``tesserocr``,
single-line mode) and stores the reading in ``PdfCardLine.image_text``.
Card data then accepts the reading only when it equals exactly one
candidate name after ``normalize_name`` (``deck.py``); it never guesses.

The recognition model is pinned like the card data: ``data/ocr/<file>``,
checked against the SHA-256 in ``data/ocr/model.sha256`` (the one place the
hash is pinned; ``scripts/fetch_ocr_model.py`` reads it too) before every
use. A missing or changed model, a Tesseract that can't start or a reading
of nothing never fails the parse: the line keeps ``image_problem`` and the
import fails only where the name is needed (a PDF without a card list txt).
"""

import hashlib
import importlib
import io
import re
import unicodedata
from typing import TYPE_CHECKING

import pdfplumber
from PIL import Image

from fab_sideboard_companion.cards.database import DEFAULT_DATA_DIR

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    import tesserocr
    from pdfplumber.page import Page

    from fab_sideboard_companion.importers.fabrary.pdf import (
        FabraryPdfExport,
        PdfCardLine,
        PicturedChange,
    )

    type _Picture = PdfCardLine | PicturedChange

OCR_DIR = DEFAULT_DATA_DIR.parent / "ocr"
"""``data/ocr`` of the project checkout: the model and its pin."""
MODEL_POINTER = "model.sha256"
"""File in ``data/ocr`` pinning the model: ``<sha256>  <file name>``."""
MODEL_LANGUAGE = "eng"
"""Tesseract language of the pinned model (``eng.traineddata``)."""
RESOLUTION = 576
"""Render resolution (dpi) for an image that isn't a JPEG stream: twice the
images' own 4 px/pt. At exactly 4 px/pt a box that doesn't sit on whole
pixels is resampled and blurs ("Dhani" read as "Dhan1" in a test)."""
_BOX_TOLERANCE = 0.01
"""An image's box matches a line's ``image_box`` within this (points)."""
PDF_TEXT_ENCODING = "cp1252"
"""The PDF font's encoding (WinAnsi): names it can't encode become images."""

_LETTERS = str.maketrans(
    {
        0x03B1: "a",  # Greek alpha (hero name); the OCR model reads "a"
        0x00F0: "d",  # eth
        0x0111: "d",  # d with stroke
        0x00F8: "o",  # o with stroke
        0x0142: "l",  # l with stroke
        0x00FE: "th",  # thorn
        0x00E6: "ae",
        0x0153: "oe",
        0x0131: "i",  # dotless i
        0x2018: "'",
        0x2019: "'",
        0x02BC: "'",
        0x0060: "'",
        0x00B4: "'",
        0x2010: "-",
        0x2011: "-",
        0x2012: "-",
        0x2013: "-",
        0x2014: "-",
        0x2212: "-",
    }
)
"""Lower-case letters without a decomposition; other apostrophes and dashes."""
_SPACES = re.compile(r"\s+")


class OcrModelError(Exception):
    """The pinned recognition model is missing, unpinned or not the pinned file."""


def normalize_name(text: str) -> str:
    """Return ``text`` compared loosely: no accents, one case, plain marks.

    Diacritics are dropped (NFKD, combining marks removed; "Trōpal" is
    "tropal"), letters without a decomposition are spelled out ("ð" is "d"),
    curly apostrophes and other dashes become "'" and "-", and whitespace runs
    become one space. Both the OCR reading and the card names go through it.
    """
    decomposed = unicodedata.normalize("NFKD", text.casefold().translate(_LETTERS))
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return _SPACES.sub(" ", plain).strip()


def printed_as_text(name: str) -> bool:
    """Return whether the PDF font can print ``name`` (all of it in WinAnsi).

    Only names it can't print are drawn as images, so only they are
    candidates for a sheet entry whose name is an image ("é" and "í" print
    as text; "ō" and "ṣ" don't).
    """
    try:
        name.encode(PDF_TEXT_ENCODING)
    except UnicodeEncodeError:
        return False
    return True


def pinned_model(ocr_dir: Path = OCR_DIR) -> tuple[str, str]:
    """Return the pinned model's SHA-256 and file name from ``model.sha256``.

    Raises:
        OcrModelError: the pin file is missing or malformed.

    """
    pointer = ocr_dir / MODEL_POINTER
    try:
        parts = pointer.read_text(encoding="utf-8").split()
    except OSError as error:
        msg = f"{pointer} can't be read ({error})"
        raise OcrModelError(msg) from error
    if (
        len(parts) != len(("sha256", "file"))
        or not re.fullmatch(r"[0-9a-f]{64}", parts[0])
        or parts[1] != f"{MODEL_LANGUAGE}.traineddata"
    ):
        msg = f"{pointer}: expected one line '<sha256>  {MODEL_LANGUAGE}.traineddata'"
        raise OcrModelError(msg)
    return parts[0], parts[1]


def check_model(ocr_dir: Path = OCR_DIR) -> Path:
    """Return the pinned model's path after checking its SHA-256.

    Raises:
        OcrModelError: the pin is missing or malformed, the model is missing
            (``uv run python scripts/fetch_ocr_model.py`` downloads it), or it
            is not the pinned file.

    """
    sha256, name = pinned_model(ocr_dir)
    path = ocr_dir / name
    try:
        content = path.read_bytes()
    except OSError as error:
        msg = (
            f"the text recognition model {path} can't be read ({error}); run "
            "`uv run python scripts/fetch_ocr_model.py` to download it"
        )
        raise OcrModelError(msg) from error
    digest = hashlib.sha256(content).hexdigest()
    if digest != sha256:
        msg = f"{path} is not the pinned model (SHA-256 {digest}, pinned {sha256})"
        raise OcrModelError(msg)
    return path


def read_image_names(
    data: bytes, export: FabraryPdfExport, ocr_dir: Path | None = None
) -> FabraryPdfExport:
    """Return ``export`` with its image names read (``image_text``).

    ``data`` is the PDF the export was parsed from. Every ``name_as_image``
    sheet line and every matchup ``PicturedChange`` gets its stripped
    reading, or, when nothing can be read, ``image_text=None`` and the reason
    in ``image_problem``; one Tesseract session reads them all. It never
    raises for a reading problem; ``ocr_dir`` defaults to ``OCR_DIR``.
    """
    pictured = [line for line in export.lines if line.name_as_image]
    changes = [change for matchup in export.matchups for change in matchup.pictured]
    targets: list[_Picture] = [*pictured, *changes]
    jobs = [(target.page, target.image_box) for target in targets]
    if export.hero_image_box is not None:
        jobs.append((1, export.hero_image_box))
    if not jobs:
        return export
    try:
        readings = _read(data, jobs, check_model(ocr_dir or OCR_DIR))
    except OcrModelError as error:
        problem = f"the text recognition model can't be used: {error}"
        updates = [{"image_text": None, "image_problem": problem} for _ in jobs]
    else:
        updates = [
            {"image_text": text, "image_problem": ""}
            if text
            else {"image_text": None, "image_problem": "no text could be read in it"}
            for text in readings
        ]
    read = {
        id(target): target.model_copy(update=update)
        for target, update in zip(targets, updates[: len(targets)], strict=True)
    }
    hero = {}
    if export.hero_image_box is not None:
        hero = {
            "hero_image_text": updates[-1]["image_text"],
            "hero_image_problem": updates[-1]["image_problem"],
        }
    lines = tuple(read.get(id(line), line) for line in export.lines)
    matchups = tuple(
        matchup.model_copy(
            update={"pictured": tuple(read.get(id(c), c) for c in matchup.pictured)}
        )
        for matchup in export.matchups
    )
    return export.model_copy(update={"lines": lines, "matchups": matchups, **hero})


def _start_tesseract(model: Path) -> tesserocr.PyTessBaseAPI:
    """Load tesserocr and start it on ``model`` in single-line mode.

    tesserocr (a native library) is imported only here, when an image name
    needs it, so a broken install fails only such an import, not the app.

    Raises:
        OcrModelError: tesserocr can't be loaded.
        RuntimeError: Tesseract can't start with the model.

    """
    try:
        module = importlib.import_module("tesserocr")
    except (ImportError, OSError) as error:
        msg = f"Tesseract (tesserocr) can't be loaded ({error})"
        raise OcrModelError(msg) from error
    api: type[tesserocr.PyTessBaseAPI] = module.PyTessBaseAPI
    # The stubs type the PSM members as "...": the module's value is used.
    return api(path=str(model.parent), lang=MODEL_LANGUAGE, psm=module.PSM.SINGLE_LINE)


def _read(
    data: bytes,
    jobs: Sequence[tuple[int, tuple[float, float, float, float] | None]],
    model: Path,
) -> list[str]:
    """Return the OCR reading of each ``(page, box)`` image (stripped, maybe "").

    Raises:
        OcrModelError: tesserocr can't be loaded, Tesseract can't start with
            the model, or an image can't be found or rendered.

    """
    try:
        with (
            pdfplumber.open(io.BytesIO(data)) as pdf,
            _start_tesseract(model) as api,
        ):
            readings = []
            for page, box in jobs:
                if box is None:
                    readings.append("")
                    continue
                api.SetImage(_bitmap(pdf.pages[page - 1], box))
                readings.append(api.GetUTF8Text().strip())
    except (RuntimeError, ValueError, OSError, IndexError) as error:
        msg = f"Tesseract could not read the image ({error})"
        raise OcrModelError(msg) from error
    return readings


def _bitmap(page: Page, box: tuple[float, float, float, float]) -> Image.Image:
    """Return the image at ``box``: its own pixels, else a render of the box.

    Fabrary's images are JPEG streams, which Pillow opens as they are (exact
    pixels). Anything else (raw pixel data, an inline image) is rendered at
    ``RESOLUTION``.
    """
    x0, x1, top, bottom = box
    for image in page.images:
        found = (image["x0"], image["x1"], image["top"], image["bottom"])
        if all(abs(a - b) <= _BOX_TOLERANCE for a, b in zip(found, box, strict=True)):
            try:
                bitmap = Image.open(io.BytesIO(image["stream"].get_data()))
                bitmap.load()
            except OSError, ValueError, AttributeError:
                break
            return bitmap
    return page.crop((x0, top, x1, bottom)).to_image(resolution=RESOLUTION).original
