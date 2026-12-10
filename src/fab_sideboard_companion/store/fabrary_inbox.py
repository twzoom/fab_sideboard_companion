"""Fabrary matchups waiting to import, and the names skipped for good.

Same conventions as ``store/new_cards.py``: the ``Session`` comes first,
functions flush but never commit, and a ``deck`` must be loaded in that
session. The matchup JSON is opaque here (``changes/matchup_inbox.py`` owns
it). Rows keep their order (``id``) and a name may repeat: one PDF can hold
the same matchup name twice. Names are stored stripped. Nothing here stamps
``Deck.modified_at``.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import delete, update
from sqlmodel import col, select

from fab_sideboard_companion.store._session import check_session, flushed_id
from fab_sideboard_companion.store.models import FabraryMatchupRow, SkippedFabraryRow

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.store.models import Deck


@dataclass(frozen=True, slots=True)
class StoredEntry:
    """A stored Fabrary matchup: its name and JSON."""

    name: str
    matchup_json: str


def _deck_id(session: Session, deck: Deck) -> int:
    check_session(session, deck)
    return flushed_id(deck)


def put(
    session: Session, deck: Deck, entry: StoredEntry, *, held: bool = False
) -> None:
    """Append ``entry``, held for a pending review or waiting for release; flush."""
    session.add(
        FabraryMatchupRow(
            deck_id=_deck_id(session, deck),
            name=entry.name.strip(),
            matchup_json=entry.matchup_json,
            held=held,
        )
    )
    session.flush()


def list_entries(session: Session, deck: Deck) -> list[StoredEntry]:
    """Return the deck's entries, held or not, in storage order."""
    query = (
        select(FabraryMatchupRow)
        .where(FabraryMatchupRow.deck_id == _deck_id(session, deck))
        .order_by(col(FabraryMatchupRow.id))
    )
    return [
        StoredEntry(row.name, row.matchup_json) for row in session.exec(query).all()
    ]


def release(session: Session, deck: Deck) -> None:
    """Make the deck's held entries wait for release; flush.

    They are newer than the waiting ones: a waiting entry with the name of a
    held one is deleted.
    """
    deck_id = _deck_id(session, deck)
    mine = col(FabraryMatchupRow.deck_id) == deck_id
    held = col(FabraryMatchupRow.held).is_(True)
    names = select(FabraryMatchupRow.name).where(mine, held)
    session.exec(
        delete(FabraryMatchupRow).where(
            mine,
            col(FabraryMatchupRow.held).is_(False),
            col(FabraryMatchupRow.name).in_(names),
        )
    )
    session.exec(update(FabraryMatchupRow).where(mine, held).values(held=False))
    session.flush()


def drop_held(session: Session, deck: Deck) -> None:
    """Delete the deck's held entries (its review is gone); keep the waiting ones; flush."""
    session.exec(
        delete(FabraryMatchupRow).where(
            col(FabraryMatchupRow.deck_id) == _deck_id(session, deck),
            col(FabraryMatchupRow.held).is_(True),
        )
    )
    session.flush()


def drop_all(session: Session, deck: Deck) -> None:
    """Delete every entry of the deck (they were imported); flush."""
    session.exec(
        delete(FabraryMatchupRow).where(
            col(FabraryMatchupRow.deck_id) == _deck_id(session, deck)
        )
    )
    session.flush()


def waiting_deck_ids(session: Session) -> tuple[int, ...]:
    """Return the ids of the decks with entries, ascending."""
    rows = session.exec(select(FabraryMatchupRow.deck_id).distinct())
    return tuple(sorted(rows))


def skipped_names(session: Session, deck: Deck) -> frozenset[str]:
    """Return the names the user skipped for good (no new ones are added)."""
    rows = session.exec(
        select(SkippedFabraryRow.name).where(
            SkippedFabraryRow.deck_id == _deck_id(session, deck)
        )
    )
    return frozenset(rows)
