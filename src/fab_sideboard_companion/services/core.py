"""Services: startup, card data updates and settings (the shared base).

The package docstring (``services/__init__.py``) describes the whole door.
"""

import contextlib
import datetime as dt
import functools
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import (
    CardDatabase,
    CardDataError,
    CardDataMissingError,
    UnknownCardError,
    installed_version,
)
from fab_sideboard_companion.cards.legality import LegalityError
from fab_sideboard_companion.cards.overrides import load_default_overrides
from fab_sideboard_companion.changes import (
    card_update,
    matchup_inbox,
)
from fab_sideboard_companion.domain.decklist import DeckListError
from fab_sideboard_companion.domain.hero_names import canonical_hero
from fab_sideboard_companion.pdf.settings import load_layout
from fab_sideboard_companion.services import review_db
from fab_sideboard_companion.services.fetch_runner import (
    JobProgress,
    current_progress,
    run_fetch,
    run_pango_setup as _run_pango_setup,
)
from fab_sideboard_companion.services.options import AppOptions
from fab_sideboard_companion.services.views import alias_views, card_update_views
from fab_sideboard_companion.store import fabrary_inbox, repo, throwaway_db
from fab_sideboard_companion.store.db import (
    get_engine,
    get_session,
    open_library,
    resolve_db_path,
    write_session,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Hashable, Iterator

    from sqlalchemy import Engine
    from sqlmodel import Session

    from fab_sideboard_companion.domain.hero_names import HeroAliases
    from fab_sideboard_companion.domain.pitch_warning import PitchWarningSettings
    from fab_sideboard_companion.pdf.settings import PdfSettings


CARD_DATA_ERRORS = (CardDataMissingError, CardDataError, LegalityError)
"""Why the card data can't be loaded (the app stops on these)."""

DECK_UNREADABLE = (DeckListError, UnknownCardError, repo.NoDeckVersionError)
"""Why a stored decklist can't be read with the card data.

The one list every service catches; what it then answers is its own (nothing,
an empty list, a message).
"""

PDF_UNAVAILABLE_MESSAGE = (
    "The PDF can't be made: WeasyPrint couldn't load its Pango libraries. On "
    'Windows use "Install PDF support" on the Print page (or run `fab-sideboard '
    "setup-pdf`); on macOS run `brew install pango`. Then reload the page."
)


class PdfUnavailableError(RuntimeError):
    """WeasyPrint can't load its Pango libraries (``PDF_UNAVAILABLE_MESSAGE``)."""


@dataclass(frozen=True)
class Library:
    """The open deck library: the database engine and the card database."""

    engine: Engine
    cards: CardDatabase


# --- Startup ------------------------------------------------------------------


@dataclass
class _Chosen:
    """The options a front end set (``use_options``); ``None``: the defaults."""

    options: AppOptions | None = None


_chosen = _Chosen()


def use_options(options: AppOptions) -> None:
    """Set this process's options (the API parses its own command line)."""
    _chosen.options = options


def app_options() -> AppOptions:
    """Return the options ``use_options`` set, else none (the defaults)."""
    return _chosen.options or AppOptions()


def test_db_choice() -> review_db.Choice | None:
    """Return the throwaway database of ``--test-db`` or ``--review-db``, or ``None``.

    Made once per process (``store.throwaway_db`` and ``services.review_db``: their
    state survives a re-import of those modules). ``--review-db``
    is a copy of the owner's database or, with a note why, an empty test one.

    Raises:
        OSError: the temp folder can't be written.

    """
    options = app_options()
    if options.review_db:
        return review_db.review_choice(Path(__file__).resolve().parent)
    if options.test_db:
        return review_db.Choice(review_db.TEST, throwaway_db.database_file())
    return None


def test_db_path() -> Path | None:
    """Return the throwaway database file (see ``test_db_choice``), if any."""
    choice = test_db_choice()
    return None if choice is None else choice.path


def db_path() -> Path:
    """Return the deck library file this app uses.

    ``--test-db`` beats ``FAB_SIDEBOARD_DB`` and the default: its file is
    passed as the path argument of ``store.db.resolve_db_path``, which ranks
    argument > env var > default (the one place that decides).
    """
    return resolve_db_path(test_db_path())


class _ProcessCache[R]:
    """A function's results for this process, computed once per argument.

    Each cache has its
    own lock, so two browser sessions never open or load at once (and one
    cached call calling another can't deadlock). An exception is not cached:
    the next call tries again. ``maxsize`` keeps only the newest results.
    """

    def __init__(self, function: Callable[..., R], maxsize: int | None = None) -> None:
        self._function = functools.lru_cache(maxsize=maxsize)(function)
        self._lock = threading.Lock()

    def __call__(self, *args: Hashable) -> R:
        with self._lock:
            return self._function(*args)

    def clear(self) -> None:
        """Forget every result (tests; a new card data install needs none)."""
        with self._lock:
            self._function.cache_clear()


def _process_cache[R](
    maxsize: int | None = None,
) -> Callable[[Callable[..., R]], _ProcessCache[R]]:
    return lambda function: _ProcessCache(function, maxsize)


@_process_cache()
def _opened(path: str) -> None:
    open_library(path)


@_process_cache(maxsize=1)
def _card_database(version: str) -> CardDatabase:
    return CardDatabase.load(version, overrides=load_default_overrides())


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def library() -> Library:
    """Return the engine of the deck library and the card database.

    Raises:
        CardDataMissingError, CardDataError, LegalityError: the card
            data is missing or does not match its hash file, or the legality
            override file is malformed or doesn't fit it (``CARD_DATA_ERRORS``).

    """
    return Library(get_engine(db_path()), _card_database(installed_version()))


def load_card_data() -> None:
    """Load the card data now, so the app can stop on what is wrong with it.

    Raises:
        CardDataMissingError, CardDataError, LegalityError: see ``library``.

    """
    library()


def _session() -> Session:
    return get_session(library().engine)


def _write_session() -> contextlib.AbstractContextManager[Session]:
    """Return the session of an edit: parallel edits wait for each other."""
    return write_session(library().engine)


def _cards() -> CardDatabase:
    return library().cards


def card_data_version() -> str:
    """Return the card data's version (``CardDatabase.version``)."""
    return _cards().version or ""


# --- Card data updates --------------------------------------------------------


def load_old_card_data(version: str) -> CardDatabase:
    """Load an earlier card data version, to compare with (not cached)."""
    return CardDatabase.load(version, overrides=load_default_overrides())


def decks_need_card_data() -> bool:
    """Return whether a saved deck is not on the installed card data."""
    version = card_data_version()
    with _session() as session:
        return any(d.card_db_version != version for d in repo.list_decks(session))


def apply_card_data() -> None:
    """Move every deck to the installed card data (``changes.card_update``).

    Every run calls it: it is a cheap no-op when nothing differs, so never
    cached.
    """
    cards = _cards()
    with _session() as session:
        card_update.apply_card_data(
            session, cards, load_old=load_old_card_data, today=today()
        )
        session.commit()


def release_waiting() -> None:
    """Import the Fabrary matchups waiting for release (``matchup_inbox``).

    Every run calls it: a cheap no-op without stored matchups. A deck that
    can't release them yet (pending review, open loadout pick, other card
    data) keeps them; nothing is shown (they appear on the deck's page).
    """
    cards = _cards()
    with _session() as session:
        for deck_id in fabrary_inbox.waiting_deck_ids(session):
            matchup_inbox.release_held(
                session, cards, repo.get_deck(session, deck_id), today=today()
            )
        session.commit()


def pending_card_update() -> card_update_views.CardUpdateView | None:
    """Return the summary box of the update not yet dismissed, if any."""
    with _session() as session:
        summary = card_update.pending_summary(session)
    return None if summary is None else card_update_views.summary_view(summary)


def take_quiet_card_update() -> tuple[str, str, str] | None:
    """Forget a pending summary without newly flagged decks; return its toast lines.

    ``None`` when there is no summary or it names a flagged deck or an archived
    or restored matchup (it stays).
    """
    with _session() as session:
        summary = card_update.pending_summary(session)
        if summary is None or summary.flagged or summary.has_lifecycle:
            return None
        card_update.dismiss_summary(session)
        session.commit()
    return card_update_views.fading_lines(summary)


def dismiss_card_update() -> None:
    """Forget the pending update summary, for every session."""
    with _write_session() as session:
        card_update.dismiss_summary(session)
        session.commit()


class CardUpdateRunningError(RuntimeError):
    """A card data update is already running."""


_FETCHING = threading.Lock()


@contextlib.contextmanager
def one_download(busy: str) -> Iterator[None]:
    """Hold the one download lock; raise ``CardUpdateRunningError(busy)`` if taken."""
    if not _FETCHING.acquire(blocking=False):
        raise CardUpdateRunningError(busy)
    try:
        yield
    finally:
        _FETCHING.release()


def update_card_data() -> card_update_views.FetchOutcome:
    """Run the card data fetch for this app's deck library and say how it went.

    Raises:
        CardUpdateRunningError: another update is still running (one at a time).

    """
    if not _FETCHING.acquire(blocking=False):
        msg = "The card data is already being updated."
        raise CardUpdateRunningError(msg)
    try:
        return _fetch()
    finally:
        _FETCHING.release()


def _version_or_none() -> str:
    """Return the installed card data version, or ``""`` before the first download."""
    try:
        return installed_version()
    except CardDataMissingError:
        return ""


def _fetch() -> card_update_views.FetchOutcome:
    before = _version_or_none()
    command = ["--db", str(db_path())]
    try:
        done = run_fetch(command)
    except OSError as error:
        reason = f"the fetch could not be started: {error}"
    else:
        return card_update_views.fetch_outcome(
            done.returncode, done.stderr, before=before, after=_version_or_none()
        )
    return card_update_views.failed(reason, before=before, after=_version_or_none())


@dataclass(frozen=True, slots=True)
class PdfSupportOutcome:
    """How "Install PDF support" ended: whether PDFs can be made now, and why not."""

    installed: bool
    message: str


def run_pango_setup() -> None:
    """Install the Pango libraries (Windows); tests replace this name."""
    _run_pango_setup()


def can_install_pdf_support() -> bool:
    """Return whether this system installs the PDF libraries itself (Windows only)."""
    return sys.platform == "win32"


def card_data_progress() -> JobProgress | None:
    """Return what the running card data update reports, or ``None``."""
    return current_progress()


# --- Settings -----------------------------------------------------------------


def pitch_warning() -> PitchWarningSettings:
    """Return the app-wide pitch warning settings (stored in the database)."""
    with _session() as session:
        return repo.get_pitch_warning(session)


def set_pitch_warning(settings: PitchWarningSettings) -> None:
    """Save the app-wide pitch warning settings."""
    with _write_session() as session:
        repo.set_pitch_warning(session, settings)
        session.commit()


def hero_aliases() -> HeroAliases:
    """Return the app-wide hero aliases (stored in the database)."""
    with _session() as session:
        return repo.get_hero_aliases(session)


def _hero_names() -> set[str]:
    """Return the canonical names of every hero of the card data."""
    return {
        canonical_hero(card.key.name)
        for card in _cards()
        if card.is_hero and not card.is_back_face
    }


def aliases_view() -> alias_views.AliasesView:
    """Return the "Hero aliases" page's rows and hero options."""
    return alias_views.aliases_view(hero_aliases(), _hero_names())


def add_hero_alias(hero: str, alias: str) -> None:
    """Add an alias to a hero (one it has is left as it is).

    Raises:
        AliasError: the alias is refused (``HeroAliases.with_alias``).

    """
    heroes = _hero_names()
    with _write_session() as session:
        changed = repo.get_hero_aliases(session).with_alias(hero, alias, heroes)
        repo.set_hero_aliases(session, changed)
        session.commit()


def remove_hero_alias(hero: str, alias: str) -> None:
    """Remove a hero's alias (it may not have it); a selected one is unselected."""
    with _write_session() as session:
        changed = repo.get_hero_aliases(session).without_alias(hero, alias)
        repo.set_hero_aliases(session, changed)
        session.commit()


def select_hero_alias(hero: str, alias: str | None) -> None:
    """Select a hero's alias as its display name; ``None`` unselects it.

    Raises:
        AliasError: the hero does not have the alias.

    """
    with _write_session() as session:
        changed = repo.get_hero_aliases(session).with_selected(hero, alias)
        repo.set_hero_aliases(session, changed)
        session.commit()


def show_unreleased() -> bool:
    """Return whether the Matchups tab lists unreleased heroes (app-wide, stored)."""
    with _session() as session:
        return repo.get_show_unreleased(session)


def set_show_unreleased(*, on: bool) -> None:
    """Save whether the Matchups tab lists unreleased heroes."""
    with _write_session() as session:
        repo.set_show_unreleased(session, on=on)
        session.commit()


def auto_archive() -> bool:
    """Return whether a card update archives illegal heroes itself (app-wide)."""
    with _session() as session:
        return repo.get_auto_archive(session)


def set_auto_archive(*, on: bool) -> None:
    """Save whether a card update archives illegal heroes itself."""
    with _write_session() as session:
        repo.set_auto_archive(session, on=on)
        session.commit()


def _pdf_settings(session: Session) -> PdfSettings:
    return load_layout(repo.get_pdf_layout(session))


def pdf_settings() -> PdfSettings:
    """Return the saved PDF settings, the defaults when none is saved or invalid."""
    with _session() as session:
        return _pdf_settings(session)


def save_pdf_settings(settings: PdfSettings) -> None:
    """Save the layout of ``settings`` (every field)."""
    with _write_session() as session:
        repo.set_pdf_layout(session, settings.layout_json())
        session.commit()


def reset_pdf_settings() -> PdfSettings:
    """Forget the saved layout; return the defaults."""
    with _write_session() as session:
        repo.delete_pdf_layout(session)
        settings = _pdf_settings(session)
        session.commit()
    return settings


def _id(deck_id: int | None) -> int:
    if deck_id is None:
        msg = "A saved deck has no id"
        raise ValueError(msg)
    return deck_id


def today() -> dt.date:
    """Return the local system date (unreleased-card warnings compare with it)."""
    return dt.datetime.now().astimezone().date()
