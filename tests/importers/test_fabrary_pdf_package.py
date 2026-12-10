"""Tests for the public names of the decklist registration pdf parser's package."""

from fab_sideboard_companion.importers.fabrary import pdf


def test_public_names() -> None:
    """Callers import these from the package, whichever submodule holds them."""
    assert set(pdf.__all__) == {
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
    }
    assert [name for name in pdf.__all__ if not hasattr(pdf, name)] == []
