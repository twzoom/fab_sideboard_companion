"""Shared setup of the Fabrary matchup inbox tests."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Format, Pitch
from fab_sideboard_companion.importers.fabrary.pdf import (
    ChangeAction,
    FabraryMatchup,
    MatchupChange,
    PdfTurnOrder,
)
from fab_sideboard_companion.store import repo

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.store.models import Deck

VERSION = "sample-1"
DORINTHEA = CardKey("Dorinthea Ironsong")
BRAVO = CardKey("Bravo, Star of the Show")
GRAVY = CardKey("Gravy Bones, Shipwrecked Looter")
SINK = CardKey("Sink Below", Pitch.RED)
STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)
BLOOD = CardKey("Blood on Her Hands", Pitch.YELLOW)
HALA = CardKey("Hala Goldenhelm")
TALISHAR = CardKey("Talishar, the Lost Prince")
ANOTHOS = CardKey("Anothos")
BALL_BREAKER = CardKey("Ball Breaker")


def sample_db(card_db: CardDatabase) -> CardDatabase:
    """Return the sample card database with a version, as ``load`` gives it."""
    return CardDatabase({card.key: card for card in card_db}, version=VERSION)


def make_deck(session: Session, db: CardDatabase) -> Deck:
    """Save a Dorinthea deck (Talishar worn, Anothos and Ball Breaker spare)."""
    decklist = DeckList(
        DORINTHEA,
        db,
        main={SINK: 2, STEELBLADE: 2, BLOOD: 2, HALA: 1},
        side_cards={SINK: 1},
        default_loadout={TALISHAR: 1},
        side_equipment={ANOTHOS: 1, BALL_BREAKER: 1},
    )
    return repo.create_deck(
        session,
        name="Dori",
        deck_format=Format.CC,
        decklist=decklist,
        card_db_version=VERSION,
    )


def change(delta: int, key: CardKey) -> MatchupChange:
    """Return a ``+Nx``/``-Nx`` change line."""
    action = ChangeAction.ADD if delta > 0 else ChangeAction.REMOVE
    return MatchupChange(key=key, count=abs(delta), action=action)


SWAP = (change(+1, SINK), change(-1, BLOOD))
"""Bring in the sideboard Sink Below for a Blood on Her Hands."""


def block(
    name: str, *changes: MatchupChange, note: str = "", size: int = 7
) -> FabraryMatchup:
    """Return a matchup block of the PDF (default: ``SWAP``)."""
    return FabraryMatchup(
        name=name,
        turn_order=PdfTurnOrder.NO_PREFERENCE,
        deck_size=size,
        changes=changes or SWAP,
        note=note,
    )
