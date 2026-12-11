"""The PDF layout settings (``PdfSettings``) of the matchup sheet."""

import logging
from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, Field, ValidationError, field_serializer

from fab_sideboard_companion.domain.enums import PitchDisplay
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
    """The saved part of ``PdfSettings`` (its JSON form); that class checks ranges.

    A new field goes into ``_LegacyLayout`` too, or old layouts stop loading.
    """

    model_config = MODEL_CONFIG

    font_pt: float
    columns: int
    margin_mm: float
    page_size: PageSize
    fields: frozenset[SheetField]
    footer: bool

    @field_serializer("fields")
    def _sorted_fields(self, fields: frozenset[SheetField]) -> list[SheetField]:
        return sorted(fields)


class _LegacyLayout(BaseModel):
    """A layout saved with a base and a minimum font size (before one font size)."""

    model_config = MODEL_CONFIG

    base_font_pt: float
    min_font_pt: float
    columns: int
    margin_mm: float
    page_size: PageSize
    fields: frozenset[SheetField]
    footer: bool

    def current(self) -> _Layout:
        """Return the layout today: the base size becomes the font size."""
        kept = self.model_dump(exclude={"base_font_pt", "min_font_pt"})
        return _Layout.model_validate(kept | {"font_pt": self.base_font_pt})


def _legacy_layout(text: str, error: ValidationError) -> _Layout:
    """Return the ``_LegacyLayout`` in ``text`` as it is today.

    Raises:
        ValidationError: ``error`` (today's form refused) when ``text`` is no
            legacy layout either.

    """
    try:
        return _LegacyLayout.model_validate_json(text).current()
    except ValidationError:
        raise error from None


class PdfSettings(BaseModel):
    """Layout settings of one PDF; every invalid value raises ``ValidationError``.

    ``font_pt`` is the body text size in points; ``margin_mm`` is the page
    margin in millimeters.
    ``needs_attention`` prints the marker on matchups that need attention.
    ``defaults()`` gives the standard settings. ``layout_json`` and
    ``from_layout_json`` are the saved form of the layout: every field but
    ``pitch_display`` and ``needs_attention``, which come from the caller.
    """

    model_config = MODEL_CONFIG

    font_pt: _FontSize
    columns: Annotated[int, Field(ge=1, le=MAX_COLUMNS)]
    margin_mm: Annotated[float, Field(ge=0, le=MAX_MARGIN_MM)]
    page_size: PageSize = PageSize.LETTER
    fields: frozenset[SheetField] = frozenset(SheetField)
    pitch_display: PitchDisplay = PitchDisplay.TEXT
    needs_attention: bool = True
    footer: bool = True

    @classmethod
    def defaults(cls) -> Self:
        """Return the default settings."""
        return cls(font_pt=8, columns=3, margin_mm=10)

    def layout_json(self) -> str:
        """Return the saved layout fields as JSON (``fields`` sorted)."""
        saved = self.model_dump(include=set(_Layout.model_fields))
        return _Layout.model_validate(saved).model_dump_json()

    @classmethod
    def from_layout_json(
        cls,
        text: str,
        *,
        pitch_display: PitchDisplay,
        needs_attention: bool,
    ) -> Self:
        """Rebuild the settings from ``layout_json`` text and the other values.

        A layout saved with a base and a minimum font size prints at the base.

        Raises:
            ValueError: ``text`` is not a JSON object of exactly the saved
                fields (today's or the legacy ones), or a value is invalid
                (``ValidationError``).

        """
        try:
            layout = _Layout.model_validate_json(text)
        except ValidationError as error:
            layout = _legacy_layout(text, error)
        others = {
            "pitch_display": pitch_display,
            "needs_attention": needs_attention,
        }
        return cls.model_validate(dict(layout) | others)


def load_layout(
    text: str | None,
    *,
    pitch_display: PitchDisplay,
    needs_attention: bool,
) -> PdfSettings:
    """Return the settings of a saved layout, or the defaults.

    ``None`` (nothing saved) gives the defaults. So does text that
    ``from_layout_json`` refuses (edited by hand, or written by a newer app),
    after a logged warning: these are display settings. ``pitch_display`` and
    ``needs_attention`` apply either way.
    """
    if text is not None:
        try:
            return PdfSettings.from_layout_json(
                text,
                pitch_display=pitch_display,
                needs_attention=needs_attention,
            )
        except ValueError as error:
            _LOG.warning("Invalid saved PDF layout, using the defaults: %s", error)
    others = {"pitch_display": pitch_display, "needs_attention": needs_attention}
    return PdfSettings.model_validate(dict(PdfSettings.defaults()) | others)
