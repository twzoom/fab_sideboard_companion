"""Deck repository: create, find and list decks, add and load their versions.

Every function takes the ``Session`` first and never commits: the caller owns
the transaction (``with get_session() as session: ...; session.commit()``), so
a sync can move a link, add a version and update the deck in one commit.
Functions that write flush, so ids are set on return. A failed flush leaves
the session needing ``session.rollback()``.

``get_session`` expires objects on commit: read a returned ``Deck``'s fields
before the session closes, or keep the session open while using it.
"""

from typing import TYPE_CHECKING

from sqlalchemy import func
from sqlmodel import col, select

from fab_sideboard_companion.store.models import (
    Deck,
    DeckVersion,
    DeckVersionCard,
    decklist_from_rows,
    version_cards,
)

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.enums import Format


class DeckNotFoundError(LookupError):
    """No deck has the given id."""


class NoDeckVersionError(LookupError):
    """The deck has no stored version (``create_deck`` always adds one)."""


def create_deck(
    session: Session,
    *,
    name: str,
    deck_format: Format,
    decklist: DeckList,
    card_db_version: str,
) -> Deck:
    """Add a deck with ``decklist`` as its first version; return it, flushed.

    The hero comes from ``decklist.hero``. The deck starts without a Fabrary
    link (give it one with ``set_link``), with the turn order default SECOND
    and no default loadout choice; set those on the returned deck.
    """
    hero = decklist.hero
    deck = Deck(
        name=name,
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


def list_decks(session: Session) -> list[Deck]:
    """Return every deck, by name (ignoring ASCII case), then by id."""
    query = select(Deck).order_by(func.lower(Deck.name), col(Deck.id))
    return list(session.exec(query).all())


def find_deck_by_link(session: Session, link: str) -> Deck | None:
    """Return the deck holding the Fabrary ``link``, None when no deck does."""
    return session.exec(select(Deck).where(Deck.fabrary_link == link)).one_or_none()


def set_link(session: Session, deck: Deck, link: str | None) -> Deck | None:
    """Give ``deck`` the Fabrary ``link`` (None clears its own); flush.

    Another deck holding the link has it cleared first, and that deck is
    returned (None when no other deck held it) so the caller can note it.
    The clear is flushed before the link is set: SQLite checks UNIQUE per
    statement, and one flush updating both decks fails when ``deck`` has the
    lower id.

    Raises:
        ValueError: ``link`` is an empty or blank string.

    """
    if link is not None and not link.strip():
        msg = "A Fabrary link must be None or a non-blank deck id"
        raise ValueError(msg)
    holder = None if link is None else find_deck_by_link(session, link)
    if holder is deck:
        return None
    if holder is not None:
        holder.fabrary_link = None
        session.add(holder)
        session.flush()
    deck.fabrary_link = link
    session.add(deck)
    session.flush()
    return holder


def _flushed_id(row: Deck | DeckVersion) -> int:
    if row.id is None:
        msg = f"The {type(row).__name__} must be saved (flushed) first"
        raise ValueError(msg)
    return row.id


def add_version(session: Session, deck: Deck, decklist: DeckList) -> DeckVersion:
    """Store ``decklist`` as the deck's newest version; return it, flushed.

    Versions store cards only: the deck must already have ``decklist``'s hero
    (a confirmed hero change updates the deck first).

    Raises:
        ValueError: the deck is not flushed yet, or its hero differs from
            ``decklist.hero``.

    """
    deck_id = _flushed_id(deck)
    if decklist.hero != deck.hero_key:
        msg = (
            f"The decklist's hero {decklist.hero.name!r} is not deck "
            f"{deck_id}'s hero {deck.hero_name!r}; update the deck's hero first"
        )
        raise ValueError(msg)
    version = DeckVersion(deck_id=deck_id)
    session.add(version)
    session.flush()
    version_id = _flushed_id(version)
    rows = version_cards(decklist)
    for row in rows:
        row.version_id = version_id
    session.add_all(rows)
    session.flush()
    return version


def latest_version(session: Session, deck: Deck, card_db: CardDatabase) -> DeckList:
    """Return the deck's newest version (highest version id) as a ``DeckList``.

    The newest version is the last approved state (only a confirmed sync adds
    one). It is rebuilt with the deck's hero and validated against
    ``card_db``.

    Raises:
        NoDeckVersionError: the deck has no version.
        DeckListError: a stored card no longer fits its zone in ``card_db``.
        UnknownCardError: a stored card is missing from ``card_db``.

    """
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
    rows = session.exec(
        select(DeckVersionCard).where(DeckVersionCard.version_id == version_id)
    ).all()
    return decklist_from_rows(deck.hero_key, rows, card_db)
