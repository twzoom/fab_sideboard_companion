"""Services: PDF export."""

from typing import TYPE_CHECKING, NamedTuple

from fab_sideboard_companion.cards.database import (
    CardDatabase,
    UnknownCardError,
)
from fab_sideboard_companion.domain.decklist import DeckListError
from fab_sideboard_companion.domain.hero_names import HeroNamer
from fab_sideboard_companion.domain.tag_stats import add_stat, move_stat, remove_stat
from fab_sideboard_companion.engine.deck_resolution import LoadoutChoiceNeededError
from fab_sideboard_companion.fetch.pango import SetupError
from fab_sideboard_companion.paths import data_dir
from fab_sideboard_companion.pdf.render import PrintInfo, load_weasyprint, make_pdf
from fab_sideboard_companion.pdf.sheet import build_sheets
from fab_sideboard_companion.services import core
from fab_sideboard_companion.services.core import (
    PDF_UNAVAILABLE_MESSAGE,
    PdfUnavailableError,
    _cards,
    _id,
    _session,
    _write_session,
)
from fab_sideboard_companion.services.fetch_runner import PANGO_LOG
from fab_sideboard_companion.services.tags import _synced
from fab_sideboard_companion.services.views import export_views, matchup_views
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.resolution import (
    resolve_all,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlmodel import Session

    from fab_sideboard_companion.domain.enums import (
        Format,
    )
    from fab_sideboard_companion.pdf.settings import PdfSettings
    from fab_sideboard_companion.pdf.sheet import MatchupSheet
    from fab_sideboard_companion.store.models import Deck


# --- PDF export ---------------------------------------------------------------


class _Printed(NamedTuple):
    """The sheets that print, or the ``message`` why the deck can't be printed."""

    sheets: tuple[MatchupSheet, ...] = ()
    message: str | None = None
    stat_tags: tuple[str, ...] = ()
    """The statistic list the sheets were built from."""
    archived: int = 0
    """How many matchups were left out (archived)."""


def _hero_namer(session: Session, fmt: Format, cards: CardDatabase) -> HeroNamer:
    """Return today's labels for the heroes of ``fmt``, with the stored aliases."""
    return HeroNamer(cards.heroes(fmt), repo.get_hero_aliases(session), core.today())


def _printed(session: Session, deck: Deck, cards: CardDatabase) -> _Printed | None:
    """Return what prints now, resolved fresh.

    What prints is exactly ``build_sheets`` of ``resolve_all``: services never
    filter.

    A ``message`` for a default loadout that needs a choice; ``None`` when the
    decklist can't be read.
    """
    try:
        results = resolve_all(session, _id(deck.id), cards, today=core.today())
        stat_tags = plans.load_stat_tags(session, deck)
        sheets = build_sheets(
            results,
            deck_default=deck.turn_order_default,
            cards=cards,
            stat_tags=stat_tags,
            names=_hero_namer(session, deck.format, cards),
        )
        return _Printed(
            sheets, stat_tags=stat_tags, archived=len(results) - len(sheets)
        )
    except LoadoutChoiceNeededError:
        return _Printed(message=matchup_views.CHOICE_MESSAGE)
    except DeckListError, UnknownCardError, repo.NoDeckVersionError:
        return None


def export_view(deck_id: int) -> export_views.ExportView | None:
    """Return the export page's view: what would print.

    A default loadout that needs a choice gives a view with a ``message``.
    ``None`` when the decklist can't be read (like ``matchups_tab``).

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        name = deck.name
        found = _printed(session, deck, cards)
    if found is None:
        return None
    attention = sum(sheet.needs_attention for sheet in found.sheets)
    return export_views.ExportView(
        name,
        len(found.sheets),
        attention,
        found.message,
        archived=found.archived,
    )


def check_pdf_libraries() -> None:
    """Load WeasyPrint now, so the page can say before the click that it can't.

    Raises:
        PdfUnavailableError: WeasyPrint can't load its Pango libraries.

    """
    # Only the library load is guarded: other OSErrors are not about Pango.
    # Tests patch ``load_weasyprint`` and ``make_pdf`` in this module.
    try:
        load_weasyprint()
    except OSError as error:
        raise PdfUnavailableError(PDF_UNAVAILABLE_MESSAGE) from error


def install_pdf_support() -> core.PdfSupportOutcome:
    """Download the PDF libraries (Windows) and say whether they now load.

    Raises:
        core.CardUpdateRunningError: a download is still running (one at a time).

    """
    outcome = core.PdfSupportOutcome
    if not core.can_install_pdf_support():
        return outcome(installed=False, message=PDF_UNAVAILABLE_MESSAGE)
    with core.one_download("A download is already running."):
        try:
            core.run_pango_setup()
        except SetupError as error:
            message = f"The PDF libraries could not be installed: {error}. "
            return outcome(
                installed=False, message=f"{message}Details: {data_dir() / PANGO_LOG}"
            )
        except OSError as error:
            message = f"The PDF libraries could not be installed: {error}."
            return outcome(installed=False, message=message)
    try:
        check_pdf_libraries()
    except PdfUnavailableError:
        message = "The PDF libraries are installed. Restart the app to use them."
        return outcome(installed=False, message=message)
    return outcome(installed=True, message="")


def export_pdf(deck_id: int, settings: PdfSettings) -> export_views.ExportResult:
    """Resolve the deck's matchups afresh and return their PDF.

    Raises:
        ValueError: nothing prints, or the deck can't be printed now (the
            message is meant for the user).
        PdfUnavailableError: WeasyPrint can't load its Pango libraries.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        namer = _hero_namer(session, deck.format, cards)
        info = PrintInfo(deck.name, namer.label(deck.hero_name), core.today())
        found = _printed(session, deck, cards)
    if found is None:
        raise ValueError(export_views.UNREADABLE_MESSAGE)
    if found.message is not None:
        raise ValueError(found.message)
    if not found.sheets:
        raise ValueError(export_views.NOTHING_TO_PRINT)
    check_pdf_libraries()
    made = make_pdf(found.sheets, settings, info)
    return export_views.ExportResult(
        pdf=made.pdf,
        file_name=export_views.file_name(info.deck_name),
    )


def stats_view(deck_id: int) -> export_views.StatsView | None:
    """Return the export page's statistics section.

    ``None`` when the decklist can't be read.

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        try:
            tags = _synced(session, deck, cards)
        except DeckListError, UnknownCardError, repo.NoDeckVersionError:
            return None
        picked = plans.load_stat_tags(session, deck)
    return export_views.stats_view(picked, tags)


def _edit_stats(
    deck_id: int, change: Callable[[tuple[str, ...]], tuple[str, ...]]
) -> None:
    """Apply one change to the stored statistic list and save at once."""
    with _write_session() as session:
        deck = repo.get_deck(session, deck_id)
        changed = change(plans.load_stat_tags(session, deck))
        plans.save_stat_tags(session, deck, changed)
        session.commit()


def add_stat_tag(deck_id: int, tag: str) -> None:
    """Add ``tag`` at the bottom of the deck's statistic list; saved at once.

    Raises:
        ValueError: ``tag`` is already listed, blank, not offered or a role tag
            not in use; nothing is written.
        DeckNotFoundError: the deck was deleted.

    """
    _edit_stats(deck_id, lambda tags: add_stat(tags, tag))


def remove_stat_tag(deck_id: int, tag: str) -> None:
    """Take ``tag`` off the statistic list (no-op if absent); saved at once.

    Raises:
        DeckNotFoundError: the deck was deleted.

    """
    _edit_stats(deck_id, lambda tags: remove_stat(tags, tag))


def move_stat_tag(deck_id: int, tag: str, index: int) -> None:
    """Move ``tag`` to ``index`` of the statistic list; saved at once.

    Raises:
        ValueError, IndexError: ``tag`` is not listed or ``index`` is outside it.
        DeckNotFoundError: the deck was deleted.

    """
    _edit_stats(deck_id, lambda tags: move_stat(tags, tag, index))
