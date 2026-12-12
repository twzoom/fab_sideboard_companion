"""The local legality override file, ``data/legality_overrides.toml``.

A hand-edited, gitignored TOML file that corrects the legality built from
LSS's policy pages when those lag or are wrong: one ``[[card]]`` table per
entry (``LegalityOverride``). This module reads and validates it;
``legality.decide`` matches the names and applies the entries. Only the app and
``scripts/fetch_cards.py`` load it (``load_default_overrides``). See
``docs/card_data.md``.
"""

import tomllib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Self

from pydantic import BaseModel, ConfigDict, model_validator

from fab_sideboard_companion.cards.legality import OverrideError, Status
from fab_sideboard_companion.paths import data_dir

__all__ = [
    "DEFAULT_OVERRIDES_FILE",
    "OVERRIDES_FILE",
    "LegalityOverride",
    "LegalityOverrides",
    "OverrideError",
    "OverrideFile",
    "load_default_overrides",
    "load_overrides",
]

if TYPE_CHECKING:
    from pathlib import Path

OVERRIDES_FILE = "legality_overrides.toml"
"""The override file's name."""

DEFAULT_OVERRIDES_FILE = data_dir() / OVERRIDES_FILE
"""``legality_overrides.toml`` of the app's data folder (beside ``cards/``)."""


class LegalityOverride(BaseModel):
    """One ``[[card]]`` entry: a card name and what to change about it.

    Without ``pitch`` the entry covers every pitch of the name. A field left
    out keeps what the policy rules decided.
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    name: str
    pitch: Literal["red", "yellow", "blue", "purple"] | None = None
    cc: Status | None = None
    sage: Status | None = None
    ll: Status | None = None
    ll_restricted: bool | None = None
    living_legend: bool | None = None

    def changes(self) -> dict[str, Status | bool]:
        """Return the fields the entry sets, by name."""
        fields = {
            "cc": self.cc,
            "sage": self.sage,
            "ll": self.ll,
            "ll_restricted": self.ll_restricted,
            "living_legend": self.living_legend,
        }
        return {name: value for name, value in fields.items() if value is not None}

    @model_validator(mode="after")
    def _changes_something(self) -> Self:
        if not self.changes():
            msg = (
                f"{self.name!r}: set at least one of cc, sage, ll, ll_restricted, "
                "living_legend"
            )
            raise ValueError(msg)
        return self


class OverrideFile(BaseModel):
    """The TOML file's content."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    card: list[LegalityOverride] = []


@dataclass(frozen=True)
class LegalityOverrides:
    """The entries of an override file; ``source`` names it in error messages."""

    source: str
    entries: tuple[LegalityOverride, ...]

    @classmethod
    def empty(cls) -> Self:
        """Return no overrides."""
        return cls(source="", entries=())


def load_overrides(path: Path) -> LegalityOverrides:
    """Read and validate an override file; a missing file means no overrides.

    Raises:
        OverrideError: if the file can't be read, is not UTF-8 TOML or its
            entries are not ``LegalityOverride``s.

    """
    try:
        data = tomllib.loads(path.read_bytes().decode("utf-8-sig"))
        entries = OverrideFile.model_validate(data).card
    except FileNotFoundError:
        return LegalityOverrides.empty()
    except (OSError, ValueError) as error:
        msg = (
            f"the legality override file {path} can't be loaded (fix or remove "
            f"it): {error}"
        )
        raise OverrideError(msg) from error
    return LegalityOverrides(source=str(path), entries=tuple(entries))


def load_default_overrides() -> LegalityOverrides:
    """Load ``DEFAULT_OVERRIDES_FILE`` (looked up now, so tests can redirect it).

    Raises:
        OverrideError: see ``load_overrides``.

    """
    return load_overrides(DEFAULT_OVERRIDES_FILE)
