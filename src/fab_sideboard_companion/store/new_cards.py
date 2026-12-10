"""New sideboard cards a sync added, and their per-matchup dismissals.

Same conventions as ``store/repo.py``: the ``Session`` comes first, functions
flush but never commit, and a ``deck`` must be loaded in that same session. Like
the notices these are hints: no writer stamps ``Deck.modified_at``.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import delete
from sqlmodel import col, select

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch, PlanKind
from fab_sideboard_companion.domain.matchup import PlanKey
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
    """A stored new card and the matchups it was dismissed for."""

    key: CardKey
    dismissed: frozenset[PlanKey] = frozenset()


def _deck_id(session: Session, deck: Deck) -> int:
    check_session(session, deck)
    return flushed_id(deck)


def _rows(session: Session, deck_id: int) -> dict[CardKey, NewCardRow]:
    rows = session.exec(select(NewCardRow).where(NewCardRow.deck_id == deck_id))
    return {CardKey(row.name, Pitch(row.pitch)): row for row in rows}


def _dismissed(row: NewCardDismissalRow) -> PlanKey:
    return PlanKey(CardKey(row.hero_name), PlanKind(row.kind), row.variant_name)


def list_new_cards(session: Session, deck: Deck) -> list[NewCard]:
    """Return the deck's new cards, sorted by key."""
    found = _rows(session, _deck_id(session, deck))
    cards = []
    for key in sorted(found):
        rows = session.exec(
            select(NewCardDismissalRow).where(
                NewCardDismissalRow.new_card_id == flushed_id(found[key])
            )
        ).all()
        cards.append(NewCard(key, frozenset(_dismissed(row) for row in rows)))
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


def _dismissals(
    session: Session, deck_id: int, plan: PlanKey
) -> list[NewCardDismissalRow]:
    own = select(NewCardRow.id).where(NewCardRow.deck_id == deck_id)
    query = select(NewCardDismissalRow).where(
        col(NewCardDismissalRow.new_card_id).in_(own),
        NewCardDismissalRow.hero_name == plan.hero.name,
        NewCardDismissalRow.kind == plan.kind,
        NewCardDismissalRow.variant_name == plan.name,
    )
    return list(session.exec(query).all())


def rename_hero(session: Session, deck_id: int, old: str, new: str) -> None:
    """Move the dismissals for the opponent ``old`` to ``new``; flush."""
    own = select(NewCardRow.id).where(NewCardRow.deck_id == deck_id)
    query = select(NewCardDismissalRow).where(
        col(NewCardDismissalRow.new_card_id).in_(own),
        NewCardDismissalRow.hero_name == old,
    )
    for row in session.exec(query).all():
        row.hero_name = new
        session.add(row)
    session.flush()


def dismiss_for_plan(session: Session, deck: Deck, key: CardKey, plan: PlanKey) -> None:
    """Dismiss the new card ``key`` for the matchup ``plan``; flush.

    Does nothing without the card or without that matchup (both can be deleted
    in another tab), or when it is already dismissed.
    """
    deck_id = _deck_id(session, deck)
    row = _rows(session, deck_id).get(key)
    matchup = session.exec(
        select(MatchupRow.id).where(
            MatchupRow.deck_id == deck_id,
            MatchupRow.hero_name == plan.hero.name,
            MatchupRow.kind == plan.kind,
            MatchupRow.variant_name == plan.name,
        )
    ).first()
    if row is None or matchup is None:
        return
    card_id = flushed_id(row)
    if all(d.new_card_id != card_id for d in _dismissals(session, deck_id, plan)):
        session.add(
            NewCardDismissalRow(
                new_card_id=card_id,
                hero_name=plan.hero.name,
                kind=plan.kind,
                variant_name=plan.name,
            )
        )
        session.flush()


def rename_dismissals(
    session: Session, deck: Deck, plan: PlanKey, new: PlanKey
) -> None:
    """Move the dismissals of a plan to its new key (renamed or reassigned); flush."""
    for row in _dismissals(session, _deck_id(session, deck), plan):
        row.hero_name = new.hero.name
        row.kind = new.kind
        row.variant_name = new.name
        session.add(row)
    session.flush()


def delete_dismissals(session: Session, deck: Deck, plan: PlanKey) -> None:
    """Forget the deck's dismissals for ``plan`` (its matchup is deleted); flush."""
    for row in _dismissals(session, _deck_id(session, deck), plan):
        session.delete(row)
    session.flush()
