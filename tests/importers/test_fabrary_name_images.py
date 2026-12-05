"""Tests for reading card names a Fabrary PDF prints as images (OCR)."""

import ast
import hashlib
import importlib
import inspect
import pkgutil
import sys
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.importers.fabrary import deck, name_images, pdf
from fab_sideboard_companion.importers.fabrary.name_images import (
    MODEL_POINTER,
    OCR_DIR,
    OcrModelError,
    check_model,
    normalize_name,
    pinned_model,
    printed_as_text,
    read_image_names,
)
from fab_sideboard_companion.importers.fabrary.pdf import (
    FabraryPdfExport,
    PdfCardLine,
    SheetColumn,
    parse_pdf_export,
    parse_pdf_pages,
    read_pdf_pages,
)

if TYPE_CHECKING:
    from pathlib import Path

    from pdfplumber.page import Page
    from PIL import Image

RICHES = "Riches of Trōpal-Dhani"
KASAYA = "Twelve Petal Kāṣāya"
EN_DASH = chr(0x2013)
RIGHT_QUOTE = chr(0x2019)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (RICHES, "riches of tropal-dhani"),
        (KASAYA, "twelve petal kasaya"),
        (f"  Riches  of\tTropal{EN_DASH}Dhani ", "riches of tropal-dhani"),
        (f"Warmonger{RIGHT_QUOTE}s Diplomacy", "warmonger's diplomacy"),
        ("Jarl Vetreiði", "jarl vetreidi"),
        ("Potion of Déjà Vu", "potion of deja vu"),
        ("STRASSE Ærø", "strasse aero"),
    ],
)
def test_normalize_name(text: str, expected: str) -> None:
    assert normalize_name(text) == expected


def test_printed_as_text() -> None:
    """Only names with a letter outside Windows-1252 become images."""
    assert printed_as_text("Tremor of íArathael")
    assert printed_as_text("Potion of Déjà Vu")
    assert printed_as_text(f"Warmonger{RIGHT_QUOTE}s Diplomacy")
    assert not printed_as_text(RICHES)
    assert not printed_as_text(KASAYA)


def test_committed_model_matches_its_pin() -> None:
    sha256, name = pinned_model()
    assert name == "eng.traineddata"
    path = check_model()
    assert path == OCR_DIR / name
    assert hashlib.sha256(path.read_bytes()).hexdigest() == sha256


def _pin(directory: Path, content: bytes, line: str | None = None) -> None:
    directory.mkdir(exist_ok=True)
    (directory / "eng.traineddata").write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    pin = f"{digest}  eng.traineddata\n" if line is None else line
    (directory / MODEL_POINTER).write_text(pin, encoding="utf-8")


def test_model_pin_problems(tmp_path: Path) -> None:
    with pytest.raises(OcrModelError, match="can't be read"):
        pinned_model(tmp_path)
    _pin(tmp_path, b"model", "not a pin\n")
    with pytest.raises(OcrModelError, match="expected one line"):
        check_model(tmp_path)
    _pin(tmp_path, b"model", f"{'0' * 64}  eng.traineddata\n")
    with pytest.raises(OcrModelError, match="is not the pinned model"):
        check_model(tmp_path)
    (tmp_path / "eng.traineddata").unlink()
    with pytest.raises(OcrModelError, match=r"scripts/fetch_ocr_model\.py"):
        check_model(tmp_path)


@pytest.fixture(scope="module")
def name_images_export(name_images_pdf_path: Path) -> FabraryPdfExport:
    """Return the parsed name-image fixture (read with the pinned model)."""
    return parse_pdf_export(name_images_pdf_path)


def _pictured(export: FabraryPdfExport) -> dict[SheetColumn, PdfCardLine]:
    return {line.column: line for line in export.lines if line.name_as_image}


def test_real_name_image_is_read(name_images_export: FabraryPdfExport) -> None:
    """The real "Riches" image and a rendered "Kāṣāya" read as their names."""
    lines = _pictured(name_images_export)
    assert set(lines) == {SheetColumn.EQUIPMENT, SheetColumn.YELLOW}
    yellow, equipment = lines[SheetColumn.YELLOW], lines[SheetColumn.EQUIPMENT]
    assert yellow.image_text is not None
    assert normalize_name(yellow.image_text) == normalize_name(RICHES)
    assert equipment.image_text is not None
    assert normalize_name(equipment.image_text) == normalize_name(KASAYA)
    assert (yellow.image_problem, equipment.image_problem) == ("", "")
    assert yellow.image_box == pytest.approx((223.4, 322.9, 269.2, 283.95))


def test_made_up_name_image_reads_as_no_card(name_image_unknown_pdf_path: Path) -> None:
    yellow = _pictured(parse_pdf_export(name_image_unknown_pdf_path))[
        SheetColumn.YELLOW
    ]
    assert yellow.image_text
    assert normalize_name(yellow.image_text) != normalize_name(RICHES)


def test_unusable_model_leaves_the_names_unread(
    name_images_pdf_path: Path, tmp_path: Path
) -> None:
    """A missing model or one Tesseract can't load fails safely, per line."""
    data = name_images_pdf_path.read_bytes()
    parsed = parse_pdf_pages(read_pdf_pages(data))
    missing = _pictured(read_image_names(data, parsed, tmp_path / "nothing"))
    for line in missing.values():
        assert line.image_text is None
        assert line.image_problem.startswith(
            "the text recognition model can't be used: "
        )
    _pin(tmp_path / "junk", b"not a Tesseract model")
    junk = _pictured(read_image_names(data, parsed, tmp_path / "junk"))
    for line in junk.values():
        assert line.image_text is None
        assert "Tesseract could not read the image" in line.image_problem


INLINE_BOX = (200.0, 360.0, 227.89, 241.89)
"""Where ``_pdf_with_inline_image`` puts its image (x0, x1, top, bottom)."""


def test_broken_tesserocr_fails_only_the_image_names(
    name_images_pdf_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tesserocr that can't be imported leaves the names unread (no crash)."""
    monkeypatch.setitem(sys.modules, "tesserocr", None)  # import raises
    data = name_images_pdf_path.read_bytes()
    lines = _pictured(read_image_names(data, parse_pdf_pages(read_pdf_pages(data))))
    for line in lines.values():
        assert line.image_text is None
        assert line.image_problem.startswith(
            "the text recognition model can't be used: Tesseract (tesserocr) "
            "can't be loaded"
        )


def test_tesserocr_is_not_imported_at_module_level() -> None:
    """The native library loads only when an image name is read.

    Module-level imports of the importer modules run on every app start; only
    ``if TYPE_CHECKING:`` may name tesserocr there.
    """
    submodules = [
        importlib.import_module(f"{pdf.__name__}.{found.name}")
        for found in pkgutil.iter_modules(pdf.__path__)
    ]
    assert submodules
    for module in (name_images, pdf, *submodules, deck):
        tree = ast.parse(inspect.getsource(module))
        for node in tree.body:
            names = (
                [alias.name for alias in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
                if isinstance(node, ast.ImportFrom)
                else []
            )
            assert "tesserocr" not in names, module.__name__


def _pdf_with_inline_image() -> bytes:
    """Return a one-page PDF: a 1x1 white inline image with a name over it.

    The inline image's data is no image file, so the box gets rendered, and
    the render shows the name (Times-Roman text drawn over the image).
    """
    content = (
        b"q 160 0 0 14 200 600 cm BI /W 1 /H 1 /CS /G /BPC 8 ID \xff EI Q "
        b"BT /F1 10.5 Tf 201 603 Td (Riches of Tropal-Dhani) Tj ET"
    )
    return (
        b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
        b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 595.28 841.89]"
        b"/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>endobj\n"
        + f"4 0 obj<</Length {len(content)}>>stream\n".encode()
        + content
        + b"\nendstream endobj\n"
        b"5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Times-Roman>>endobj\n"
        b"trailer<</Root 1 0 R/Size 6>>\n%%EOF\n"
    )


def _line(box: tuple[float, float, float, float] | None) -> PdfCardLine:
    return PdfCardLine(
        name="",
        count=1,
        column=SheetColumn.YELLOW,
        page=1,
        line=3,
        name_as_image=True,
        image_box=box,
    )


def test_image_that_is_no_jpeg_is_rendered() -> None:
    """A box whose image isn't a JPEG is rendered; a line without a box isn't."""
    no_image_there = (199.0, 361.0, 227.0, 242.0)
    export = FabraryPdfExport(
        hero="Kano",
        lines=(_line(INLINE_BOX), _line(no_image_there), _line(None)),
        matchups=(),
    )
    rendered, around, boxless = read_image_names(_pdf_with_inline_image(), export).lines
    for line in (rendered, around):
        assert line.image_text is not None
        assert normalize_name(line.image_text) == normalize_name(RICHES)
    assert boxless.image_text is None
    assert boxless.image_problem == "no text could be read in it"


def test_export_without_name_images_is_unchanged() -> None:
    export = FabraryPdfExport(hero="Kano", lines=(), matchups=())
    assert read_image_names(b"not even a PDF", export) is export


@pytest.mark.slow
@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("gravy_standard_text", {"riches of tropal-dhani"}),
        ("zen_dense_text", {"twelve petal kasaya"}),
    ],
)
def test_change_line_name_images_are_read(
    fabrary_dir: Path, case: str, expected: set[str]
) -> None:
    """Matchup change lines with an image name are read like the sheet's (one session)."""
    export = parse_pdf_export(fabrary_dir / "cases" / f"{case}.pdf")
    changes = [c for matchup in export.matchups for c in matchup.pictured]
    assert changes
    assert {c.image_problem for c in changes} == {""}
    readings = {normalize_name(c.image_text or "") for c in changes}
    assert readings == expected


ALPHA_HERO = chr(0x3B1) + "-01, First Cogwarden"
"""The hero name that starts with a Greek alpha."""


def test_greek_alpha_normalizes_to_a() -> None:
    """The OCR model can't output the Greek alpha: it reads "a" (a hero name)."""
    assert normalize_name(ALPHA_HERO) == "a-01, first cogwarden"
    assert normalize_name("a-01, First Cogwarden") == "a-01, first cogwarden"


@pytest.mark.slow
def test_hero_image_is_read_from_its_own_box_only(
    fabrary_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The hero image's reading equals the hero; the only area read is its box."""
    boxes = []
    real = name_images._bitmap

    def spy(page: Page, box: tuple[float, float, float, float]) -> Image.Image:
        boxes.append(box)
        return real(page, box)

    monkeypatch.setattr(name_images, "_bitmap", spy)
    export = parse_pdf_export(fabrary_dir / "cases" / "alpha01_standard_dots.pdf")
    assert export.hero == ""
    assert export.hero_image_box is not None
    assert export.hero_image_text is not None
    assert normalize_name(export.hero_image_text) == normalize_name(ALPHA_HERO)
    sheet_boxes = [line.image_box for line in export.lines if line.name_as_image]
    assert boxes == [*sheet_boxes, export.hero_image_box]
