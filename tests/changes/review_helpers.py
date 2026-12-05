"""Shared saved decks and submitted reviews of the change-review tests."""

from datetime import date
from typing import TYPE_CHECKING

from fab_sideboard_companion.changes.review import Answers, Pending, submit_sync
from fab_sideboard_companion.changes.sync_stage import stage_sync
from fab_sideboard_companion.changes.sync_target import SyncTarget
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import PlanKind
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.store import plans, repo
from tests.changes.sync_helpers import (
    BLOOD,
    DECK_CARDS,
    DORINTHEA,
    GRAVY,
    HALA,
    SINK,
    STEELBLADE,
    TALISHAR,
    VERSION,
    make_deck,
    text_parsed,
)

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.changes.sync_stage import StagedSync


TODAY = date(2026, 12, 1)


OPPONENT = CardKey(GRAVY.name)


def saved_deck(session: Session, db: CardDatabase, *, matchup: bool = True) -> int:
    """Return a saved deck (current card data) with one matchup, as the app has it."""
    deck_id = make_deck(session, db, "Deck")
    deck = repo.get_deck(session, deck_id)
    repo.update_deck(session, deck, card_db_version=VERSION)
    if matchup:
        plans.create_matchup(session, deck, Matchup(hero=OPPONENT))
    session.commit()
    return deck_id


def stage(session: Session, db: CardDatabase, deck_id: int, cards: str) -> StagedSync:
    return stage_sync(session, db, text_parsed(db, cards=cards), SyncTarget(deck_id))


def moved_split(db: CardDatabase, *, blood: int = 2) -> Answers:
    """Answers moving one Sink Below from main to the sideboard."""
    return Answers(
        decklist=DeckList(
            DORINTHEA,
            db,
            main={SINK: 2, STEELBLADE: 2, HALA: 1} | ({BLOOD: blood} if blood else {}),
            side_cards={SINK: 1},
            default_loadout={TALISHAR: 1},
        )
    )


def submit_moved(session: Session, db: CardDatabase, deck_id: int) -> Pending:
    staged = stage(session, db, deck_id, DECK_CARDS)
    outcome = submit_sync(session, db, staged, moved_split(db), today=TODAY)
    assert isinstance(outcome, Pending)
    session.commit()
    return outcome


FIRST = PlanKey(OPPONENT, PlanKind.FIRST)


THIRD = PlanKey(OPPONENT, PlanKind.CUSTOM, "Third")


def three_plans(session: Session, db: CardDatabase) -> int:
    deck_id = saved_deck(session, db)
    deck = repo.get_deck(session, deck_id)
    for plan in (FIRST, THIRD):
        plans.create_matchup(
            session,
            deck,
            Matchup(hero=OPPONENT, kind=plan.kind, variant_name=plan.name),
        )
    session.commit()
    return deck_id
