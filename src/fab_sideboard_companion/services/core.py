"""Services: startup, card data updates and settings (the shared base).

The package docstring (``services/__init__.py``) describes the whole door.
"""

import datetime as dt
import functools
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import (
    CardDatabase,
    CardDataError,
    CardDataMissingError,
    installed_version,
)
from fab_sideboard_companion.cards.legality import LegalityError
from fab_sideboard_companion.cards.overrides import load_default_overrides
from fab_sideboard_companion.changes import (
    card_update,
    matchup_inbox,
)
from fab_sideboard_companion.domain.hero_names import canonical_hero
from fab_sideboard_companion.pdf.settings import load_layout
from fab_sideboard_companion.services import review_db
from fab_sideboard_companion.services.fetch_runner import (
    FETCH_SCRIPT,
    FETCH_TIMEOUT,
    run_fetch,
)
from fab_sideboard_companion.services.options import AppOptions, parse_args
from fab_sideboard_companion.services.views import card_update_views, nickname_views
from fab_sideboard_companion.store import fabrary_inbox, repo, throwaway_db
from fab_sideboard_companion.store.db import (
    get_engine,
    get_session,
    resolve_db_path,
    upgrade_database,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Hashable

    from sqlalchemy import Engine
    from sqlmodel import Session

    from fab_sideboard_companion.domain.enums import (
        PitchDisplay,
    )
    from fab_sideboard_companion.domain.hero_names import HeroNicknames
    from fab_sideboard_companion.domain.pitch_warning import PitchWarningSettings
    from fab_sideboard_companion.pdf.settings import PdfSettings


CARD_DATA_ERRORS = (CardDataMissingError, CardDataError, LegalityError)
"""Why the card data can't be loaded (the app stops on these)."""

PDF_UNAVAILABLE_MESSAGE = (
    "The PDF can't be made: WeasyPrint couldn't load its Pango libraries. On "
    "Windows run `uv run scripts/setup_pango.py` once, then restart the app."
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
    """The options a front end set (``use_options``); ``None``: read ``sys.argv``."""

    options: AppOptions | None = None


_chosen = _Chosen()


def use_options(options: AppOptions) -> None:
    """Set this process's options (the API parses its own command line)."""
    _chosen.options = options


def app_options() -> AppOptions:
    """Return the options ``use_options`` set, else those of ``sys.argv``.

    ``sys.argv`` holds Streamlit's script args.

    Raises:
        UsageError: an unknown argument (the app shows it and stops).

    """
    if _chosen.options is not None:
        return _chosen.options
    return parse_args(sys.argv[1:])


def test_db_choice() -> review_db.Choice | None:
    """Return the throwaway database of ``--test-db`` or ``--review-db``, or ``None``.

    Made once per process (``store.throwaway_db`` and ``services.review_db``: their
    state survives Streamlit re-importing the app's modules). ``--review-db``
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

    Holds what ``st.cache_resource`` held, without Streamlit. Each cache has its
    own lock, so two browser sessions never upgrade or load at once (and one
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
def _upgraded(path: str) -> Path | None:
    return upgrade_database(path)


class _Announced:
    """The backups this process has announced (a toast once per process)."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.paths: set[str] = set()


@_process_cache()
def _announced() -> _Announced:
    return _Announced()


@_process_cache(maxsize=1)
def _card_database(version: str) -> CardDatabase:
    return CardDatabase.load(version, overrides=load_default_overrides())


def open_library() -> Path | None:
    """Bring the deck library to the newest schema, once per file and process.

    Returns the backup file when this upgrade kept one (for a one-time
    toast), else ``None``. A failure is not cached: the next run tries again.

    Raises:
        DatabaseUpgradeError: the upgrade failed (backup restored) or the
            file has the app's tables but no version.
        DatabaseTooNewError: the file was written by a newer app.

    """
    return _upgraded(str(db_path()))


def upgrade_notice() -> Path | None:
    """Return the backup of this process's upgrade the first time only.

    ``open_library``'s result is cached for the process, so every browser
    session (a refresh, a new tab) would see it: this hands it over once.
    """
    backup = open_library()
    if backup is None:
        return None
    announced = _announced()
    with announced.lock:
        if str(backup) in announced.paths:
            return None
        announced.paths.add(str(backup))
    return backup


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
            matchup_inbox.release_held(session, cards, repo.get_deck(session, deck_id))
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
    with _session() as session:
        card_update.dismiss_summary(session)
        session.commit()


class CardUpdateRunningError(RuntimeError):
    """A card data update is already running."""


_FETCHING = threading.Lock()


def update_card_data() -> card_update_views.FetchOutcome:
    """Run the fetch script for this app's deck library and say how it went.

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


def _fetch() -> card_update_views.FetchOutcome:
    before = installed_version()
    command = [sys.executable, str(FETCH_SCRIPT), "--db", str(db_path())]
    try:
        done = run_fetch(command)
    except subprocess.TimeoutExpired:
        reason = f"the download did not finish within {FETCH_TIMEOUT // 60} minutes"
    except OSError as error:
        reason = f"the fetch script could not be started: {error}"
    else:
        return card_update_views.fetch_outcome(
            done.returncode, done.stderr, before=before, after=installed_version()
        )
    return card_update_views.failed(reason, before=before, after=installed_version())


# --- Settings -----------------------------------------------------------------


def pitch_display() -> PitchDisplay:
    """Return the app-wide pitch display setting (stored in the database)."""
    with _session() as session:
        return repo.get_pitch_display(session)


def set_pitch_display(display: PitchDisplay) -> None:
    """Save the app-wide pitch display setting."""
    with _session() as session:
        repo.set_pitch_display(session, display)
        session.commit()


def pitch_warning() -> PitchWarningSettings:
    """Return the app-wide pitch warning settings (stored in the database)."""
    with _session() as session:
        return repo.get_pitch_warning(session)


def set_pitch_warning(settings: PitchWarningSettings) -> None:
    """Save the app-wide pitch warning settings."""
    with _session() as session:
        repo.set_pitch_warning(session, settings)
        session.commit()


def hero_nicknames() -> HeroNicknames:
    """Return the app-wide hero nicknames (stored in the database)."""
    with _session() as session:
        return repo.get_hero_nicknames(session)


def _hero_names() -> set[str]:
    """Return the canonical names of every hero of the card data."""
    return {
        canonical_hero(card.key.name)
        for card in _cards()
        if card.is_hero and not card.is_back_face
    }


def nicknames_view() -> nickname_views.NicknamesView:
    """Return the "Hero nicknames" page's rows and hero options."""
    return nickname_views.nicknames_view(hero_nicknames(), _hero_names())


def set_hero_nickname(hero: str, nickname: str) -> None:
    """Add or replace a hero's nickname.

    Raises:
        NicknameError: the nickname is refused (``HeroNicknames.with_nickname``).

    """
    heroes = _hero_names()
    with _session() as session:
        changed = repo.get_hero_nicknames(session).with_nickname(hero, nickname, heroes)
        repo.set_hero_nicknames(session, changed)
        session.commit()


def remove_hero_nickname(hero: str) -> None:
    """Remove a hero's nickname (it may have none)."""
    with _session() as session:
        changed = repo.get_hero_nicknames(session).without(hero)
        repo.set_hero_nicknames(session, changed)
        session.commit()


def show_unreleased() -> bool:
    """Return whether the Matchups tab lists unreleased heroes (app-wide, stored)."""
    with _session() as session:
        return repo.get_show_unreleased(session)


def set_show_unreleased(*, on: bool) -> None:
    """Save whether the Matchups tab lists unreleased heroes."""
    with _session() as session:
        repo.set_show_unreleased(session, on=on)
        session.commit()


def auto_archive() -> bool:
    """Return whether a card update archives illegal heroes itself (app-wide)."""
    with _session() as session:
        return repo.get_auto_archive(session)


def set_auto_archive(*, on: bool) -> None:
    """Save whether a card update archives illegal heroes itself."""
    with _session() as session:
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
    with _session() as session:
        repo.set_pdf_layout(session, settings.layout_json())
        session.commit()


def reset_pdf_settings() -> PdfSettings:
    """Forget the saved layout; return the defaults."""
    with _session() as session:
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
