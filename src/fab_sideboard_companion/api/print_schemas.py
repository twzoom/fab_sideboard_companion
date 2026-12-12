"""What the print routes send and take: the PDF settings and the print view.

Same rules as ``schemas.py`` (no default on a field sent, views never used as
schemas). ``PdfSettingsModel`` holds every saved print setting; its ranges are
the library's, so a value the library would refuse is a 422 here.
"""

from typing import TYPE_CHECKING, Annotated, Self

from pydantic import BaseModel, ConfigDict, Field

from fab_sideboard_companion.pdf.settings import (
    MAX_COLUMNS,
    MAX_FONT_PT,
    MAX_MARGIN_MM,
    MIN_FONT_PT,
    PageSize,
    PdfPitch,
    PdfSettings,
    SheetField,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.services.views.export_views import (
        ExportView,
        StatsView,
    )


class _Out(BaseModel):
    """Built from a view with ``model_validate``."""

    model_config = ConfigDict(from_attributes=True)


class PdfSettingsModel(BaseModel):
    """The print settings, as saved and as sent for a preview."""

    model_config = ConfigDict(extra="forbid")

    font_pt: Annotated[
        float, Field(ge=MIN_FONT_PT, le=MAX_FONT_PT, allow_inf_nan=False)
    ]
    columns: Annotated[int, Field(ge=1, le=MAX_COLUMNS)]
    margin_mm: Annotated[float, Field(ge=0, le=MAX_MARGIN_MM, allow_inf_nan=False)]
    page_size: PageSize
    fields: list[SheetField]
    pitch: PdfPitch
    needs_attention: bool
    footer: bool

    @classmethod
    def of(cls, settings: PdfSettings) -> Self:
        """Return the model of ``settings`` (``fields`` in a fixed order)."""
        return cls(
            font_pt=settings.font_pt,
            columns=settings.columns,
            margin_mm=settings.margin_mm,
            page_size=settings.page_size,
            fields=sorted(settings.fields),
            pitch=settings.pitch,
            needs_attention=settings.needs_attention,
            footer=settings.footer,
        )

    def settings(self) -> PdfSettings:
        """Return the library's settings."""
        return PdfSettings(
            font_pt=self.font_pt,
            columns=self.columns,
            margin_mm=self.margin_mm,
            page_size=self.page_size,
            fields=frozenset(self.fields),
            pitch=self.pitch,
            needs_attention=self.needs_attention,
            footer=self.footer,
        )


class PrintViewOut(_Out):
    """What the Print screen knows of the deck, before any preview."""

    deck_name: str
    matchups: int
    """How many matchups print."""
    needs_attention: int
    """How many of the printed matchups need attention."""
    archived: int
    """How many matchups are archived, so left out."""
    message: str | None
    """Why nothing can print now (a default loadout needs a choice)."""
    unavailable: str | None
    """Set when the PDF libraries can't load: what is wrong and the fix."""
    can_install: bool
    """Whether the app can install the PDF libraries itself (Windows)."""


def print_view_out(
    view: ExportView, unavailable: str | None, *, can_install: bool
) -> PrintViewOut:
    """Return ``view`` with the PDF library problem, if any."""
    return PrintViewOut(
        deck_name=view.deck_name,
        matchups=view.matchups,
        needs_attention=view.needs_attention,
        archived=view.archived,
        message=view.message,
        unavailable=unavailable,
        can_install=can_install,
    )


class StatRowOut(_Out):
    """One picked statistic tag."""

    tag: str
    label: str
    chip: str
    total: bool
    vanished: bool
    captions: list[str]


class StatOptionOut(_Out):
    """One tag that can be added."""

    tag: str
    text: str


class StatsOut(_Out):
    """The picked statistic tags, in print order, and the tags that can be added."""

    rows: list[StatRowOut]
    options: list[StatOptionOut]


def stats_out(view: StatsView) -> StatsOut:
    """Return ``view`` as the statistics section."""
    return StatsOut(
        rows=[
            StatRowOut(
                tag=row.tag,
                label=row.label,
                chip=row.chip,
                total=row.total,
                vanished=row.vanished,
                captions=list(row.captions),
            )
            for row in view.rows
        ],
        options=[StatOptionOut(tag=o.tag, text=o.text) for o in view.options],
    )


class StatTagIn(BaseModel):
    """A statistic tag to add."""

    tag: str


class StatMoveIn(BaseModel):
    """A statistic tag and its new place in the list."""

    tag: str
    index: int
