"""Tests for the PDF settings (``pdf/settings.py``)."""

import json
import logging

import pytest
from pydantic import ValidationError

from fab_sideboard_companion.domain.enums import PitchDisplay
from fab_sideboard_companion.pdf.settings import (
    PageSize,
    PdfSettings,
    SheetField,
    load_layout,
)


def settings(**changes: object) -> PdfSettings:
    fields: dict[str, object] = {
        "font_pt": 10,
        "columns": 2,
        "margin_mm": 10,
    }
    return PdfSettings.model_validate(fields | changes)


@pytest.mark.parametrize(
    "changes",
    [
        {"columns": 0},
        {"columns": 5},
        {"font_pt": 3.9},
        {"font_pt": 24.5},
        {"font_pt": float("nan")},
        {"min_font_pt": 6},
        {"margin_mm": -1},
        {"margin_mm": 31},
    ],
)
def test_settings_validation(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        settings(**changes)


def test_settings_accepts_limits_and_is_frozen() -> None:
    low = settings(font_pt=4, columns=1, margin_mm=0)
    assert low.font_pt == 4
    high = settings(font_pt=24, columns=4, margin_mm=30)
    assert high.columns == 4
    with pytest.raises(ValidationError):
        high.columns = 2


def test_defaults() -> None:
    found = PdfSettings.defaults()
    assert found.font_pt == 8
    assert (found.columns, found.margin_mm) == (3, 10)
    assert found.page_size is PageSize.LETTER
    assert found.fields == frozenset(SheetField)
    assert found.pitch_display is PitchDisplay.TEXT
    assert found.needs_attention
    assert found.footer


def changed_settings() -> PdfSettings:
    return settings(
        font_pt=8.5,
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
    [PdfSettings.defaults(), changed_settings()],
    ids=["defaults", "changed"],
)
def test_layout_json_round_trip(original: PdfSettings) -> None:
    text = original.layout_json()
    found = PdfSettings.from_layout_json(
        text,
        pitch_display=original.pitch_display,
        needs_attention=original.needs_attention,
    )
    assert found == original
    assert found.layout_json() == text
    assert json.loads(text)["fields"] == sorted(original.fields)


def test_layout_json_leaves_out_page_and_app_values() -> None:
    assert set(json.loads(changed_settings().layout_json())) == {
        "font_pt",
        "columns",
        "margin_mm",
        "page_size",
        "fields",
        "footer",
    }


def layout_text(**changes: object) -> str:
    saved = json.loads(PdfSettings.defaults().layout_json())
    return json.dumps(saved | changes)


def legacy_text(**changes: object) -> str:
    """Return a saved default layout without ``font_pt``, with ``changes``."""
    saved = json.loads(PdfSettings.defaults().layout_json())
    del saved["font_pt"]
    return json.dumps(saved | changes)


INVALID_LAYOUTS = {
    "unknown key": layout_text(extra=1),
    "font and legacy sizes": layout_text(base_font_pt=9, min_font_pt=6),
    "only a legacy base": legacy_text(base_font_pt=9),
    "only a legacy minimum": legacy_text(min_font_pt=6),
    "bad page size": layout_text(page_size="legal"),
    "missing keys": "{}",
    "not JSON": "not json",
    "array": "[1]",
    "string": '"x"',
    "pitch display key": layout_text(pitch_display="dots"),
    "marker key": layout_text(needs_attention=False),
}


@pytest.mark.parametrize("text", INVALID_LAYOUTS.values(), ids=INVALID_LAYOUTS)
def test_from_layout_json_rejects_invalid(text: str) -> None:
    with pytest.raises(ValidationError):
        PdfSettings.from_layout_json(
            text,
            pitch_display=PitchDisplay.TEXT,
            needs_attention=True,
        )


def test_legacy_layout_loads() -> None:
    """A layout saved with a base and a minimum size prints at the base size."""
    text = legacy_text(base_font_pt=10.5, min_font_pt=6, columns=2)
    found = load_layout(text, pitch_display=PitchDisplay.TEXT, needs_attention=True)
    assert found == PdfSettings.defaults().model_copy(
        update={"font_pt": 10.5, "columns": 2}
    )
    assert "base_font_pt" not in found.layout_json()


def test_load_layout_half_legacy_logs_and_gives_defaults(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        found = load_layout(
            legacy_text(base_font_pt=10.5, columns=2),
            pitch_display=PitchDisplay.TEXT,
            needs_attention=True,
        )
    assert found == PdfSettings.defaults()
    assert "Invalid saved PDF layout" in caplog.text


def test_load_layout_none_gives_defaults() -> None:
    found = load_layout(
        None,
        pitch_display=PitchDisplay.DOTS,
        needs_attention=False,
    )
    assert found.layout_json() == PdfSettings.defaults().layout_json()
    assert found.pitch_display is PitchDisplay.DOTS
    assert not found.needs_attention


def test_load_layout_reads_saved_text() -> None:
    saved = changed_settings()
    found = load_layout(
        saved.layout_json(),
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
            pitch_display=PitchDisplay.TEXT,
            needs_attention=True,
        )
    assert found == PdfSettings.defaults()
    assert "Invalid saved PDF layout" in caplog.text
