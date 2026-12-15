"""What the settings, alias, card data and About routes send and take.

Same rules as ``schemas.py`` (no default on a field sent, views never used as
schemas). A pitch warning threshold below 1 is a 422 here, as in the library.
"""

from typing import TYPE_CHECKING, Annotated, Self

from pydantic import BaseModel, ConfigDict, Field

from fab_sideboard_companion.domain.pitch_warning import (
    ColorWarning,
    PitchWarningSettings,
)
from fab_sideboard_companion.services.views.card_update_views import FetchStatus

if TYPE_CHECKING:
    from fab_sideboard_companion.services import JobProgress, PdfSupportOutcome
    from fab_sideboard_companion.services.views.card_update_views import (
        CappedList,
        FetchOutcome,
    )


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ColorWarningModel(BaseModel):
    """One color's pitch warning switch and threshold, in cards."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool
    threshold: Annotated[int, Field(ge=1, le=1000)]


class SettingsModel(BaseModel):
    """The app-wide settings, as saved and as sent."""

    model_config = ConfigDict(extra="forbid")

    show_unreleased: bool
    auto_archive: bool
    pitch_warning_enabled: bool
    red: ColorWarningModel
    yellow: ColorWarningModel
    blue: ColorWarningModel

    @classmethod
    def of(
        cls, *, show_unreleased: bool, auto_archive: bool, warning: PitchWarningSettings
    ) -> Self:
        """Return the model of the stored settings."""
        return cls(
            show_unreleased=show_unreleased,
            auto_archive=auto_archive,
            pitch_warning_enabled=warning.enabled,
            red=ColorWarningModel(
                enabled=warning.red.enabled, threshold=warning.red.threshold
            ),
            yellow=ColorWarningModel(
                enabled=warning.yellow.enabled, threshold=warning.yellow.threshold
            ),
            blue=ColorWarningModel(
                enabled=warning.blue.enabled, threshold=warning.blue.threshold
            ),
        )

    def warning(self) -> PitchWarningSettings:
        """Return the library's pitch warning settings."""
        return PitchWarningSettings(
            enabled=self.pitch_warning_enabled,
            red=ColorWarning(self.red.enabled, self.red.threshold),
            yellow=ColorWarning(self.yellow.enabled, self.yellow.threshold),
            blue=ColorWarning(self.blue.enabled, self.blue.threshold),
        )


class AliasRowOut(_Out):
    """A hero's aliases; ``in_card_data`` is false for a hero gone from the data."""

    hero: str
    aliases: list[str]
    selected: str | None
    in_card_data: bool


class AliasesOut(_Out):
    """The aliases and the heroes that can still get one."""

    rows: list[AliasRowOut]
    options: list[str]


class AliasIn(BaseModel):
    """Add an alias to a hero."""

    model_config = ConfigDict(extra="forbid")

    hero: Annotated[str, Field(min_length=1, max_length=200)]
    alias: Annotated[str, Field(max_length=200)]


class AliasSelectionIn(BaseModel):
    """Select a hero's alias as its display name; ``alias`` null unselects it."""

    model_config = ConfigDict(extra="forbid")

    hero: Annotated[str, Field(min_length=1, max_length=200)]
    alias: Annotated[str, Field(max_length=200)] | None


class CappedListOut(BaseModel):
    """The lines shown and the rest, which the page folds under "and N more"."""

    shown: list[str]
    rest: list[str]

    @classmethod
    def of(cls, lines: CappedList) -> Self:
        """Return the model of ``lines``."""
        return cls(shown=list(lines.shown), rest=list(lines.rest))


class FlaggedDeckOut(BaseModel):
    """A newly flagged deck and what is new on it."""

    deck_id: int
    name: str
    lines: CappedListOut


class CardUpdateOut(BaseModel):
    """The summary of a card data update that is not yet dismissed."""

    heading: str
    caption: str
    new_heroes: CappedListOut
    changes: CappedListOut
    lifecycle: CappedListOut
    flagged: list[FlaggedDeckOut]
    unflagged: str | None
    notes: list[str]


class CardDataOut(BaseModel):
    """The installed card data version (none when missing) and the pending summary."""

    version: str | None
    summary: CardUpdateOut | None


class FetchOutcomeOut(BaseModel):
    """How an update ended; ``message`` is set for every status but ``updated``."""

    status: FetchStatus
    version: str
    message: str

    @classmethod
    def of(cls, outcome: FetchOutcome) -> Self:
        """Return the model of ``outcome``."""
        return cls(
            status=outcome.status, version=outcome.version, message=outcome.message
        )


class ProgressOut(BaseModel):
    """What the running download reports; ``running`` is false when none runs."""

    running: bool
    job: str | None
    stage: str | None
    step: int | None
    total: int | None

    @classmethod
    def of(cls, progress: JobProgress | None) -> Self:
        """Return the model of ``progress`` (``None``: nothing runs)."""
        if progress is None:
            return cls(running=False, job=None, stage=None, step=None, total=None)
        return cls(
            running=True,
            job=progress.job,
            stage=progress.stage,
            step=progress.step,
            total=progress.total,
        )


class PdfSupportOut(BaseModel):
    """How "Install PDF support" ended; ``message`` says why when it didn't work."""

    installed: bool
    message: str

    @classmethod
    def of(cls, outcome: PdfSupportOutcome) -> Self:
        """Return the model of ``outcome``."""
        return cls(installed=outcome.installed, message=outcome.message)


class QuietOut(BaseModel):
    """The lines of a quiet update's fading message; none when the summary stays."""

    lines: list[str] | None


class AboutOut(_Out):
    """The LSS notice, the credit for the heroes' art and the icon credit."""

    notice: str
    art_credit: str
    credit: str
