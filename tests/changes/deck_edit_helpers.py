"""The saved deck of the deck-edit tests."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.store import plans, repo
from tests.changes.sync_helpers import (
    BLOOD,
    DORINTHEA,
    GRAVY,
    HALA,
    PARRY,
    SINK,
    STEELBLADE,
    TALISHAR,
    VERSION,
    make_deck,
)

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase


def saved_deck(session: Session, db: CardDatabase, *, matchup: bool = False) -> int:
    two = DeckList(
        DORINTHEA,
        db,
        main={SINK: 3, STEELBLADE: 2, BLOOD: 2, HALA: 1},
        default_loadout={TALISHAR: 1, PARRY: 1},
    )
    deck_id = make_deck(session, db, "Deck", decklist=two)
    deck = repo.get_deck(session, deck_id)
    repo.update_deck(session, deck, card_db_version=VERSION)
    repo.set_loadout_choice(session, deck, {TALISHAR: 1})
    if matchup:
        plans.create_matchup(session, deck, Matchup(hero=CardKey(GRAVY.name)))
    session.commit()
    return deck_id
