"""The app-wide pitch warning settings.

A global switch, plus a switch and a threshold in cards for red, yellow and
blue. White (pitchless) and purple have no setting and never raise the warning.
``PitchWarningSettings()`` is the default: on, only blue enabled, every
threshold 1.

**JSON form** (stored by ``store.repo``; ``to_json`` / ``from_json``)::

    {"enabled": true,
     "red": {"enabled": false, "threshold": 1},
     "yellow": {"enabled": false, "threshold": 1},
     "blue": {"enabled": true, "threshold": 1}}
"""

import json
from dataclasses import asdict, dataclass

from pydantic import BaseModel, ConfigDict

from fab_sideboard_companion.domain.enums import Pitch


@dataclass(frozen=True, slots=True)
class ColorWarning:
    """One color's switch and threshold (a change in cards, at least 1)."""

    enabled: bool
    threshold: int

    def __post_init__(self) -> None:
        """Refuse a threshold that is not an ``int`` of at least 1."""
        threshold = self.threshold
        if (
            not isinstance(threshold, int)
            or isinstance(threshold, bool)
            or threshold < 1
        ):
            msg = f"threshold must be an int of at least 1, got {threshold!r}"
            raise ValueError(msg)


_STRICT = ConfigDict(strict=True, extra="forbid")


class _StoredColor(BaseModel):
    model_config = _STRICT

    enabled: bool
    threshold: int

    def value(self) -> ColorWarning:
        return ColorWarning(self.enabled, self.threshold)


class _StoredSettings(BaseModel):
    model_config = _STRICT

    enabled: bool
    red: _StoredColor
    yellow: _StoredColor
    blue: _StoredColor


@dataclass(frozen=True, slots=True)
class PitchWarningSettings:
    """When a changed pitch count raises a warning (``engine.validate``)."""

    enabled: bool = True
    red: ColorWarning = ColorWarning(enabled=False, threshold=1)
    yellow: ColorWarning = ColorWarning(enabled=False, threshold=1)
    blue: ColorWarning = ColorWarning(enabled=True, threshold=1)

    def for_pitch(self, pitch: Pitch) -> ColorWarning | None:
        """Return the color's setting, None for white and purple."""
        colors = {
            Pitch.RED: self.red,
            Pitch.YELLOW: self.yellow,
            Pitch.BLUE: self.blue,
        }
        return colors.get(pitch)

    def to_json(self) -> str:
        """Return the JSON form (see the module docstring)."""
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, text: str) -> PitchWarningSettings:
        """Load and validate settings from their JSON form.

        Raises:
            ValueError: bad JSON, a missing or extra key, a wrong type or a
                threshold below 1.

        """
        stored = _StoredSettings.model_validate_json(text)
        return cls(
            stored.enabled,
            stored.red.value(),
            stored.yellow.value(),
            stored.blue.value(),
        )


DEFAULT_PITCH_WARNING = PitchWarningSettings()
"""``PitchWarningSettings()``, for argument and field defaults."""
