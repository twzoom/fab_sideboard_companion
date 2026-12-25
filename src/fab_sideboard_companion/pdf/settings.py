"""The PDF layout settings (``PdfSettings``) of the matchup sheet."""

import logging
from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, Field, ValidationError, field_serializer

from fab_sideboard_companion.domain.rules import MODEL_CONFIG

MIN_FONT_PT = 4
MAX_FONT_PT = 24
MAX_COLUMNS = 4
MAX_MARGIN_MM = 30

_LOG = logging.getLogger(__name__)


class PageSize(StrEnum):
    """The paper size of the PDF."""

    LETTER = "letter"
    A4 = "a4"


class PdfPitch(StrEnum):
    """How the PDF shows a card's pitch (a print setting, default TEXT)."""

    TEXT = "text"
    """The color in words after the name: "Sink Below (red)"."""
    DOTS = "dots"
    """Small colored dots after the name, as many as the pitch value."""
    NUMBER = "number"
    """One larger colored dot with the pitch value in it (reads in greyscale)."""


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


class _Shared(BaseModel):
    """The settings every saved layout holds, whatever its age.

    ``pitch`` and ``needs_attention`` have defaults: layouts saved before they
    were print settings load with them (owner decision: the old app-wide values
    are not carried over). A new field needs one too, or saved layouts stop loading.
    """

    model_config = MODEL_CONFIG

    columns: Annotated[int, Field(ge=1, le=MAX_COLUMNS)]
    margin_mm: Annotated[float, Field(ge=0, le=MAX_MARGIN_MM)]
    page_size: PageSize
    fields: frozenset[SheetField]
    footer: bool
    pitch: PdfPitch = PdfPitch.TEXT
    needs_attention: bool = True

    @field_serializer("fields", when_used="json")
    def _sorted_fields(self, fields: frozenset[SheetField]) -> list[SheetField]:
        return sorted(fields)


class _LegacyLayout(_Shared):
    """A layout saved with a base and a minimum font size (before one font size)."""

    base_font_pt: _FontSize
    min_font_pt: float


class PdfSettings(_Shared):
    """Layout settings of one PDF; every invalid value raises ``ValidationError``.

    ``font_pt`` is the body text size in points; ``margin_mm`` is the page
    margin in millimeters.
    ``pitch`` is how card pitch prints; ``needs_attention`` prints the marker on
    matchups that need attention.
    ``defaults()`` gives the standard settings. ``layout_json`` and
    ``from_layout_json`` are the saved form of the layout: every field.
    """

    font_pt: _FontSize

    @classmethod
    def defaults(cls) -> Self:
        """Return the default settings."""
        return cls(
            font_pt=8,
            columns=3,
            margin_mm=10,
            page_size=PageSize.LETTER,
            fields=frozenset(SheetField),
            footer=True,
        )

    def layout_json(self) -> str:
        """Return the settings as JSON (``fields`` sorted)."""
        return self.model_dump_json()

    @classmethod
    def from_layout_json(cls, text: str) -> Self:
        """Rebuild the settings from ``layout_json`` text.

        A layout saved with a base and a minimum font size prints at the base;
        one saved without pitch or marker gets their defaults.

        Raises:
            ValueError: ``text`` is not a JSON object of exactly the saved
                fields (today's or the legacy ones), or a value is invalid
                (``ValidationError``).

        """
        try:
            return cls.model_validate_json(text)
        except ValidationError as error:
            try:
                legacy = _LegacyLayout.model_validate_json(text)
            except ValidationError:
                raise error from None
        kept = legacy.model_dump(exclude={"base_font_pt", "min_font_pt"})
        return cls(font_pt=legacy.base_font_pt, **kept)


def load_layout(text: str | None) -> PdfSettings:
    """Return the settings of a saved layout, or the defaults.

    ``None`` (nothing saved) gives the defaults. So does text that
    ``from_layout_json`` refuses (edited by hand, or written by a newer app),
    after a logged warning: these are display settings.
    """
    if text is not None:
        try:
            return PdfSettings.from_layout_json(text)
        except ValueError as error:
            _LOG.warning("Invalid saved PDF layout, using the defaults: %s", error)
    return PdfSettings.defaults()
