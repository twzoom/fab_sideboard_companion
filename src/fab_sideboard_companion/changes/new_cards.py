"""Which sideboard cards a sync added without any matchup using them (#130).

A card is new when it was in no zone of the deck before the sync and is in the
sideboard after it (``engine.new_cards.sideboard``: spare equipment counts). It is stored (``store/new_cards.py``) when no non-archived
matchup holds it in the saved result: that is judged by resolving the deck after
every write, so a card whose change a review Preserved away counts too. The
sync's causes are not asked (their attribution is not "did this card change a
matchup"). Stored cards that left the sideboard are dropped.
"""

from typing import TYPE_CHECKING

from fab_sideboard_companion.engine.deck_resolution import LoadoutChoiceNeededError
from fab_sideboard_companion.engine.new_cards import sideboard
from fab_sideboard_companion.store import new_cards, repo
from fab_sideboard_companion.store.resolution import load_inputs, resolve_all

if TYPE_CHECKING:
    import datetime as dt

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.changes.sync_stage import StagedSync
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.decklist import DeckList


def _added(staged: StagedSync, side: frozenset[CardKey]) -> frozenset[CardKey]:
    """Return the cards of the new sideboard ``side`` that no zone held before."""
    old = staged.previous
    if old is None:
        return frozenset()
    # A left-out card is stored, only unreadable: it is not new when it returns.
    had = set(old.card_keys) | {card.key for card in staged.left_out}
    return side - had


def record(
    session: Session,
    database: CardDatabase,
    staged: StagedSync,
    final: DeckList,
    *,
    today: dt.date,
) -> None:
    """Update the deck's new cards after the sync's writes; flush.

    A new deck records nothing; a hero change drops every stored card (the old
    ones belong to another plan). A default loadout that needs a choice stores
    every added card: no matchup can hold one yet.
    """
    if staged.before is None:
        return
    deck = repo.get_deck(session, staged.before.deck_id)
    stored = {card.key for card in new_cards.list_new_cards(session, deck)}
    if staged.hero_change is not None:
        new_cards.delete_new_cards(session, deck, stored)
        return
    choice = load_inputs(session, staged.before.deck_id, database).loadout_choice
    side = frozenset(sideboard(final, database, choice))
    new_cards.delete_new_cards(session, deck, stored - side)
    added = _added(staged, side)
    if not added:
        return
    try:
        results = resolve_all(session, staged.before.deck_id, database, today=today)
    except LoadoutChoiceNeededError:
        results = []
    held: set[CardKey] = set()
    for result in results:
        if not result.matchup.archived:
            config = result.resolved.config
            held |= set(config.match_deck) | set(config.loadout.items)
    new_cards.add_new_cards(session, deck, added - held)
