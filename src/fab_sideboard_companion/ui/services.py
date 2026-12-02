"""The only door from the screens to the library: thin calls, one session each.

The database is upgraded once per file and process (``open_library``, held
by ``st.cache_resource``); the card database is held the same way and
the engine comes from ``get_engine``, which already keeps one per file
(``library``). Every call opens its own session and closes it
before returning; writers commit, and any error rolls back. Screens keep deck
ids and the library's plain data (``ParsedExports``, ``DeckChoice``,
``StagedSync``) across reruns, never ``Deck`` rows.

Errors are the library's: ``ImportFailedError``, ``SyncError`` /
``StaleSyncError``, ``DeckNotFoundError``, ``DatabaseUpgradeError`` (incl.
``UnversionedDatabaseError``), ``DatabaseTooNewError`` and the card data
errors in ``CARD_DATA_ERRORS``; the PDF export adds ``PdfUnavailableError``.
"""

import datetime as dt
import subprocess
import sys
import threading
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, NamedTuple

import streamlit as st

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
    matchup_import,
    review,
    sync_stage,
    sync_target,
)
from fab_sideboard_companion.changes.diff import diff
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList, DeckListError
from fab_sideboard_companion.domain.hero_names import HeroNamer, canonical_hero
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.rules import Rule, RulePair, new_rule_id
from fab_sideboard_companion.domain.tag_stats import add_stat, move_stat, remove_stat
from fab_sideboard_companion.domain.tags import opponent_tag_name, role_tag_name
from fab_sideboard_companion.engine.deck_resolution import LoadoutChoiceNeededError
from fab_sideboard_companion.engine.tags import inferred_tags
from fab_sideboard_companion.formats.rules import rules_for
from fab_sideboard_companion.importers import ImportFailedError
from fab_sideboard_companion.importers import parse_inputs as parse_export_inputs
from fab_sideboard_companion.pdf.render import PrintInfo, fit_pdf, load_weasyprint
from fab_sideboard_companion.pdf.settings import load_layout
from fab_sideboard_companion.pdf.sheet import build_sheets, left_out
from fab_sideboard_companion.store import plans, repo, throwaway_db
from fab_sideboard_companion.store.db import (
    get_engine,
    get_session,
    resolve_db_path,
    upgrade_database,
)
from fab_sideboard_companion.store.models import decode_choice
from fab_sideboard_companion.store.resolution import (
    current_tags,
    deck_checks,
    not_started,
    resolve_all,
    resolve_matchup,
)
from fab_sideboard_companion.ui import (
    card_update_views,
    export_views,
    matchup_views,
    nickname_views,
    rule_views,
    tag_views,
    views,
)
from fab_sideboard_companion.ui.fetch_runner import (
    FETCH_SCRIPT,
    FETCH_TIMEOUT,
    run_fetch,
)
from fab_sideboard_companion.ui.models import (
    Confirmed,
    DeckSummary,
    DeckView,
    format_title,
)
from fab_sideboard_companion.ui.options import AppOptions, parse_args

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    from sqlalchemy import Engine
    from sqlmodel import Session

    from fab_sideboard_companion.changes.diff import DecklistDiff
    from fab_sideboard_companion.changes.matchup_import import (
        MatchupImportResult,
        StagedMatchupImport,
    )
    from fab_sideboard_companion.changes.sync_stage import StagedSync
    from fab_sideboard_companion.changes.sync_target import (
        DeckChoice,
        SyncTarget,
        TargetOption,
    )
    from fab_sideboard_companion.domain.enums import (
        Format,
        PdfSplitMode,
        PitchDisplay,
        TurnOrder,
    )
    from fab_sideboard_companion.domain.flags import Flag
    from fab_sideboard_companion.domain.hero_names import HeroNicknames
    from fab_sideboard_companion.domain.loadout import LoadoutChoice
    from fab_sideboard_companion.domain.pitch_warning import PitchWarningSettings
    from fab_sideboard_companion.domain.tags import DeckTags
    from fab_sideboard_companion.importers import ParsedExports
    from fab_sideboard_companion.pdf.settings import PdfSettings
    from fab_sideboard_companion.pdf.sheet import LeftOut, MatchupSheet
    from fab_sideboard_companion.store.models import Deck
    from fab_sideboard_companion.ui.models import (
        ChoiceNeeded,
        ConflictView,
        DroppedFile,
        EquipmentView,
        LoadoutAnswer,
        LoadoutView,
        MatchupImportView,
        Metric,
        ParsedSummary,
        SplitRow,
        WornState,
    )

MAX_UPLOAD_BYTES = 2 * 1024 * 1024
"""The import box's limit for a dropped file (owner decision: 2 MB)."""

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

TEST_DB_PREFIX = throwaway_db.PREFIX


def app_options() -> AppOptions:
    """Return the app's options from ``sys.argv`` (Streamlit's script args).

    Raises:
        UsageError: an unknown argument (the app shows it and stops).

    """
    return parse_args(sys.argv[1:])


def test_db_path() -> Path | None:
    """Return the test database file when the app runs with ``--test-db``.

    Made once per process (``store.throwaway_db``: its state survives
    Streamlit re-importing the app's modules after a source change).

    Raises:
        OSError: the temp folder can't be written.

    """
    return throwaway_db.database_file() if app_options().test_db else None


def db_path() -> Path:
    """Return the deck library file this app uses.

    ``--test-db`` beats ``FAB_SIDEBOARD_DB`` and the default: its file is
    passed as the path argument of ``store.db.resolve_db_path``, which ranks
    argument > env var > default (the one place that decides).
    """
    return resolve_db_path(test_db_path())


@st.cache_resource(show_spinner=False)
def _upgraded(path: str) -> Path | None:
    return upgrade_database(path)


class _Announced:
    """The backups this process has announced (a toast once per process)."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.paths: set[str] = set()


@st.cache_resource(show_spinner=False)
def _announced() -> _Announced:
    return _Announced()


@st.cache_resource(show_spinner="Loading the card data...", max_entries=1)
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


def _session() -> Session:
    return get_session(library().engine)


def _cards() -> CardDatabase:
    return library().cards


def card_data_version() -> str:
    """Return the card data's version (``CardDatabase.version``)."""
    return _cards().version or ""


# --- Card data updates (#80) --------------------------------------------------


def load_old_card_data(version: str) -> CardDatabase:
    """Load an earlier card data version, to compare with (not cached)."""
    return CardDatabase.load(version, overrides=load_default_overrides())


def decks_need_card_data() -> bool:
    """Return whether a saved deck is not on the installed card data."""
    version = card_data_version()
    with _session() as session:
        return any(d.card_db_version != version for d in repo.list_decks(session))


def apply_card_data() -> None:
    """Move every deck to the installed card data (``changes.card_update``)."""
    cards = _cards()
    with _session() as session:
        card_update.apply_card_data(
            session, cards, load_old=load_old_card_data, today=today()
        )
        session.commit()


def pending_card_update() -> card_update_views.CardUpdateView | None:
    """Return the summary box of the update not yet dismissed, if any."""
    with _session() as session:
        summary = card_update.pending_summary(session)
    return None if summary is None else card_update_views.summary_view(summary)


def take_quiet_card_update() -> str | None:
    """Forget a pending summary without newly flagged decks; return its toast.

    ``None`` when there is no summary or it names a flagged deck (it stays).
    """
    with _session() as session:
        summary = card_update.pending_summary(session)
        if summary is None or summary.flagged:
            return None
        card_update.dismiss_summary(session)
        session.commit()
    return card_update_views.fading_message(summary)


def dismiss_card_update() -> None:
    """Forget the pending update summary, for every session."""
    with _session() as session:
        card_update.dismiss_summary(session)
        session.commit()


def update_card_data() -> card_update_views.FetchOutcome:
    """Run the fetch script for this app's deck library and say how it went."""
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


def print_needs_attention() -> bool:
    """Return whether the PDF prints NEEDS ATTENTION (app-wide, stored)."""
    with _session() as session:
        return repo.get_print_needs_attention(session)


def set_print_needs_attention(*, on: bool) -> None:
    """Save whether the PDF prints NEEDS ATTENTION."""
    with _session() as session:
        repo.set_print_needs_attention(session, on=on)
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


def _pdf_settings(session: Session) -> PdfSettings:
    return load_layout(
        repo.get_pdf_layout(session),
        pitch_display=repo.get_pitch_display(session),
        needs_attention=repo.get_print_needs_attention(session),
    )


def pdf_settings() -> PdfSettings:
    """Return the PDF settings.

    The saved layout (the defaults when none is saved or it is invalid), with
    the app's pitch display and NEEDS ATTENTION switch.
    """
    with _session() as session:
        return _pdf_settings(session)


def save_pdf_settings(settings: PdfSettings) -> None:
    """Save the layout of ``settings``.

    The pitch display and NEEDS ATTENTION values are app settings: not saved.
    """
    with _session() as session:
        repo.set_pdf_layout(session, settings.layout_json())
        session.commit()


def reset_pdf_settings() -> PdfSettings:
    """Forget the saved layout; return the defaults.

    They carry the app's pitch display and NEEDS ATTENTION switch.
    """
    with _session() as session:
        repo.delete_pdf_layout(session)
        settings = _pdf_settings(session)
        session.commit()
    return settings


# --- Decks --------------------------------------------------------------------


def _id(deck_id: int | None) -> int:
    if deck_id is None:
        msg = "A saved deck has no id"
        raise ValueError(msg)
    return deck_id


def list_decks() -> list[DeckSummary]:
    """Return the saved decks, most recently modified first (``list_decks``)."""
    with _session() as session:
        return [
            DeckSummary(
                _id(deck.id),
                deck.name,
                deck.hero_name,
                deck.format,
                deck.modified_at,
                views.format_modified(deck.modified_at, now=_now()),
            )
            for deck in repo.list_decks(session)
        ]


def deck_view(deck_id: int) -> DeckView:
    """Return the open deck at its last approved version, with counts and flags.

    Deck checks: ``deck_flags``. Stored cards the card data can't read are left
    out and flagged; an unreadable hero or a deck without a version gives a view
    with ``problem``.

    Raises:
        DeckNotFoundError: no deck has ``deck_id`` (it was deleted).

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        base = DeckView(
            deck_id=deck_id,
            name=deck.name,
            hero=deck.hero_name,
            format=deck.format,
            link=deck.fabrary_link,
            fabrary_name=deck.fabrary_name,
            modified_at=deck.modified_at,
            modified=views.format_modified(deck.modified_at, now=_now()),
            turn_order=deck.turn_order_default.value,
            card_db_version=deck.card_db_version,
            split_mode=deck.pdf_split_mode,
        )
        try:
            stored = repo.load_latest(session, deck, cards)
        except (DeckListError, UnknownCardError, repo.NoDeckVersionError) as error:
            problem = (
                f"The last approved version of {deck.name} can't be read with the "
                f"card data {cards.version}: {error}"
            )
            return replace(base, problem=problem)
        decklist = stored.decklist
        choice = stored.loadout_choice(decode_choice(deck.default_loadout_choice))
    return replace(
        base,
        metrics=views.deck_counts(decklist),
        flags=deck_flags(stored, cards, base.format, choice),
        zones=views.zone_lists(decklist, cards),
        loadout=views.describe_loadout(decklist, cards, choice),
        equipment=views.equipment_view(
            decklist, cards, views.initial_worn(decklist, cards, choice)
        ),
    )


def today() -> dt.date:
    """Return the local system date (unreleased-card warnings compare with it)."""
    return dt.datetime.now().astimezone().date()


def deck_flags(
    stored: repo.StoredDeckList,
    cards: CardDatabase,
    deck_format: Format,
    choice: LoadoutChoice | None,
) -> tuple[Flag, ...]:
    """Return the deck checks (``resolution.deck_checks``) as of ``today()``.

    An overflowing loadout has no loadout warnings (the deck page shows it in
    the Default loadout section).
    """
    return deck_checks(stored, cards, deck_format, choice, today())


def set_pdf_split_mode(deck_id: int, mode: PdfSplitMode) -> None:
    """Save the deck's PDF split mode.

    Raises:
        DeckNotFoundError: the deck was deleted.

    """
    with _session() as session:
        repo.set_pdf_split_mode(session, repo.get_deck(session, deck_id), mode)
        session.commit()


def rename_deck(deck_id: int, name: str) -> str:
    """Give the deck its own ``name`` (stripped); return the stored name.

    Raises:
        ValueError: the name is blank.
        DeckNotFoundError: the deck was deleted.

    """
    stripped = name.strip()
    if not stripped:
        msg = "A deck name can't be blank."
        raise ValueError(msg)
    with _session() as session:
        repo.update_deck(session, repo.get_deck(session, deck_id), name=stripped)
        session.commit()
    return stripped


def option_label(option: TargetOption) -> str:
    """Return a saved-deck option of the target choice as the list shows it."""
    return views.option_label(option, now=_now())


def delete_deck(deck_id: int) -> str:
    """Delete the deck and everything stored for it; return its name.

    Raises:
        DeckNotFoundError: the deck was already deleted.

    """
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        name = deck.name
        repo.delete_deck(session, deck)
        session.commit()
    return name


# --- Tags (#19) ---------------------------------------------------------------


def tags_view(deck_id: int) -> tag_views.TagsView | None:
    """Return the Tags tab's view, or ``None`` when the decklist can't be read.

    Cards the card data can't read are not listed (``repo.load_latest``).

    Rankings come synced with the saved version (``current_tags``).

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        try:
            decklist = repo.load_latest(session, deck, cards).decklist
        except DeckListError, UnknownCardError, repo.NoDeckVersionError:
            return None
        tags = current_tags(session, deck, decklist, cards)
        inferred = {key: inferred_tags(cards.get(key)) for key in decklist.card_keys}
        rules = plans.list_rules(session, deck)
        deck_format = deck.format
    heroes = [card.key.name for card in cards.heroes(deck_format)]
    return tag_views.build(decklist, tags, inferred, rules, heroes)


def _synced(session: Session, deck: Deck, cards: CardDatabase) -> DeckTags:
    """Return the deck's tags with rankings synced to its saved version."""
    decklist = repo.load_latest(session, deck, cards).decklist
    return current_tags(session, deck, decklist, cards)


def _edit_tags(deck_id: int, change: Callable[[DeckTags], DeckTags]) -> None:
    """Apply one domain change to the synced tags and save at once.

    Rankings are synced again afterwards (a new or removed role tag changes
    them). Any error rolls back, so a refused edit writes nothing.
    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        decklist = repo.load_latest(session, deck, cards).decklist
        changed = change(current_tags(session, deck, decklist, cards))
        inferred = {key: inferred_tags(cards.get(key)) for key in decklist.card_keys}
        plans.save_tags(session, deck, changed.sync_rankings(inferred))
        session.commit()


def set_role_tags(deck_id: int, key: CardKey, names: Sequence[str]) -> None:
    """Give ``key`` exactly the role tags ``names``; saved at once.

    Raises:
        ValueError, TypeError: a name is refused (blank, ``core``, looks like
            an inferred tag); nothing is written.
        DeckNotFoundError: the deck was deleted.

    """

    def change(tags: DeckTags) -> DeckTags:
        wanted = {role_tag_name(name) for name in names}
        for old in sorted(tags.role_tags(key) - wanted):
            tags = tags.remove_role_tag(key, old)
        for new in sorted(wanted - tags.role_tags(key)):
            tags = tags.add_role_tag(key, new)
        return tags

    _edit_tags(deck_id, change)


def set_core(deck_id: int, key: CardKey, *, locked: bool) -> None:
    """Lock or unlock ``key`` (the ``core`` tag); saved at once.

    Raises:
        DeckNotFoundError: the deck was deleted.

    """
    _edit_tags(deck_id, lambda t: t.lock(key) if locked else t.unlock(key))


def move_ranked(deck_id: int, tag: str, key: CardKey, index: int) -> None:
    """Move ``key`` to ``index`` in the ranking of ``tag``; saved at once.

    Raises:
        ValueError, IndexError: ``key`` is not ranked or ``index`` is outside it.
        DeckNotFoundError: the deck was deleted.

    """
    _edit_tags(deck_id, lambda t: t.move(tag, key, index))


def _hero_keys(names: Sequence[str]) -> set[CardKey]:
    return {CardKey(name) for name in names}


def set_opponent_heroes(deck_id: int, tag: str, heroes: Sequence[str]) -> None:
    """Give opponent tag ``tag`` exactly the heroes ``heroes`` (names); saved at once.

    Removing the last hero drops the tag.

    Raises:
        ValueError: ``tag`` is blank.
        DeckNotFoundError: the deck was deleted.

    """

    def change(tags: DeckTags) -> DeckTags:
        name = opponent_tag_name(tag)
        wanted = _hero_keys(heroes)
        have = {h for h, n in tags.opponent if n == name}
        for hero in sorted(have - wanted):
            tags = tags.remove_opponent_tag(hero, name)
        for hero in sorted(wanted - have):
            tags = tags.add_opponent_tag(hero, name)
        return tags

    _edit_tags(deck_id, change)


def add_opponent_tag(deck_id: int, name: str, heroes: Sequence[str]) -> str:
    """Give each hero in ``heroes`` the opponent tag ``name``; return the stored name.

    Raises:
        ValueError: ``name`` is blank or no hero is given ("Pick at least one hero.").
        DeckNotFoundError: the deck was deleted.

    """
    stored = opponent_tag_name(name)
    if not heroes:
        msg = "Pick at least one hero."
        raise ValueError(msg)

    def change(tags: DeckTags) -> DeckTags:
        for hero in sorted(_hero_keys(heroes)):
            tags = tags.add_opponent_tag(hero, stored)
        return tags

    _edit_tags(deck_id, change)
    return stored


def rename_opponent_tag(deck_id: int, old: str, new: str) -> str:
    """Rename an opponent tag on its heroes and in every rule condition.

    Raises:
        ValueError: ``old`` is not in use, ``new`` is in use or blank; nothing is
            written.
        DeckNotFoundError: the deck was deleted.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        plans.save_tags(session, deck, _synced(session, deck, cards))
        plans.rename_opponent_tag(session, deck, old, new)
        session.commit()
    return opponent_tag_name(new)


def rename_role_tag(deck_id: int, old: str, new: str) -> str:
    """Rename a role tag in tags, rankings and rules; return the stored name.

    Raises:
        ValueError: ``old`` is not a role tag in use, ``new`` is in use or
            invalid; nothing is written.
        DeckNotFoundError: the deck was deleted.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        plans.save_tags(session, deck, _synced(session, deck, cards))
        plans.rename_role_tag(session, deck, old, new)
        session.commit()
    return role_tag_name(new)


# --- General rules (#19) ------------------------------------------------------


class DeleteImpact(NamedTuple):
    """What deleting a rule takes along."""

    matchups: tuple[str, ...]
    """Heroes of the matchups where the rule is switched off."""
    pairs: int
    """Acknowledged stacking pairs that name the rule."""


def _deck_rule(session: Session, deck: Deck, rule_id: str) -> Rule:
    for rule in plans.list_rules(session, deck):
        if rule.id == rule_id:
            return rule
    msg = f"The deck has no rule {rule_id!r}"
    raise plans.RuleNotFoundError(msg)


def rules_tab(deck_id: int) -> list[rule_views.RuleRowView]:
    """Return the deck's general rules as list rows (in rule order).

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        tags = plans.load_tags(session, deck)
        rules = plans.list_rules(session, deck)
        matchup_heroes = {m.hero for m in plans.list_matchups(session, deck)}
        heroes = cards.heroes(deck.format)
    return rule_views.rule_rows(rules, tags, heroes, matchup_heroes)


def matched_heroes(deck_id: int, draft: rule_views.RuleDraft) -> tuple[str, ...]:
    """Return the legal heroes the draft's condition matches (for its caption).

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        tags = plans.load_tags(session, deck)
        heroes = cards.heroes(deck.format)
    return rule_views.matched_heroes(draft, tags, heroes)


def get_rule(deck_id: int, rule_id: str) -> Rule:
    """Return a rule of the deck.

    Raises:
        RuleNotFoundError: the deck has no such rule.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    with _session() as session:
        return _deck_rule(session, repo.get_deck(session, deck_id), rule_id)


def editor_options(deck_id: int, rule_id: str | None) -> rule_views.EditorOptions:
    """Return the editor's choice lists from the deck's saved version.

    ``rule_id`` is the rule being edited (its cards and tags stay selectable).

    Raises:
        RuleNotFoundError: the deck has no such rule.
        DeckNotFoundError, DeckListError, UnknownCardError: as ``tags_view``.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        decklist = repo.load_latest(session, deck, cards).decklist
        tags = current_tags(session, deck, decklist, cards)
        rule = None if rule_id is None else _deck_rule(session, deck, rule_id)
    return rule_views.editor_options(decklist, cards, tags, rule)


def save_rule(
    deck_id: int,
    draft: rule_views.RuleDraft,
    rule_id: str | None,
    *,
    hero: str | None = None,
) -> tuple[str, ...]:
    """Save the draft as a new rule (last) or as an edit of ``rule_id``.

    Without ``hero`` it is a general rule, with one that hero's rule. A new
    rule gets a fresh id and goes after every other rule of its scope; an edit
    keeps the id, scope and priority and must be in the same scope. Returns the
    messages that stopped it (empty on success); nothing is written then.

    Raises:
        RuleNotFoundError: ``rule_id`` is not a rule of the deck.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    key = None if hero is None else CardKey(hero)
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        if rule_id is None:
            built = rule_views.build_rule(
                draft, rule_id=new_rule_id(), priority=0, hero=key
            )
            if isinstance(built, tuple):
                return built
            plans.add_rule_last(session, deck, built)
        else:
            old = _deck_rule(session, deck, rule_id)
            if old.hero != key:
                if old.hero is not None and key is None:
                    return ("Hero-specific rules are edited on the matchup page.",)
                return ("This rule belongs to another scope.",)
            built = rule_views.build_rule(
                draft, rule_id=old.id, priority=old.priority, hero=key
            )
            if isinstance(built, tuple):
                return built
            plans.save_rule(session, deck, built)
        session.commit()
    return ()


def move_rule(
    deck_id: int, rule_id: str, step: int, *, hero: str | None = None
) -> None:
    """Move rule ``rule_id`` by ``step`` places (-1 up, 1 down) in its scope.

    The scope is the general rules, or the rules of ``hero``. Every rule of the
    scope gets a new priority (0, 1, 2, ...); a move past either end changes
    nothing.

    Raises:
        RuleNotFoundError: ``rule_id`` is not a rule of that scope in the deck.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    key = None if hero is None else CardKey(hero)
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        ids = [r.id for r in plans.list_rules(session, deck) if r.hero == key]
        if rule_id not in ids:
            scope = "general" if hero is None else f"{hero}"
            msg = f"The deck has no {scope} rule {rule_id!r}"
            raise plans.RuleNotFoundError(msg)
        index = ids.index(rule_id)
        target = index + step
        if not 0 <= target < len(ids):
            return
        ids[index], ids[target] = ids[target], ids[index]
        plans.reorder_rules(session, deck, ids)
        session.commit()


def rule_delete_impact(deck_id: int, rule_id: str) -> DeleteImpact:
    """Return what deleting ``rule_id`` removes besides the rule itself.

    Raises:
        RuleNotFoundError: the deck has no such rule.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        _deck_rule(session, deck, rule_id)
        off = [
            m.hero.name
            for m in plans.list_matchups(session, deck)
            if rule_id in m.disabled_rule_ids
        ]
        pairs = [
            p
            for p in plans.load_pair_acks(session, deck)
            if rule_id in {p.first, p.second}
        ]
    return DeleteImpact(tuple(off), len(pairs))


def delete_rule(deck_id: int, rule_id: str) -> None:
    """Delete the rule (and its disabled-set and pair rows).

    Raises:
        RuleNotFoundError: the deck has no such rule.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    with _session() as session:
        plans.delete_rule(session, repo.get_deck(session, deck_id), rule_id)
        session.commit()


# --- Matchups (#20) -----------------------------------------------------------


def matchup_rules(deck_id: int, hero: str) -> matchup_views.MatchupRulesView:
    """Return the matchup page's rules section for ``hero``.

    A ``hero`` gone from the card data still lists its own rules; general rules
    are then matched by its opponent tags only.

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.
        MatchupNotFoundError: the deck has no matchup against ``hero``.

    """
    cards = _cards()
    key = CardKey(hero)
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        matchup = plans.get_matchup(session, deck, key)
        if matchup is None:
            msg = f"Deck {deck_id} has no matchup against {hero!r}"
            raise plans.MatchupNotFoundError(msg)
        rules = plans.list_rules(session, deck)
        tags = plans.load_tags(session, deck)
    try:
        hero_card = cards.get(key)
    except UnknownCardError:
        hero_card = None
    return matchup_views.rule_rows(matchup, rules, tags, hero_card)


@dataclass(frozen=True)
class MatchupDeleteImpact:
    """What deleting a matchup takes along besides the matchup itself."""

    hero_rules: int
    """Rules scoped to the hero; they are deleted with the matchup."""
    pairs: int
    """Acknowledged stacking pairs that name one of those rules."""
    unreleased: bool = False
    """The hero is not released yet: it goes back to Unreleased, not Not started."""


def set_turn_order_default(deck_id: int, order: TurnOrder) -> None:
    """Save the deck's turn-order default.

    Raises:
        DeckNotFoundError: the deck was deleted.

    """
    with _session() as session:
        repo.set_turn_order_default(session, repo.get_deck(session, deck_id), order)
        session.commit()


def create_matchup(deck_id: int, hero: str) -> None:
    """Create an empty matchup against ``hero``.

    Raises:
        ValueError: ``hero`` is not a hero without a matchup that is legal in
            the deck's format.
        DeckNotFoundError: the deck was deleted.

    """
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        key = CardKey(hero)
        if key not in {c.key for c in not_started(session, deck_id, _cards())}:
            msg = f"{hero} is not a hero that can get a new matchup in this deck"
            raise ValueError(msg)
        plans.create_matchup(session, deck, Matchup(hero=key))
        session.commit()


def _edit_matchup(deck_id: int, hero: str, **changes: object) -> None:
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        key = CardKey(hero)
        matchup = plans.get_matchup(session, deck, key)
        if matchup is None:
            msg = f"Deck {deck_id} has no matchup against {hero!r}"
            raise plans.MatchupNotFoundError(msg)
        plans.save_matchup(session, deck, matchup.replace(**changes))
        session.commit()


def set_matchup_turn_order(deck_id: int, hero: str, order: TurnOrder | None) -> None:
    """Save the matchup's turn order (``None``: the deck default applies).

    Raises:
        MatchupNotFoundError: the deck has no matchup against ``hero``.

    """
    _edit_matchup(deck_id, hero, turn_order=order)


def set_note(deck_id: int, hero: str, text: str) -> None:
    """Save the note exactly as typed.

    Raises:
        MatchupNotFoundError: the deck has no matchup against ``hero``.

    """
    _edit_matchup(deck_id, hero, note=text)


def set_fat_deck(deck_id: int, hero: str, *, fat: bool) -> None:
    """Save the fat-deck marker.

    Raises:
        ValueError: ``fat`` on a Silver Age deck.
        DeckNotFoundError: the deck was deleted.
        MatchupNotFoundError: the deck has no matchup against ``hero``.

    """
    if fat and not rules_for(deck_format(deck_id)).allows_fat_deck:
        msg = "Silver Age has no fat-deck matchups."
        raise ValueError(msg)
    _edit_matchup(deck_id, hero, fat_deck=fat)


def _change_set(
    deck_id: int,
    hero: str,
    field: str,
    change: Callable[[frozenset[str]], frozenset[str]],
    rule_id: str | None = None,
) -> None:
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        if rule_id is not None:
            _deck_rule(session, deck, rule_id)
        matchup = plans.get_matchup(session, deck, CardKey(hero))
        if matchup is None:
            msg = f"Deck {deck_id} has no matchup against {hero!r}"
            raise plans.MatchupNotFoundError(msg)
        current: frozenset[str] = getattr(matchup, field)
        plans.save_matchup(session, deck, matchup.replace(**{field: change(current)}))
        session.commit()


def set_rule_enabled(deck_id: int, hero: str, rule_id: str, *, enabled: bool) -> None:
    """Switch a rule on or off in the matchup.

    Raises:
        RuleNotFoundError: the deck has no such rule.
        MatchupNotFoundError: the deck has no matchup against ``hero``.

    """
    _change_set(
        deck_id,
        hero,
        "disabled_rule_ids",
        lambda s: s - {rule_id} if enabled else s | {rule_id},
        rule_id,
    )


def acknowledge(deck_id: int, hero: str, fingerprint: str) -> None:
    """Acknowledge the warning with ``fingerprint`` in the matchup (idempotent).

    Raises:
        ValueError: ``fingerprint`` is malformed.
        MatchupNotFoundError: the deck has no matchup against ``hero``.

    """
    _change_set(deck_id, hero, "acknowledged_fingerprints", lambda s: s | {fingerprint})


def withdraw_acknowledgment(deck_id: int, hero: str, fingerprint: str) -> None:
    """Withdraw an acknowledgment from the matchup (idempotent).

    Raises:
        MatchupNotFoundError: the deck has no matchup against ``hero``.

    """
    _change_set(deck_id, hero, "acknowledged_fingerprints", lambda s: s - {fingerprint})


def acknowledge_pair(deck_id: int, first_rule_id: str, second_rule_id: str) -> None:
    """Acknowledge the stacking of two rules, deck-wide.

    Raises:
        ValueError: a rule id is not a rule of the deck, or both are equal.

    """
    pair = RulePair.of(first_rule_id, second_rule_id)
    with _session() as session:
        plans.acknowledge_pair(session, repo.get_deck(session, deck_id), pair)
        session.commit()


def withdraw_pair(deck_id: int, first_rule_id: str, second_rule_id: str) -> None:
    """Withdraw the acknowledgment of a stacking pair (no-op if absent)."""
    pair = RulePair.of(first_rule_id, second_rule_id)
    with _session() as session:
        plans.withdraw_pair(session, repo.get_deck(session, deck_id), pair)
        session.commit()


def _hero_rule_ids(session: Session, deck: Deck, key: CardKey) -> set[str]:
    return {r.id for r in plans.list_rules(session, deck) if r.hero == key}


def matchup_delete_impact(deck_id: int, hero: str) -> MatchupDeleteImpact:
    """Return how many hero rules and acknowledged pairs go with the matchup.

    ``unreleased`` is ``False`` for a hero gone from the card data.

    Raises:
        MatchupNotFoundError: the deck has no matchup against ``hero``.

    """
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        key = CardKey(hero)
        if plans.get_matchup(session, deck, key) is None:
            msg = f"Deck {deck_id} has no matchup against {hero!r}"
            raise plans.MatchupNotFoundError(msg)
        ids = _hero_rule_ids(session, deck, key)
        pairs = [
            p for p in plans.load_pair_acks(session, deck) if {p.first, p.second} & ids
        ]
    cards = _cards()
    unreleased = key in cards and not cards.get(key).released_by(today())
    return MatchupDeleteImpact(len(ids), len(pairs), unreleased)


def delete_matchup(deck_id: int, hero: str) -> str:
    """Delete the matchup and every rule scoped to ``hero``; return the hero name.

    Raises:
        MatchupNotFoundError: the deck has no matchup against ``hero``.

    """
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        key = CardKey(hero)
        ids = _hero_rule_ids(session, deck, key)
        plans.delete_matchup(session, deck, key)
        for rule_id in sorted(ids):
            plans.delete_rule(session, deck, rule_id)
        session.commit()
    return key.name


def matchups_tab(deck_id: int) -> matchup_views.MatchupsTabView | None:
    """Return the Matchups tab: rows, counts and the heroes without a matchup.

    Those are split into ``not_started`` (released by ``today()``) and
    ``unreleased``, which is empty when ``show_unreleased`` is off.

    A default loadout that needs a choice gives a view with a ``message`` and
    no rows. ``None`` when the decklist can't be read
    (like ``tags_view``). Resolves every matchup on every call.

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        default = deck.turn_order_default
        try:
            results = resolve_all(session, deck_id, cards, today=today())
        except LoadoutChoiceNeededError:
            return matchup_views.MatchupsTabView(message=matchup_views.CHOICE_MESSAGE)
        except DeckListError, UnknownCardError, repo.NoDeckVersionError:
            return None
        namer = _hero_namer(session, deck.format, cards)
        rows = tuple(
            sorted(
                (
                    matchup_views.list_row(
                        result, default, namer.label(result.matchup.hero.name)
                    )
                    for result in results
                ),
                key=lambda row: namer.sort_key(row.hero),
            )
        )
        released, unreleased = matchup_views.split_by_release(
            not_started(session, deck_id, cards), today(), namer
        )
        if not repo.get_show_unreleased(session):
            unreleased = ()
    return matchup_views.MatchupsTabView(rows, released, unreleased)


def matchup_page(deck_id: int, hero: str) -> matchup_views.MatchupPageView | None:
    """Return the matchup page's view, or ``None`` when it can't be resolved.

    A default loadout that needs a choice gives a view with a ``message``.
    ``None`` for an unreadable decklist.

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.
        MatchupNotFoundError: the deck has no matchup against ``hero``.

    """
    cards = _cards()
    key = CardKey(hero)
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        if plans.get_matchup(session, deck, key) is None:
            msg = f"Deck {deck_id} has no matchup against {hero!r}"
            raise plans.MatchupNotFoundError(msg)
        shown = _hero_namer(session, deck.format, cards).label(hero)
        title = f"{deck.name} vs. {shown}"
        full_name = hero if shown != hero else None
        default = deck.turn_order_default
        try:
            result = resolve_matchup(session, deck_id, key, cards, today=today())
        except LoadoutChoiceNeededError:
            return matchup_views.MatchupPageView(
                title,
                hero,
                shown,
                full_name,
                message=matchup_views.CHOICE_MESSAGE,
            )
        except DeckListError, UnknownCardError, repo.NoDeckVersionError:
            return None
        pair_acks = plans.load_pair_acks(session, deck)
        fat_deck_option = rules_for(deck.format).allows_fat_deck
    matchup = result.matchup
    return matchup_views.MatchupPageView(
        title=title,
        hero=hero,
        label=shown,
        full_name=full_name,
        status=result.status,
        reasons=matchup_views.status_reasons(result),
        turn_order=matchup.turn_order,
        deck_turn_default=default,
        note=matchup.note,
        fat_deck=matchup.fat_deck,
        fat_deck_option=fat_deck_option,
        fabrary_name=matchup.fabrary_name,
        result=matchup_views.result_view(result, cards, default),
        flags=matchup_views.flag_views(result, pair_acks),
    )


# --- PDF export ---------------------------------------------------------------


class _Printed(NamedTuple):
    """The sheets that print, or the ``message`` why the deck can't be printed."""

    sheets: tuple[MatchupSheet, ...] = ()
    message: str | None = None
    stat_tags: tuple[str, ...] = ()
    """The statistic list the sheets were built from."""
    left_out: tuple[LeftOut, ...] = ()
    """The matchups the sheets leave out, with the reason."""


def _hero_namer(session: Session, fmt: Format, cards: CardDatabase) -> HeroNamer:
    """Return today's labels for the heroes of ``fmt``, with the stored nicknames."""
    return HeroNamer(cards.heroes(fmt), repo.get_hero_nicknames(session), today())


def _printed(session: Session, deck: Deck, cards: CardDatabase) -> _Printed | None:
    """Return what prints now, resolved fresh.

    A ``message`` for a default loadout that needs a choice; ``None`` when the
    decklist can't be read.
    """
    try:
        results = resolve_all(session, _id(deck.id), cards, today=today())
        stat_tags = plans.load_stat_tags(session, deck)
        sheets = build_sheets(
            results,
            fmt=deck.format,
            deck_default=deck.turn_order_default,
            cards=cards,
            stat_tags=stat_tags,
            names=_hero_namer(session, deck.format, cards),
        )
        skipped = left_out(results, fmt=deck.format, cards=cards)
        return _Printed(sheets, stat_tags=stat_tags, left_out=skipped)
    except LoadoutChoiceNeededError:
        return _Printed(message=matchup_views.CHOICE_MESSAGE)
    except DeckListError, UnknownCardError, repo.NoDeckVersionError:
        return None


def export_view(deck_id: int) -> export_views.ExportView | None:
    """Return the export page's view: what would print and what is left off.

    A default loadout that needs a choice gives a view with a ``message``.
    ``None`` when the decklist can't be read (like ``matchups_tab``).

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        name, fmt = deck.name, deck.format
        found = _printed(session, deck, cards)
    if found is None:
        return None
    attention = sum(sheet.needs_attention for sheet in found.sheets)
    return export_views.ExportView(
        name,
        len(found.sheets),
        attention,
        found.message,
        left_out=found.left_out,
        format=fmt,
    )


def export_pdf(deck_id: int, settings: PdfSettings) -> export_views.ExportResult:
    """Resolve the deck's matchups afresh and return their fitted PDF.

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
        info = PrintInfo(deck.name, namer.label(deck.hero_name), today())
        found = _printed(session, deck, cards)
    if found is None:
        raise ValueError(export_views.UNREADABLE_MESSAGE)
    if found.message is not None:
        raise ValueError(found.message)
    if not found.sheets:
        raise ValueError(export_views.NOTHING_TO_PRINT)
    # Only the library load is guarded: other OSErrors are not about Pango.
    try:
        load_weasyprint()
    except OSError as error:
        raise PdfUnavailableError(PDF_UNAVAILABLE_MESSAGE) from error
    fitted = fit_pdf(found.sheets, settings, info)
    return export_views.ExportResult(
        pdf=fitted.pdf,
        page_count=fitted.page_count,
        font_pt=fitted.font_pt,
        file_name=export_views.file_name(info.deck_name),
        summary=export_views.summary(fitted, settings),
        stat_tags=found.stat_tags,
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
    with _session() as session:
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


# --- Import -------------------------------------------------------------------


def too_big(dropped: DroppedFile) -> str | None:
    """Return the 2 MB message for a dropped file over the limit, else ``None``."""
    if dropped.size <= MAX_UPLOAD_BYTES:
        return None
    size = f"{dropped.size / (1024 * 1024):.1f} MB"
    return (
        f"{dropped.name} is {size}; a dropped file can be at most 2 MB. Drop the "
        "decklist registration pdf from Fabrary, or remove this file to import the card list txt "
        "alone."
    )


def parse_inputs(text: str | None, dropped: DroppedFile | None) -> ParsedExports:
    """Read the pasted text and/or the dropped file (``parse_inputs``).

    Inputs are told apart by content (a PDF starts with ``%PDF-``), so a
    dropped ``.txt`` is the card list txt. A file over 2 MB is refused unread.

    Raises:
        ImportFailedError: with ``reason`` and ``problems``.

    """
    inputs: list[str | bytes] = [] if text is None else [text]
    if dropped is not None:
        message = too_big(dropped)
        if message is not None:
            raise ImportFailedError(message)
        inputs.append(dropped.data)
    return parse_export_inputs(_cards(), *inputs)


def parsed_summary(parsed: ParsedExports) -> ParsedSummary:
    """Return what the exports say (sources, name, hero, format, link)."""
    return views.parsed_summary(parsed, _cards())


def pick_target(
    parsed: ParsedExports, open_deck_id: int | None
) -> SyncTarget | DeckChoice:
    """Return where the export goes, or the user's choice (``pick_target``)."""
    with _session() as session:
        return sync_target.pick_target(session, parsed, open_deck_id)


def stage_sync(
    parsed: ParsedExports,
    target: SyncTarget,
    split_mode: PdfSplitMode | None = None,
    *,
    fmt: Format | None = None,
) -> StagedSync:
    """Stage the sync for the review; nothing is saved (``stage_sync``).

    ``split_mode`` is the review's PDF split mode choice (saved on confirm);
    ``fmt`` is the user's pick where a new deck's format is open.

    Raises:
        ImportFailedError: building the deck failed.
        StaleSyncError: the target deck no longer exists.
        FormatNeededError: a new deck's format is open and ``fmt`` is not given.
        SyncError: another hero, or the last version no longer fits the card data.

    """
    with _session() as session:
        return sync_stage.stage_sync(
            session, _cards(), parsed, target, split_mode=split_mode, fmt=fmt
        )


def confirm_sync(
    staged: StagedSync,
    decklist: DeckList | None = None,
    loadout_choice: LoadoutChoice | None = None,
) -> Confirmed:
    """Save the staged sync at once (``apply_now``, then commit).

    Until the review screen exists (#30) every sync is applied with all causes
    followed, and logged; no pending review is made.
    ``decklist`` is the split editor's correction (``None``: unchanged);
    ``loadout_choice`` the picker's answer (``None``: keep the saved one).

    Raises:
        StaleSyncError: the deck or the store moved since the stage.
        SyncError: a bad correction or a missing loadout choice.

    """
    with _session() as session:
        result = review.apply_now(
            session,
            _cards(),
            staged,
            review.Answers(decklist, loadout_choice),
            today=today(),
        )
        name = repo.get_deck(session, result.deck_id).name
        session.commit()
    return Confirmed(result.deck_id, name, staged.is_new, result.version_added)


# --- Matchup import (#18) -------------------------------------------------------


def deck_name(deck_id: int) -> str:
    """Return the deck's own name.

    Raises:
        DeckNotFoundError: no such deck.

    """
    with _session() as session:
        return repo.get_deck(session, deck_id).name


def stage_matchup_import(deck_id: int, parsed: ParsedExports) -> StagedMatchupImport:
    """Stage importing the PDF's matchups into the deck (``stage_matchup_import``).

    Raises:
        MatchupImportError: no PDF, another hero, a line that can't be used,
            a missing deck.
        LoadoutChoiceNeededError: the deck's default loadout needs a choice.

    """
    with _session() as session:
        return matchup_import.stage_matchup_import(session, _cards(), deck_id, parsed)


def confirm_matchup_import(
    staged: StagedMatchupImport,
    hero_answers: Mapping[int, Sequence[CardKey]],
    loadout_answers: Mapping[int, LoadoutChoice],
) -> MatchupImportResult:
    """Write the staged matchups and rules (``confirm_matchup_import``, then commit).

    Raises:
        StaleMatchupImportError: the deck or the card data moved since the stage.
        MatchupImportError: an answer the service refuses.

    """
    with _session() as session:
        result = matchup_import.confirm_matchup_import(
            session,
            _cards(),
            staged,
            hero_answers=hero_answers,
            loadout_answers=loadout_answers,
        )
        session.commit()
    return result


def matchup_import_view(
    staged: StagedMatchupImport,
    hero_picks: Mapping[int, Sequence[CardKey]],
    loadout_picks: Mapping[int, Mapping[str, CardKey]],
) -> MatchupImportView:
    """Return the import screen's state (``views.matchup_import_view``).

    Raises:
        DeckNotFoundError: the deck was deleted.

    """
    with _session() as session:
        hero = repo.get_deck(session, staged.deck_id).hero_key
    return views.matchup_import_view(staged, hero_picks, loadout_picks, _cards(), hero)


def deck_format(deck_id: int) -> Format:
    """Return the deck's format.

    Raises:
        DeckNotFoundError: no such deck.

    """
    with _session() as session:
        return repo.get_deck(session, deck_id).format


# --- Review -------------------------------------------------------------------


def review_diff(staged: StagedSync, decklist: DeckList) -> DecklistDiff:
    """Return the diff of ``decklist`` against the last approved version.

    A new deck compares with an empty decklist, so every card is "added".
    """
    previous = staged.previous or DeckList(decklist.hero, _cards())
    return diff(previous, decklist)


def export_diff(decklist: DeckList) -> DecklistDiff:
    """Return ``decklist`` against an empty one: every card of the export, "added"."""
    return diff(DeckList(decklist.hero, _cards()), decklist)


def is_unchanged(staged: StagedSync, decklist: DeckList) -> bool:
    """Return whether the review has nothing to show: "No changes"."""
    return staged.is_empty and decklist == staged.decklist


def deck_counts(decklist: DeckList) -> tuple[Metric, Metric, Metric]:
    """Return Decklist, Main Cards and Sideboard Cards (``views.deck_counts``)."""
    return views.deck_counts(decklist)


def count_line(decklist: DeckList) -> str:
    """Return the review's count line (the deck page's labels and captions)."""
    return views.count_line(decklist)


def split_rows(decklist: DeckList, staged: DeckList) -> list[SplitRow]:
    """Return one row per deck card, defaults from ``staged``."""
    return views.split_rows(decklist, staged)


def split_counts(decklist: DeckList) -> tuple[int, int]:
    """Return the deck cards' copies in ``(main, sideboard)``."""
    return views.split_counts(decklist)


def with_side_edits(decklist: DeckList, side: Mapping[CardKey, int]) -> DeckList:
    """Return ``decklist`` with the split editor's sideboard copies of deck cards."""
    return views.with_side_edits(decklist, _cards(), side)


def describe_loadout(
    decklist: DeckList, choice: LoadoutChoice | None
) -> LoadoutView | ChoiceNeeded:
    """Return the default loadout of ``decklist`` with ``choice``."""
    return views.describe_loadout(decklist, _cards(), choice)


def format_name(deck_format: Format) -> str:
    """Return the format as Fabrary writes it ("Classic Constructed")."""
    return format_title(deck_format)


def initial_worn(decklist: DeckList, kept_choice: LoadoutChoice | None) -> WornState:
    """Return what is worn at the start of the review (``views.initial_worn``)."""
    return views.initial_worn(decklist, _cards(), kept_choice)


def wear(state: WornState, key: CardKey, decklist: DeckList) -> WornState:
    """Return ``state`` with one more copy of ``key`` worn (``views.wear``)."""
    return views.wear(state, key, decklist, _cards())


def take_off(state: WornState, key: CardKey) -> WornState:
    """Return ``state`` with one copy of ``key`` taken off (``views.take_off``)."""
    return views.take_off(state, key)


def leave_empty(state: WornState, subject: str) -> WornState:
    """Return ``state`` with a pending group left empty (``views.leave_empty``)."""
    return views.leave_empty(state, subject)


def loadout_answer(
    base: DeckList, state: WornState, kept_choice: LoadoutChoice | None
) -> LoadoutAnswer:
    """Return the decklist and choice to confirm (``views.loadout_answer``)."""
    return views.loadout_answer(base, _cards(), state, kept_choice)


def equipment_view(decklist: DeckList, state: WornState) -> EquipmentView:
    """Return the Default loadout section for a worn state (``views.equipment_view``)."""
    return views.equipment_view(decklist, _cards(), state)


def unanswered(state: WornState) -> tuple[ConflictView, ...]:
    """Return the pending groups still to answer (``views.unanswered``)."""
    return views.unanswered(state)
