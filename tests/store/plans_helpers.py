"""Shared decks and rules of the plan and pending-review tests."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Format, Pitch
from fab_sideboard_companion.store.repo import create_deck

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.store.models import Deck


DASH = CardKey("Dash, Inventor Extraordinaire")


SINGULARITY = CardKey("Singularity", Pitch.RED)


BALL_LIGHTNING = CardKey("Ball Lightning", Pitch.RED)


BATTERY_PACK = CardKey("Evo Battery Pack", Pitch.YELLOW)


HEAD = CardKey("Teklo Base Head")


KANO = CardKey("Kano")


RULE_A = "01968a2e-4c1d-7a3b-9f00-0123456789aa"


def new_deck(session: Session, db: CardDatabase, name: str = "Dash") -> Deck:
    decklist = DeckList(
        DASH,
        db,
        main={SINGULARITY: 3, BATTERY_PACK: 1, BALL_LIGHTNING: 3},
        default_loadout={HEAD: 1},
        side_cards={BALL_LIGHTNING: 1},
    )
    return create_deck(
        session,
        name=name,
        deck_format=Format.CC,
        decklist=decklist,
        card_db_version="v1",
    )


def deck_id(deck: Deck) -> int:
    assert deck.id is not None
    return deck.id
