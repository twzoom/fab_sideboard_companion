"""Tests for the PDF settings (``pdf/settings.py``)."""

import pytest
from pydantic import ValidationError

from fab_sideboard_companion.domain.enums import PitchDisplay
from fab_sideboard_companion.pdf.settings import (
    PageSize,
    PdfSettings,
    PdfVersion,
    SheetField,
)


def settings(**changes: object) -> PdfSettings:
    fields: dict[str, object] = {
        "version": PdfVersion.FULL,
        "base_font_pt": 10,
        "min_font_pt": 7,
        "columns": 2,
        "margin_mm": 10,
    }
    return PdfSettings.model_validate(fields | changes)


@pytest.mark.parametrize(
    "changes",
    [
        {"min_font_pt": 11},
        {"columns": 0},
        {"columns": 5},
        {"min_font_pt": 3.9},
        {"base_font_pt": 24.5},
        {"base_font_pt": float("nan")},
        {"margin_mm": -1},
        {"margin_mm": 31},
    ],
)
def test_settings_validation(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        settings(**changes)


def test_settings_accepts_limits_and_is_frozen() -> None:
    low = settings(base_font_pt=4, min_font_pt=4, columns=1, margin_mm=0)
    assert low.min_font_pt == low.base_font_pt
    high = settings(base_font_pt=24, columns=4, margin_mm=30)
    assert high.columns == 4
    with pytest.raises(ValidationError):
        high.columns = 2


@pytest.mark.parametrize(
    ("version", "base", "minimum", "columns"),
    [(PdfVersion.FULL, 10, 7, 2), (PdfVersion.COMPACT, 9, 6, 3)],
)
def test_settings_defaults_per_version(
    version: PdfVersion, base: int, minimum: int, columns: int
) -> None:
    found = PdfSettings.defaults(version)
    assert found.version is version
    assert (found.base_font_pt, found.min_font_pt) == (base, minimum)
    assert (found.columns, found.margin_mm) == (columns, 10)
    assert found.page_size is PageSize.LETTER
    assert found.fields == frozenset(SheetField)
    assert found.pitch_display is PitchDisplay.TEXT
    assert found.needs_attention
    assert found.footer
