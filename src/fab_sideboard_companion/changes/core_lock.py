"""Set the ``core`` lock of cards and tag what no matchup touches.

``write_core`` is the one writer of the lock outside the deck page: it locks and
unlocks cards and syncs the rankings (the ``core`` ranking holds the locked
cards), like the deck page's lock does. ``tag_untouched`` is the import's tagging
(spec "Deck import & sync"): every main-deck card no matchup boards in or out.
Neither commits.
"""

from typing import TYPE_CHECKING

from fab_sideboard_companion.engine.core_candidates import untouched
from fab_sideboard_companion.engine.deck_resolution import sync_tags
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.resolution import resolve_all

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Iterable

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.tags import DeckTags
    from fab_sideboard_companion.store.models import Deck


def locked(
    tags: DeckTags,
    decklist: DeckList,
    cards: CardDatabase,
    *,
    lock: Iterable[CardKey] = (),
    unlock: Iterable[CardKey] = (),
) -> DeckTags:
    """Return ``tags`` with ``lock`` locked and ``unlock`` unlocked, rankings synced.

    Raises:
        UnknownCardError: a decklist card is missing from ``cards``.

    """
    for key in lock:
        tags = tags.lock(key)
    for key in unlock:
        tags = tags.unlock(key)
    return sync_tags(tags, decklist, cards)


def write_core(
    session: Session,
    deck: Deck,
    cards: CardDatabase,
    *,
    lock: Iterable[CardKey] = (),
    unlock: Iterable[CardKey] = (),
) -> None:
    """Save the deck's tags with ``lock`` locked and ``unlock`` unlocked; flush.

    The deck's newest version gives the decklist the rankings sync to.
    """
    decklist = repo.load_latest(session, deck, cards).decklist
    tags = plans.load_tags(session, deck)
    plans.save_tags(
        session, deck, locked(tags, decklist, cards, lock=lock, unlock=unlock)
    )


def tag_untouched(
    session: Session, cards: CardDatabase, deck: Deck, *, today: dt.date
) -> frozenset[CardKey]:
    """Lock every main-deck card no matchup of the stored deck touches; flush.

    Returns the cards locked.

    Raises:
        LoadoutChoiceNeededError: the default loadout needs a choice.
        UnknownCardError: a decklist card is missing from ``cards``.
        NoDeckVersionError: the deck has no version.

    """
    results = resolve_all(session, deck.id or 0, cards, today=today)
    found = untouched(results, cards)
    if found:
        write_core(session, deck, cards, lock=found)
    return found
