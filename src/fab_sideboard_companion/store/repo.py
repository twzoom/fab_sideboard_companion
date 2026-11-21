"""Deck repository: create, find, list and delete decks, add and load versions.

Also the app-wide settings (``get_pitch_display`` / ``set_pitch_display``).

Every function takes the ``Session`` first and never commits: the caller owns
the transaction (``with get_session() as session: ...; session.commit()``), so
a sync can move a link, add a version and update the deck in one commit.
Functions that write flush, so ids are set on return. A failed flush leaves
the session needing ``session.rollback()``.

A ``Deck`` passed in must be loaded in the same session (``get_deck``):
keep deck ids across sessions and UI reruns, never ``Deck`` rows. A deck from
another session, or a detached one, raises ``ValueError`` before any change.
``get_session`` expires objects on commit: read a returned ``Deck``'s fields
before the session closes, or keep the session open while using it.
"""

import logging
import unicodedata
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import text
from sqlmodel import col, select

from fab_sideboard_companion.domain.deck_id import is_deck_id
from fab_sideboard_companion.domain.enums import PitchDisplay
from fab_sideboard_companion.store._session import (
    check_session,
    flushed_id,
    require_foreign_keys,
)
from fab_sideboard_companion.store.models import (
    AppSetting,
    Deck,
    DeckVersion,
    DeckVersionCard,
    decklist_from_rows,
    encode_choice,
    version_cards,
)

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.enums import Format, PdfSplitMode
    from fab_sideboard_companion.domain.loadout import LoadoutChoice


PITCH_DISPLAY_SETTING = "pitch_display"
"""``AppSetting.name`` of the pitch display (a ``PitchDisplay`` value)."""

_LOG = logging.getLogger(__name__)


def _now() -> datetime:
    """Return the current UTC time (the one clock the deck stamps use; tests patch it)."""
    return datetime.now(UTC)


def _touch(deck: Deck) -> None:
    """Stamp ``deck.modified_at`` (every writer of a deck calls this)."""
    deck.modified_at = _now()


def _check_fabrary_name(fabrary_name: str | None) -> None:
    if fabrary_name is not None and not fabrary_name.strip():
        msg = "fabrary_name must not be blank"
        raise ValueError(msg)


class DeckNotFoundError(LookupError):
    """No deck has the given id."""


class NoDeckVersionError(LookupError):
    """The deck has no stored version (``create_deck`` always adds one)."""


def _check_link(link: str) -> None:
    if not is_deck_id(link):
        msg = (
            f"{link!r} is not a Fabrary deck id: expected 26 upper-case letters "
            "and digits (e.g. 01ARZ3NDEKTSV4RRFFQ69G5FAV)"
        )
        raise ValueError(msg)


def create_deck(
    session: Session,
    *,
    name: str,
    deck_format: Format,
    decklist: DeckList,
    card_db_version: str,
) -> Deck:
    """Add a deck with ``decklist`` as its first version; return it, flushed.

    The hero comes from ``decklist.hero``; ``card_db_version`` is the version
    of the card data ``decklist`` was built with. The deck starts with the turn
    order default SECOND and no default loadout choice (set them on the
    returned deck), PDF split mode ``INFER``, and without a Fabrary link
    (``set_link`` sets it) or Fabrary name (``set_fabrary_name`` sets it).
    ``modified_at`` is stamped now.

    Raises:
        ValueError: ``card_db_version`` is blank.

    """
    if not card_db_version.strip():
        msg = "card_db_version must name the card data version"
        raise ValueError(msg)
    hero = decklist.hero
    deck = Deck(
        name=name,
        modified_at=_now(),
        format=deck_format,
        hero_name=hero.name,
        hero_pitch=hero.pitch.value,
        card_db_version=card_db_version,
    )
    session.add(deck)
    session.flush()
    add_version(session, deck, decklist)
    return deck


def get_deck(session: Session, deck_id: int) -> Deck:
    """Return the deck with ``deck_id``.

    Raises:
        DeckNotFoundError: no deck has that id.

    """
    deck = session.get(Deck, deck_id)
    if deck is None:
        msg = f"No saved deck has id {deck_id}"
        raise DeckNotFoundError(msg)
    return deck


def _sort_name(name: str) -> str:
    """Return ``name`` without accents (NFKD, combining marks dropped), casefolded."""
    decomposed = unicodedata.normalize("NFKD", name)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def list_decks(session: Session) -> list[Deck]:
    """Return every deck, by name ignoring accents and case, then name, then id."""
    decks = session.exec(select(Deck)).all()
    return sorted(decks, key=lambda deck: (_sort_name(deck.name), deck.name, deck.id))


def newest_deck_id(session: Session) -> int | None:
    """Return the highest deck id ever given; None or 0 when no deck was ever saved.

    A file built by the migrations has ``('deck', 0)`` in ``sqlite_sequence``
    before its first deck; one made with ``create_all`` (the test fixtures)
    has no row until then (None).

    Deck ids are ``AUTOINCREMENT``, so this reads SQLite's ``sqlite_sequence``:
    it counts deleted decks too and never goes down (migrations that recreate
    ``deck`` restore it), so a deck created and deleted between a new-deck
    stage and its confirm still makes it stale.
    """
    query = text("SELECT seq FROM sqlite_sequence WHERE name = :table")
    seq = session.connection().execute(query, {"table": "deck"}).scalar_one_or_none()
    return None if seq is None else int(seq)


def find_decks_by_link(session: Session, link: str) -> list[Deck]:
    """Return every deck with the Fabrary ``link``, newest ``modified_at`` first.

    Ties go to the highest id.

    Raises:
        ValueError: ``link`` is not a canonical deck id (``is_deck_id``).

    """
    _check_link(link)
    query = (
        select(Deck)
        .where(Deck.fabrary_link == link)
        .order_by(col(Deck.modified_at).desc(), col(Deck.id).desc())
    )
    return list(session.exec(query).all())


def find_deck_by_link(session: Session, link: str) -> Deck | None:
    """Return the first of ``find_decks_by_link``, None when no deck has the link.

    Raises:
        ValueError: ``link`` is not a canonical deck id (``is_deck_id``).

    """
    decks = find_decks_by_link(session, link)
    return decks[0] if decks else None


def set_link(session: Session, deck: Deck, link: str | None) -> Deck | None:
    """Give ``deck`` the Fabrary ``link`` (None clears its own); flush.

    Another deck holding the link has it cleared first, and that deck is
    returned (None when no other deck held it) so the caller can note it.
    The clear is flushed before the link is set: SQLite checks UNIQUE per
    statement, and one flush updating both decks fails when ``deck`` has the
    lower id.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or
            ``link`` is not a canonical deck id (``is_deck_id``).

    """
    check_session(session, deck)
    deck_id = flushed_id(deck)
    holder = None if link is None else find_deck_by_link(session, link)
    if holder is not None and holder.id == deck_id:
        return None
    if holder is not None:
        holder.fabrary_link = None
        _touch(holder)
        session.add(holder)
        session.flush()
    deck.fabrary_link = link
    _touch(deck)
    session.add(deck)
    session.flush()
    return holder


def set_hero(session: Session, deck: Deck, hero: CardKey) -> None:
    """Give ``deck`` the ``hero`` (a confirmed hero change); flush.

    Always follow it with ``add_version`` of the new hero's decklist in the
    same transaction (``add_version`` re-checks the hero; the hero key is not
    checked against card data here).

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet.

    """
    check_session(session, deck)
    flushed_id(deck)
    deck.hero_name = hero.name
    deck.hero_pitch = hero.pitch.value
    _touch(deck)
    session.add(deck)
    session.flush()


def update_deck(
    session: Session,
    deck: Deck,
    *,
    name: str | None = None,
    deck_format: Format | None = None,
    card_db_version: str | None = None,
) -> None:
    """Set the deck's name, format or card data version (None: unchanged); flush.

    Stamps ``modified_at``.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or
            ``name`` or ``card_db_version`` is blank.

    """
    check_session(session, deck)
    flushed_id(deck)
    for what, value in (("name", name), ("card_db_version", card_db_version)):
        if value is not None and not value.strip():
            msg = f"{what} must not be blank"
            raise ValueError(msg)
    if name is not None:
        deck.name = name
    if deck_format is not None:
        deck.format = deck_format
    if card_db_version is not None:
        deck.card_db_version = card_db_version
    _touch(deck)
    session.add(deck)
    session.flush()


def set_fabrary_name(session: Session, deck: Deck, fabrary_name: str | None) -> None:
    """Set the name Fabrary gave the deck (None clears it); flush.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or
            ``fabrary_name`` is blank (never stored as "").

    """
    check_session(session, deck)
    flushed_id(deck)
    _check_fabrary_name(fabrary_name)
    deck.fabrary_name = fabrary_name
    _touch(deck)
    session.add(deck)
    session.flush()


def set_pdf_split_mode(session: Session, deck: Deck, mode: PdfSplitMode) -> None:
    """Set how a PDF re-sync of ``deck`` treats the main/sideboard split; flush.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet.

    """
    check_session(session, deck)
    flushed_id(deck)
    deck.pdf_split_mode = mode
    _touch(deck)
    session.add(deck)
    session.flush()


def delete_deck(session: Session, deck: Deck) -> None:
    """Delete ``deck`` with everything stored for it; flush.

    The database cascades the delete (``ON DELETE CASCADE``) to the deck's
    versions and their cards, and to every later per-deck table. Its id is
    never given again (``AUTOINCREMENT``, with migrations keeping the
    sequence; see ``Deck``). Drop every reference to the deck
    and its versions after the call (ids kept by the UI included).

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or
            the connection does not enforce foreign keys (the cascade would
            not run; the app engine always does).

    """
    check_session(session, deck)
    flushed_id(deck)
    require_foreign_keys(session)
    session.delete(deck)
    session.flush()


def set_loadout_choice(
    session: Session, deck: Deck, choice: LoadoutChoice | None
) -> None:
    """Store ``choice`` as the deck's default loadout choice (None clears); flush.

    The choice is not checked against the deck's equipment (``derive_default``
    drops what is stale).

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet.

    """
    check_session(session, deck)
    flushed_id(deck)
    deck.default_loadout_choice = encode_choice(choice)
    _touch(deck)
    session.add(deck)
    session.flush()


def add_version(session: Session, deck: Deck, decklist: DeckList) -> DeckVersion:
    """Store ``decklist`` as the deck's newest version; return it, flushed.

    Versions store cards only: the deck must already have ``decklist``'s hero
    (``set_hero`` first for a confirmed hero change).

    Raises:
        ValueError: the deck is not loaded in ``session`` or not saved yet, or
            its hero differs from ``decklist.hero``.

    """
    check_session(session, deck)
    deck_id = flushed_id(deck)
    if decklist.hero != deck.hero_key:
        msg = (
            f"The decklist's hero {decklist.hero.name!r} is not deck "
            f"{deck_id}'s hero {deck.hero_name!r}; update the deck's hero first"
        )
        raise ValueError(msg)
    version = DeckVersion(deck_id=deck_id)
    _touch(deck)
    session.add(deck)
    session.add(version)
    session.flush()
    version_id = flushed_id(version)
    rows = version_cards(decklist)
    for row in rows:
        row.version_id = version_id
    session.add_all(rows)
    session.flush()
    return version


def latest_version_id(session: Session, deck: Deck) -> int:
    """Return the id of the deck's newest version (the highest version id).

    Raises:
        ValueError: ``deck`` is not loaded in ``session``.
        NoDeckVersionError: the deck has no version.

    """
    check_session(session, deck)
    query = (
        select(DeckVersion.id)
        .where(DeckVersion.deck_id == deck.id)
        .order_by(col(DeckVersion.id).desc())
        .limit(1)
    )
    version_id = session.exec(query).first()
    if version_id is None:
        msg = f"Deck {deck.id} ({deck.name!r}) has no saved version"
        raise NoDeckVersionError(msg)
    return version_id


def latest_version(session: Session, deck: Deck, card_db: CardDatabase) -> DeckList:
    """Return the deck's newest version (highest version id) as a ``DeckList``.

    The newest version is the last approved state (only a confirmed sync adds
    one). It is rebuilt with the deck's hero and validated against
    ``card_db``.

    Raises:
        ValueError: ``deck`` is not loaded in ``session``.
        NoDeckVersionError: the deck has no version.
        DeckListError: a stored card no longer fits its zone in ``card_db``.
        UnknownCardError: a stored card is missing from ``card_db``.

    """
    version_id = latest_version_id(session, deck)
    rows = session.exec(
        select(DeckVersionCard).where(DeckVersionCard.version_id == version_id)
    ).all()
    return decklist_from_rows(deck.hero_key, rows, card_db)


# --- App settings -------------------------------------------------------------


def _setting(session: Session, name: str) -> str | None:
    row = session.get(AppSetting, name)
    return None if row is None else row.value


def _set_setting(session: Session, name: str, value: str) -> None:
    row = session.get(AppSetting, name)
    if row is None:
        row = AppSetting(name=name, value=value)
    else:
        row.value = value
    session.add(row)
    session.flush()


def get_pitch_display(session: Session) -> PitchDisplay:
    """Return how the UI shows pitch; ``TEXT`` until the user picks another.

    A stored value this app does not know (written by a newer app, or edited
    by hand) is logged and read as ``TEXT``: it is a display choice only.
    """
    stored = _setting(session, PITCH_DISPLAY_SETTING)
    if stored is None:
        return PitchDisplay.TEXT
    try:
        return PitchDisplay(stored)
    except ValueError:
        _LOG.warning("Unknown pitch display setting %r, using text", stored)
        return PitchDisplay.TEXT


def set_pitch_display(session: Session, display: PitchDisplay) -> None:
    """Store how the UI shows pitch (app-wide); flush, never commit.

    Raises:
        TypeError: ``display`` is not a ``PitchDisplay``.

    """
    if not isinstance(display, PitchDisplay):
        msg = f"display must be a PitchDisplay, got {display!r}"
        raise TypeError(msg)
    _set_setting(session, PITCH_DISPLAY_SETTING, display.value)
