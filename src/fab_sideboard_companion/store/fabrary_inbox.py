"""Fabrary matchups waiting for an import or an answer, and skipped names.

Same conventions as ``store/new_cards.py``: the ``Session`` comes first,
functions flush but never commit, and a ``deck`` must be loaded in that
session. The matchup JSON is opaque here (``changes/matchup_import.py`` owns
it). Names are stored stripped and compared exactly. A held row never touches
the visible (unresolved) entry of the same name, so dropping the held rows of a
discarded review keeps the entry. Nothing here stamps ``Deck.modified_at``.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import delete
from sqlmodel import col, select

from fab_sideboard_companion.store._session import check_session, flushed_id
from fab_sideboard_companion.store.models import FabraryMatchupRow, SkippedFabraryRow

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.store.models import Deck


@dataclass(frozen=True, slots=True)
class StoredEntry:
    """A stored Fabrary matchup: its name, JSON and why it can't be drafted."""

    name: str
    matchup_json: str
    problem: str | None = None


def _deck_id(session: Session, deck: Deck) -> int:
    check_session(session, deck)
    return flushed_id(deck)


def _entries(session: Session, deck: Deck, *, held: bool) -> list[FabraryMatchupRow]:
    deck_id = _deck_id(session, deck)
    query = (
        select(FabraryMatchupRow)
        .where(FabraryMatchupRow.deck_id == deck_id, FabraryMatchupRow.held == held)
        .order_by(col(FabraryMatchupRow.id))
    )
    return list(session.exec(query).all())


def put(
    session: Session, deck: Deck, entry: StoredEntry, *, held: bool = False
) -> None:
    """Store ``entry`` (held or visible), replacing the same name's row; flush."""
    name = entry.name.strip()
    for row in _entries(session, deck, held=held):
        if row.name == name:
            row.matchup_json = entry.matchup_json
            row.problem = entry.problem
            session.add(row)
            session.flush()
            return
    session.add(
        FabraryMatchupRow(
            deck_id=_deck_id(session, deck),
            name=name,
            matchup_json=entry.matchup_json,
            held=held,
            problem=entry.problem,
        )
    )
    session.flush()


def list_entries(
    session: Session, deck: Deck, *, held: bool = False
) -> list[StoredEntry]:
    """Return the deck's visible (or held) entries in storage order."""
    return [
        StoredEntry(row.name, row.matchup_json, row.problem)
        for row in _entries(session, deck, held=held)
    ]


def remove(session: Session, deck: Deck, name: str) -> None:
    """Delete the visible entry ``name`` (resolved or skipped); flush."""
    deck_id = _deck_id(session, deck)
    session.exec(
        delete(FabraryMatchupRow).where(
            col(FabraryMatchupRow.deck_id) == deck_id,
            col(FabraryMatchupRow.name) == name.strip(),
            col(FabraryMatchupRow.held).is_(False),
        )
    )
    session.flush()


def drop_held(session: Session, deck: Deck) -> None:
    """Delete the deck's held entries; flush."""
    deck_id = _deck_id(session, deck)
    session.exec(
        delete(FabraryMatchupRow).where(
            col(FabraryMatchupRow.deck_id) == deck_id,
            col(FabraryMatchupRow.held).is_(True),
        )
    )
    session.flush()


def skip(session: Session, deck: Deck, name: str) -> None:
    """Skip ``name`` for good: remember it and drop its visible entry; flush."""
    deck_id = _deck_id(session, deck)
    stripped = name.strip()
    if stripped not in skipped_names(session, deck):
        session.add(SkippedFabraryRow(deck_id=deck_id, name=stripped))
    remove(session, deck, stripped)
    session.flush()


def skipped_names(session: Session, deck: Deck) -> frozenset[str]:
    """Return the names the user skipped."""
    deck_id = _deck_id(session, deck)
    rows = session.exec(
        select(SkippedFabraryRow.name).where(SkippedFabraryRow.deck_id == deck_id)
    )
    return frozenset(rows)
