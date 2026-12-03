"""New sideboard cards a sync added, and their per-matchup dismissals (#130).

Same conventions as ``store/repo.py``: the ``Session`` comes first, functions
flush but never commit, and a ``deck`` must be loaded in that same session. Like
the notices these are hints: no writer stamps ``Deck.modified_at``.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import delete
from sqlmodel import col, select

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.store._session import (
    check_session,
    flushed_id,
    require_foreign_keys,
)
from fab_sideboard_companion.store.models import (
    MatchupRow,
    NewCardDismissalRow,
    NewCardRow,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from sqlmodel import Session

    from fab_sideboard_companion.store.models import Deck


@dataclass(frozen=True)
class NewCard:
    """A stored new card and the heroes it was dismissed for."""

    key: CardKey
    dismissed: frozenset[CardKey] = frozenset()


def _deck_id(session: Session, deck: Deck) -> int:
    check_session(session, deck)
    return flushed_id(deck)


def _rows(session: Session, deck_id: int) -> dict[CardKey, NewCardRow]:
    rows = session.exec(select(NewCardRow).where(NewCardRow.deck_id == deck_id))
    return {CardKey(row.name, Pitch(row.pitch)): row for row in rows}


def list_new_cards(session: Session, deck: Deck) -> list[NewCard]:
    """Return the deck's new cards, sorted by key."""
    found = _rows(session, _deck_id(session, deck))
    cards = []
    for key in sorted(found):
        heroes = session.exec(
            select(NewCardDismissalRow.hero_name).where(
                NewCardDismissalRow.new_card_id == flushed_id(found[key])
            )
        ).all()
        cards.append(NewCard(key, frozenset(CardKey(name) for name in heroes)))
    return cards


def add_new_cards(session: Session, deck: Deck, keys: Iterable[CardKey]) -> None:
    """Store each card of ``keys`` (one already there is kept); flush."""
    deck_id = _deck_id(session, deck)
    have = _rows(session, deck_id)
    session.add_all(
        NewCardRow(deck_id=deck_id, name=key.name, pitch=key.pitch.value)
        for key in sorted(set(keys) - have.keys())
    )
    session.flush()


def delete_new_cards(session: Session, deck: Deck, keys: Iterable[CardKey]) -> None:
    """Delete the cards of ``keys`` with their dismissals; flush.

    Raises:
        ValueError: the connection does not enforce foreign keys.

    """
    deck_id = _deck_id(session, deck)
    require_foreign_keys(session)
    found = _rows(session, deck_id)
    ids = [flushed_id(found[key]) for key in set(keys) & found.keys()]
    session.exec(delete(NewCardRow).where(col(NewCardRow.id).in_(ids)))
    session.flush()


def dismiss_for_hero(session: Session, deck: Deck, key: CardKey, hero: CardKey) -> None:
    """Dismiss the new card ``key`` for the matchup against ``hero``; flush.

    Does nothing without the card or without that matchup (both can be deleted
    in another tab), or when it is already dismissed.
    """
    deck_id = _deck_id(session, deck)
    row = _rows(session, deck_id).get(key)
    matchup = session.exec(
        select(MatchupRow.id).where(
            MatchupRow.deck_id == deck_id, MatchupRow.hero_name == hero.name
        )
    ).first()
    if row is None or matchup is None:
        return
    card_id = flushed_id(row)
    done = session.exec(
        select(NewCardDismissalRow.id).where(
            NewCardDismissalRow.new_card_id == card_id,
            NewCardDismissalRow.hero_name == hero.name,
        )
    ).first()
    if done is None:
        session.add(NewCardDismissalRow(new_card_id=card_id, hero_name=hero.name))
        session.flush()


def delete_hero_dismissals(session: Session, deck: Deck, hero: CardKey) -> None:
    """Forget the deck's dismissals for ``hero`` (its matchup is deleted); flush."""
    deck_id = _deck_id(session, deck)
    own = select(NewCardRow.id).where(NewCardRow.deck_id == deck_id)
    session.exec(
        delete(NewCardDismissalRow).where(
            col(NewCardDismissalRow.new_card_id).in_(own),
            col(NewCardDismissalRow.hero_name) == hero.name,
        )
    )
    session.flush()
