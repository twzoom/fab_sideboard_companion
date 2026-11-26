"""Tests for the PDF settings (``pdf/settings.py``)."""

import json
import logging

import pytest
from pydantic import ValidationError

from fab_sideboard_companion.domain.enums import PitchDisplay
from fab_sideboard_companion.pdf.settings import (
    PageSize,
    PdfSettings,
    PdfVersion,
    SheetField,
    load_layout,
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


def changed_settings() -> PdfSettings:
    return settings(
        version=PdfVersion.COMPACT,
        base_font_pt=8.5,
        min_font_pt=5,
        columns=4,
        margin_mm=2.5,
        page_size=PageSize.A4,
        fields=frozenset({SheetField.NOTE, SheetField.CARDS}),
        pitch_display=PitchDisplay.DOTS,
        needs_attention=False,
        footer=False,
    )


@pytest.mark.parametrize(
    "original",
    [
        PdfSettings.defaults(PdfVersion.FULL),
        PdfSettings.defaults(PdfVersion.COMPACT),
        changed_settings(),
    ],
    ids=["full", "compact", "changed"],
)
def test_layout_json_round_trip(original: PdfSettings) -> None:
    text = original.layout_json()
    found = PdfSettings.from_layout_json(
        text,
        version=original.version,
        pitch_display=original.pitch_display,
        needs_attention=original.needs_attention,
    )
    assert found == original
    assert found.layout_json() == text
    assert json.loads(text)["fields"] == sorted(original.fields)


def test_layout_json_leaves_out_page_and_app_values() -> None:
    assert set(json.loads(changed_settings().layout_json())) == {
        "base_font_pt",
        "min_font_pt",
        "columns",
        "margin_mm",
        "page_size",
        "fields",
        "footer",
    }


def layout_text(**changes: object) -> str:
    saved = json.loads(PdfSettings.defaults(PdfVersion.FULL).layout_json())
    return json.dumps(saved | changes)


INVALID_LAYOUTS = {
    "unknown key": layout_text(extra=1),
    "min above base": layout_text(min_font_pt=11),
    "bad page size": layout_text(page_size="legal"),
    "missing keys": "{}",
    "not JSON": "not json",
    "array": "[1]",
    "string": '"x"',
    "version key": layout_text(version="compact"),
    "pitch display key": layout_text(pitch_display="dots"),
    "marker key": layout_text(needs_attention=False),
}


@pytest.mark.parametrize("text", INVALID_LAYOUTS.values(), ids=INVALID_LAYOUTS)
def test_from_layout_json_rejects_invalid(text: str) -> None:
    with pytest.raises(ValidationError):
        PdfSettings.from_layout_json(
            text,
            version=PdfVersion.FULL,
            pitch_display=PitchDisplay.TEXT,
            needs_attention=True,
        )


@pytest.mark.parametrize("version", PdfVersion)
def test_load_layout_none_gives_defaults(version: PdfVersion) -> None:
    found = load_layout(
        None,
        version=version,
        pitch_display=PitchDisplay.DOTS,
        needs_attention=False,
    )
    assert found.version is version
    assert found.layout_json() == PdfSettings.defaults(version).layout_json()
    assert found.pitch_display is PitchDisplay.DOTS
    assert not found.needs_attention


def test_load_layout_reads_saved_text() -> None:
    saved = changed_settings()
    found = load_layout(
        saved.layout_json(),
        version=PdfVersion.COMPACT,
        pitch_display=PitchDisplay.DOTS,
        needs_attention=False,
    )
    assert found == saved


def test_load_layout_invalid_logs_and_gives_defaults(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        found = load_layout(
            "[1]",
            version=PdfVersion.COMPACT,
            pitch_display=PitchDisplay.TEXT,
            needs_attention=True,
        )
    assert found == PdfSettings.defaults(PdfVersion.COMPACT)
    assert "compact PDF layout" in caplog.text
