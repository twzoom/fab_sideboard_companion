"""The PDF layout settings (``PdfSettings``) of the two sheet versions."""

import logging
from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, Field, field_serializer, model_validator

from fab_sideboard_companion.domain.enums import PitchDisplay
from fab_sideboard_companion.domain.rules import MODEL_CONFIG

MIN_FONT_PT = 4
MAX_FONT_PT = 24
MAX_COLUMNS = 4
MAX_MARGIN_MM = 30

_LOG = logging.getLogger(__name__)


class PdfVersion(StrEnum):
    """Which notes the sheet prints."""

    FULL = "full"
    """Each matchup's full note (its short note when the full one is empty)."""
    COMPACT = "compact"
    """Short notes only."""


class PageSize(StrEnum):
    """The paper size of the PDF."""

    LETTER = "letter"
    A4 = "a4"


class SheetField(StrEnum):
    """A part of a matchup block that can be left out (the hero always prints)."""

    TURN_ORDER = "turn_order"
    DECK_SIZE = "deck_size"
    CARDS = "cards"
    """The card lines."""
    EQUIPMENT = "equipment"
    """The equipment and weapon lines."""
    NOTE = "note"


type _FontSize = Annotated[float, Field(ge=MIN_FONT_PT, le=MAX_FONT_PT)]


class _Layout(BaseModel):
    """The saved part of ``PdfSettings`` (its JSON form); that class checks ranges."""

    model_config = MODEL_CONFIG

    base_font_pt: float
    min_font_pt: float
    columns: int
    margin_mm: float
    page_size: PageSize
    fields: frozenset[SheetField]
    footer: bool

    @field_serializer("fields")
    def _sorted_fields(self, fields: frozenset[SheetField]) -> list[SheetField]:
        return sorted(fields)


class PdfSettings(BaseModel):
    """Layout settings of one PDF; every invalid value raises ``ValidationError``.

    ``margin_mm`` is the page margin in millimeters. ``min_font_pt`` is how
    small the text may get and is never above ``base_font_pt``.
    ``needs_attention`` prints the marker on matchups that need attention.
    ``defaults(version)`` gives the standard settings of a version.
    ``layout_json`` and ``from_layout_json`` are the saved form of a version's
    layout: every field but ``version``, ``pitch_display`` and
    ``needs_attention``, which come from the caller.
    """

    model_config = MODEL_CONFIG

    version: PdfVersion
    base_font_pt: _FontSize
    min_font_pt: _FontSize
    columns: Annotated[int, Field(ge=1, le=MAX_COLUMNS)]
    margin_mm: Annotated[float, Field(ge=0, le=MAX_MARGIN_MM)]
    page_size: PageSize = PageSize.LETTER
    fields: frozenset[SheetField] = frozenset(SheetField)
    pitch_display: PitchDisplay = PitchDisplay.TEXT
    needs_attention: bool = True
    footer: bool = True

    @model_validator(mode="after")
    def _check_font_sizes(self) -> Self:
        if self.min_font_pt > self.base_font_pt:
            msg = (
                f"the minimum font size ({self.min_font_pt} pt) must not be larger "
                f"than the base font size ({self.base_font_pt} pt)"
            )
            raise ValueError(msg)
        return self

    @classmethod
    def defaults(cls, version: PdfVersion) -> Self:
        """Return the default settings of ``version``."""
        base, minimum, columns = (10, 7, 2) if version is PdfVersion.FULL else (9, 6, 3)
        return cls(
            version=version,
            base_font_pt=base,
            min_font_pt=minimum,
            columns=columns,
            margin_mm=10,
        )

    def layout_json(self) -> str:
        """Return the saved layout fields as JSON (``fields`` sorted)."""
        saved = self.model_dump(include=set(_Layout.model_fields))
        return _Layout.model_validate(saved).model_dump_json()

    @classmethod
    def from_layout_json(
        cls,
        text: str,
        *,
        version: PdfVersion,
        pitch_display: PitchDisplay,
        needs_attention: bool,
    ) -> Self:
        """Rebuild the settings from ``layout_json`` text and the other values.

        Raises:
            ValueError: ``text`` is not a JSON object of exactly the saved
                fields, or a value is invalid (``ValidationError``).

        """
        layout = _Layout.model_validate_json(text)
        others = {
            "version": version,
            "pitch_display": pitch_display,
            "needs_attention": needs_attention,
        }
        return cls.model_validate(dict(layout) | others)


def load_layout(
    text: str | None,
    *,
    version: PdfVersion,
    pitch_display: PitchDisplay,
    needs_attention: bool,
) -> PdfSettings:
    """Return the settings of a saved layout, or the defaults of ``version``.

    ``None`` (nothing saved) gives the defaults. So does text that
    ``from_layout_json`` refuses (edited by hand, or written by a newer app),
    after a logged warning: these are display settings. ``pitch_display`` and
    ``needs_attention`` apply either way.
    """
    if text is not None:
        try:
            return PdfSettings.from_layout_json(
                text,
                version=version,
                pitch_display=pitch_display,
                needs_attention=needs_attention,
            )
        except ValueError as error:
            _LOG.warning(
                "Invalid saved %s PDF layout, using the defaults: %s", version, error
            )
    others = {"pitch_display": pitch_display, "needs_attention": needs_attention}
    return PdfSettings.model_validate(dict(PdfSettings.defaults(version)) | others)
