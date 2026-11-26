"""Tests of the pure export page builders (``ui/export_views.py``)."""

import pytest

from fab_sideboard_companion.pdf.render import FittedPdf
from fab_sideboard_companion.pdf.settings import PdfSettings, PdfVersion, SheetField
from fab_sideboard_companion.ui import export_views

FULL = PdfSettings.defaults(PdfVersion.FULL)
LEFT_OUT = "Archived and Not started heroes are left out."


def test_file_name_replaces_forbidden_characters() -> None:
    name = export_views.file_name(' .a<b>c:d"e/f\\g|h?i*j\tk. ', PdfVersion.FULL)
    assert name == "a-b-c-d-e-f-g-h-i-j-k - full notes.pdf"
    assert export_views.file_name("Dori", PdfVersion.COMPACT) == (
        "Dori - compact sheet.pdf"
    )


@pytest.mark.parametrize("deck_name", ["", "  ", "..", " . . "])
def test_file_name_empty_falls_back(deck_name: str) -> None:
    assert export_views.file_name(deck_name, PdfVersion.FULL) == (
        "deck - full notes.pdf"
    )


def test_summary_base_size() -> None:
    assert export_views.summary(FittedPdf(b"", 3, 10.0), FULL) == (
        "Full notes PDF ready: 3 pages, text at 10 pt (base size)."
    )


def test_summary_shrunk() -> None:
    assert export_views.summary(FittedPdf(b"", 2, 8.75), FULL) == (
        "Full notes PDF ready: 2 pages, text at 8.75 pt "
        "(base 10 pt; shrunk to save a page)."
    )


def test_summary_one_page() -> None:
    assert "ready: 1 page, text" in export_views.summary(FittedPdf(b"", 1, 10), FULL)


def test_summary_names_version() -> None:
    compact = PdfSettings.defaults(PdfVersion.COMPACT)
    found = export_views.summary(FittedPdf(b"", 1, 9), compact)
    assert found.startswith("Compact sheet PDF ready: ")


@pytest.mark.parametrize(
    ("matchups", "attention", "text"),
    [
        (0, 0, "No matchups to print yet. Create one on the Matchups tab."),
        (1, 0, f"1 matchup prints. {LEFT_OUT}"),
        (1, 1, f"1 matchup prints (1 Needs attention). {LEFT_OUT}"),
        (4, 0, f"4 matchups print. {LEFT_OUT}"),
        (4, 1, f"4 matchups print (1 Needs attention). {LEFT_OUT}"),
    ],
)
def test_count_text_variants(matchups: int, attention: int, text: str) -> None:
    view = export_views.ExportView("Dori", matchups, attention)
    assert export_views.count_text(view) == text


def test_change_setting_valid() -> None:
    changed = export_views.change_setting(FULL, "columns", 3)
    assert changed.columns == 3
    assert changed.model_dump() == FULL.model_dump() | {"columns": 3}
    assert FULL.columns == 2


def test_change_setting_min_above_base_readable() -> None:
    with pytest.raises(ValueError, match="minimum") as raised:
        export_views.change_setting(FULL, "min_font_pt", 11.0)
    assert str(raised.value) == (
        "The minimum font size (11 pt) must not be larger than the base font size "
        "(10 pt). This change was not saved."
    )


def test_change_setting_out_of_range_readable() -> None:
    with pytest.raises(ValueError, match="not valid") as raised:
        export_views.change_setting(FULL, "columns", 99)
    assert str(raised.value) == "This value is not valid. This change was not saved."


def test_change_setting_fields() -> None:
    fields = frozenset({SheetField.NOTE, SheetField.CARDS})
    assert export_views.change_setting(FULL, "fields", fields).fields == fields


def test_change_setting_unknown_name() -> None:
    with pytest.raises(ValueError, match="Unknown PDF setting 'paper'"):
        export_views.change_setting(FULL, "paper", 1)


def test_field_labels_cover_every_field() -> None:
    assert set(export_views.FIELD_LABELS) == set(SheetField)
