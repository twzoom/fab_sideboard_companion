"""Pure builders of the PDF export page's texts (no Streamlit).

``services.export_view`` and ``services.export_pdf`` fill ``ExportView`` and
``ExportResult``; the screen only draws what they hold. ``change_setting`` is
how the page edits a ``PdfSettings``: a refused change raises a readable
``ValueError``.
"""

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pydantic import ValidationError

from fab_sideboard_companion.domain.enums import Format, PitchDisplay
from fab_sideboard_companion.domain.tag_stats import (
    is_offered_stat,
    is_role_stat,
    is_total_stat,
    stat_label,
)
from fab_sideboard_companion.pdf.settings import (
    PageSize,
    PdfSettings,
    PdfVersion,
    SheetField,
)
from fab_sideboard_companion.pdf.sheet import NOT_IN_CARD_DATA
from fab_sideboard_companion.ui import tag_views
from fab_sideboard_companion.ui.models import format_title

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fab_sideboard_companion.domain.tags import DeckTags
    from fab_sideboard_companion.pdf.render import FittedPdf
    from fab_sideboard_companion.pdf.sheet import LeftOut

VERSION_LABELS = {PdfVersion.FULL: "Full notes", PdfVersion.COMPACT: "Compact sheet"}
"""Each version's name on the page, in the summary and in the file name."""
VERSION_CAPTIONS = {
    PdfVersion.FULL: "Full note (short note when empty)",
    PdfVersion.COMPACT: "Short notes only",
}
"""What each version prints, under its name on the page."""
PAGE_SIZE_LABELS = {PageSize.LETTER: "Letter", PageSize.A4: "A4"}
FIELD_LABELS = {
    SheetField.TURN_ORDER: "Turn order",
    SheetField.DECK_SIZE: "Deck size (fat-deck or off-size matchups)",
    SheetField.CARDS: "Card lines",
    SheetField.EQUIPMENT: "Equipment lines",
    SheetField.NOTE: "Note",
}
"""The checkbox label of each part of a matchup block."""
NOTHING_TO_PRINT = "No matchups to print yet. Create one on the Matchups tab."
UNREADABLE_MESSAGE = "The PDF can't be made: the decklist can't be read."
STALE_MESSAGE = (
    "The settings changed since this PDF was made. Generate it again to download."
)

_NOT_SAVED = "This change was not saved."
_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f-\x9f]')
"""What Windows refuses in a file name, and the other control characters."""
_FALLBACK_NAME = "deck"


@dataclass(frozen=True, slots=True)
class ExportView:
    """What the export page knows of the deck; ``message`` replaces the form."""

    deck_name: str
    matchups: int = 0
    """How many matchups print."""
    needs_attention: int = 0
    """How many of the printed matchups need attention."""
    message: str | None = None
    left_out: tuple[LeftOut, ...] = ()
    """The matchups that don't print because of their hero."""
    format: Format = Format.CC


@dataclass(frozen=True, slots=True)
class ExportResult:
    """A made PDF: its bytes, page count, body font size, file name and summary."""

    pdf: bytes
    page_count: int
    font_pt: float
    file_name: str
    summary: str
    stat_tags: tuple[str, ...] = ()
    """The statistic list the PDF was made from."""


@dataclass(frozen=True, slots=True)
class StatRow:
    """One picked statistic tag of the export page's list."""

    tag: str
    label: str
    chip: str
    """The tag itself, or "custom" for a role tag."""
    total: bool
    """Whether it prints as a loadout total."""
    vanished: bool
    """Whether no card of the decklist has the tag now."""

    @property
    def captions(self) -> tuple[str, ...]:
        """Return the notes shown under the label (none for an ordinary row)."""
        found = []
        if self.total:
            found.append("total of the equipped loadout")
        if self.vanished:
            printed = "0" if self.total else "0 (0%)"
            found.append(f"no card in the deck has this tag now: prints {printed}")
        return tuple(found)


@dataclass(frozen=True, slots=True)
class StatOption:
    """One tag the "Add a statistic" selectbox offers."""

    tag: str
    text: str


@dataclass(frozen=True, slots=True)
class StatsView:
    """The "Match deck statistics" section: picked rows and addable tags."""

    rows: tuple[StatRow, ...]
    options: tuple[StatOption, ...]


def file_name(deck_name: str, version: PdfVersion) -> str:
    """Return the PDF's file name, "<deck name> - full notes.pdf" or alike.

    Characters Windows refuses become "-" and surrounding spaces and dots are
    stripped; a name with nothing left is "deck".
    """
    name = _FORBIDDEN.sub("-", deck_name).strip(" .") or _FALLBACK_NAME
    return f"{name} - {VERSION_LABELS[version].lower()}.pdf"


def summary(fitted: FittedPdf, settings: PdfSettings) -> str:
    """Return what was made: the version, its page count and the font size used."""
    pages = "1 page" if fitted.page_count == 1 else f"{fitted.page_count} pages"
    base = settings.base_font_pt
    if fitted.font_pt < base:
        size = f"{fitted.font_pt:g} pt (base {base:g} pt; shrunk to save a page)"
    else:
        size = f"{base:g} pt (base size)"
    return f"{VERSION_LABELS[settings.version]} PDF ready: {pages}, text at {size}."


def count_text(view: ExportView) -> str:
    """Return how many matchups print, or ``NOTHING_TO_PRINT``."""
    if view.matchups == 0:
        return NOTHING_TO_PRINT
    counted = (
        "1 matchup prints" if view.matchups == 1 else f"{view.matchups} matchups print"
    )
    if view.needs_attention:
        counted += f" ({view.needs_attention} Needs attention)"
    return f"{counted}. Not started heroes are left out."


def left_out_heading(view: ExportView) -> str:
    """Return the heading of the list of matchups left off the PDF."""
    return f"Left off the PDF ({len(view.left_out)})"


def left_out_lines(view: ExportView) -> tuple[str, ...]:
    """Return one line per matchup left off the PDF: the hero and the reason."""
    return tuple(f"{entry.hero}: {entry.reason}" for entry in view.left_out)


def left_out_caption(view: ExportView) -> str:
    """Return why the listed matchups don't print."""
    why = f"not legal or banned in {format_title(view.format)}"
    if any(entry.reason == NOT_IN_CARD_DATA for entry in view.left_out):
        why = f"{NOT_IN_CARD_DATA}, or {why},"
    return f"Matchups against a hero who is {why} don't print."


def app_settings_text(settings: PdfSettings) -> str:
    """Return the line naming the app settings the PDF follows."""
    pitch = "colored dots" if settings.pitch_display is PitchDisplay.DOTS else "words"
    marker = "on" if settings.needs_attention else "off"
    return (
        f"Pitch: {pitch} · NEEDS ATTENTION marker: {marker}. "
        "Change these under Settings in the sidebar."
    )


def _option_text(option: tag_views.RankingOption) -> str:
    tag = option.tag
    cards = "1 card" if option.cards == 1 else f"{option.cards} cards"
    if option.kind == tag_views.KIND_ROLE:
        return f"{tag} · custom · {cards}"
    if option.kind == tag_views.KIND_LOCK:
        return f"{tag} · {cards}"
    counted = "loadout total" if is_total_stat(tag) else cards
    return f"{stat_label(tag)} ({tag}) · {counted}"


def stats_view(picked: Sequence[str], tags: DeckTags) -> StatsView:
    """Return the statistics section of the ``picked`` list.

    ``tags`` are the deck's tags with rankings synced to its decklist. Offered
    are the ranked tags and every role tag in use that is not picked yet, in the
    order of the Rankings list; numbered forms of a total keyword never are.
    """
    ranked = tag_views.ranking_options(tags)
    held = {option.tag for option in ranked}
    rows = tuple(
        StatRow(
            tag=tag,
            label=stat_label(tag),
            chip="custom" if is_role_stat(tag) else tag,
            total=is_total_stat(tag),
            vanished=tag not in held,
        )
        for tag in picked
    )
    unranked = (
        tag_views.RankingOption(name, tag_views.KIND_ROLE, 0)
        for name in tags.role_tag_names - held
    )
    options = tuple(
        StatOption(option.tag, _option_text(option))
        for option in sorted((*ranked, *unranked), key=tag_views.option_order)
        if option.tag not in picked and is_offered_stat(option.tag)
    )
    return StatsView(rows, options)


def change_setting(settings: PdfSettings, name: str, value: object) -> PdfSettings:
    """Return ``settings`` with the field ``name`` set to ``value``, validated.

    ``fields`` takes the whole new ``frozenset`` of ``SheetField``.

    Raises:
        ValueError: ``name`` is no setting or the new settings are invalid; the
            message is meant for the user.

    """
    if name not in PdfSettings.model_fields:
        msg = f"Unknown PDF setting {name!r}. {_NOT_SAVED}"
        raise ValueError(msg)
    changed = settings.model_dump() | {name: value}
    try:
        return PdfSettings.model_validate(changed)
    except ValidationError as error:
        # The only check of the whole model (no field location) is min <= base.
        if all(not found["loc"] for found in error.errors()):
            msg = (
                f"The minimum font size ({changed['min_font_pt']:g} pt) must not be "
                f"larger than the base font size ({changed['base_font_pt']:g} pt). "
                f"{_NOT_SAVED}"
            )
        else:
            msg = f"This value is not valid. {_NOT_SAVED}"
        raise ValueError(msg) from error
