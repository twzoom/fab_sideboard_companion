"""The PDF layout settings (``PdfSettings``) of the two sheet versions."""

from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, Field, model_validator

from fab_sideboard_companion.domain.enums import PitchDisplay
from fab_sideboard_companion.domain.rules import MODEL_CONFIG

MIN_FONT_PT = 4
MAX_FONT_PT = 24
MAX_COLUMNS = 4
MAX_MARGIN_MM = 30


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


class PdfSettings(BaseModel):
    """Layout settings of one PDF; every invalid value raises ``ValidationError``.

    ``margin_mm`` is the page margin in millimeters. ``min_font_pt`` is how
    small the text may get and is never above ``base_font_pt``.
    ``needs_attention`` prints the marker on matchups that need attention.
    ``defaults(version)`` gives the standard settings of a version.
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
