"""Tests for the pitch warning settings."""

import json
from typing import cast

import pytest

from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.pitch_warning import (
    ColorWarning,
    PitchWarningSettings,
)

VALID = json.loads(PitchWarningSettings().to_json())


def test_defaults() -> None:
    settings = PitchWarningSettings()
    assert settings.enabled is True
    assert settings.red == ColorWarning(enabled=False, threshold=1)
    assert settings.yellow == ColorWarning(enabled=False, threshold=1)
    assert settings.blue == ColorWarning(enabled=True, threshold=1)


@pytest.mark.parametrize("threshold", [0, -1, True, 1.5])
def test_threshold_below_one_refused(threshold: object) -> None:
    with pytest.raises(ValueError, match="threshold"):
        ColorWarning(enabled=True, threshold=cast("int", threshold))


def test_for_pitch() -> None:
    settings = PitchWarningSettings()
    assert settings.for_pitch(Pitch.RED) is settings.red
    assert settings.for_pitch(Pitch.YELLOW) is settings.yellow
    assert settings.for_pitch(Pitch.BLUE) is settings.blue
    assert settings.for_pitch(Pitch.WHITE) is None
    assert settings.for_pitch(Pitch.PURPLE) is None


def test_json_round_trip() -> None:
    settings = PitchWarningSettings(
        enabled=False,
        red=ColorWarning(enabled=True, threshold=2),
        yellow=ColorWarning(enabled=False, threshold=3),
        blue=ColorWarning(enabled=True, threshold=4),
    )
    text = settings.to_json()
    assert json.loads(text) == {
        "enabled": False,
        "red": {"enabled": True, "threshold": 2},
        "yellow": {"enabled": False, "threshold": 3},
        "blue": {"enabled": True, "threshold": 4},
    }
    assert PitchWarningSettings.from_json(text) == settings


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not json",
        "[]",
        "{}",
        json.dumps({k: v for k, v in VALID.items() if k != "red"}),
        json.dumps(VALID | {"purple": VALID["red"]}),
        json.dumps(VALID | {"enabled": 1}),
        json.dumps(VALID | {"enabled": "true"}),
        json.dumps(VALID | {"red": None}),
        json.dumps(VALID | {"red": {"enabled": True}}),
        json.dumps(VALID | {"red": {"enabled": True, "threshold": 1, "x": 1}}),
        json.dumps(VALID | {"red": {"enabled": True, "threshold": 0}}),
        json.dumps(VALID | {"red": {"enabled": True, "threshold": "2"}}),
        json.dumps(VALID | {"red": {"enabled": True, "threshold": 1.5}}),
        json.dumps(VALID | {"red": {"enabled": True, "threshold": True}}),
    ],
)
def test_from_json_rejects_malformed(text: str) -> None:
    with pytest.raises(ValueError, match=r"validation error|threshold must be"):
        PitchWarningSettings.from_json(text)
