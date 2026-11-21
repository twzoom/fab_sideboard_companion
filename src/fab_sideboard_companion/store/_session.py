"""Checks shared by the store's repository modules (``repo``, ``plans``)."""

from typing import TYPE_CHECKING, Protocol

from sqlalchemy.orm import object_session

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.store.models import Deck


class HasId(Protocol):
    """A table row with an integer id, set once it is flushed."""

    @property
    def id(self) -> int | None:
        """The row's id; None until the row is flushed."""
        ...


def check_session(session: Session, deck: Deck) -> None:
    """Refuse a ``deck`` that is not loaded in ``session`` (``ValueError``)."""
    # Reads no deck attribute: a detached, expired deck would raise on access.
    if object_session(deck) is not session:
        msg = (
            "The deck is not loaded in this session; keep its id and load it "
            "with get_deck(session, deck_id)"
        )
        raise ValueError(msg)


def require_foreign_keys(session: Session) -> None:
    """Refuse a connection that does not enforce foreign keys (no cascades)."""
    pragma = session.connection().exec_driver_sql("PRAGMA foreign_keys")
    if not pragma.scalar_one():
        msg = "Foreign keys are off on this connection: the delete would not cascade"
        raise ValueError(msg)


def flushed_id(row: HasId) -> int:
    """Return the id of a saved row; ``ValueError`` if it was never flushed."""
    if row.id is None:
        msg = f"The {type(row).__name__} must be saved (flushed) first"
        raise ValueError(msg)
    return row.id
