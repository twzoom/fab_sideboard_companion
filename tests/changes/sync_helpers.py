"""Shared cards and parsed exports of the sync tests.

Staging needs card data with a ``version``, which only ``CardDatabase.load``
sets: wrap the sample cards as ``CardDatabase(cards, version=...)``.
"""

from typing import TYPE_CHECKING, TypedDict

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Format, Pitch
from fab_sideboard_companion.importers import parse_exports
from fab_sideboard_companion.store.repo import create_deck, set_link

if TYPE_CHECKING:
    from typing import Unpack

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.importers import ParsedExports


LINK = "01ARZ3NDEKTSV4RRFFQ69G5FAV"


OTHER_LINK = "01ARZ3NDEKTSV4RRFFQ69G5FAW"


VERSION = "sample-1"


DORINTHEA = CardKey("Dorinthea Ironsong")


GRAVY = CardKey("Gravy Bones, Shipwrecked Looter")


SINK = CardKey("Sink Below", Pitch.RED)


STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)


BLOOD = CardKey("Blood on Her Hands", Pitch.YELLOW)


HALA = CardKey("Hala Goldenhelm")


TALISHAR = CardKey("Talishar, the Lost Prince")


PARRY = CardKey("Parry Blade")


DECK_CARDS = """3x Sink Below (red)
2x Glistening Steelblade (yellow)
2x Blood on Her Hands (yellow)
1x Hala Goldenhelm"""


class TextFields(TypedDict, total=False):
    """Fields of ``text_export`` (defaults: the test deck with ``LINK``)."""

    name: str
    hero: str
    fmt: str
    link: str | None
    cards: str
    arena: str


TWO_WEAPONS = """1x Talishar, the Lost Prince
1x Parry Blade"""
"""Arena cards that overflow Dorinthea's hands (a 2H and a 1H weapon)."""


def text_export(**fields: Unpack[TextFields]) -> str:
    """Return a card list txt of sample cards: Talishar and 8 deck cards."""
    name = fields.get("name", "Test deck")
    hero = fields.get("hero", "Dorinthea Ironsong")
    fmt = fields.get("fmt", "Classic Constructed")
    link = fields.get("link", LINK)
    cards = fields.get("cards", DECK_CARDS)
    arena = fields.get("arena", "1x Talishar, the Lost Prince")
    footer = (
        ""
        if link is None
        else f"\nSee the full deck @ https://fabrary.net/decks/{link}\n"
    )
    return f"""Name: {name}
Hero: {hero}
Format: {fmt}

Arena cards
{arena}

Deck cards
{cards}
{footer}"""


def text_parsed(db: CardDatabase, **fields: Unpack[TextFields]) -> ParsedExports:
    """Return parsed exports of ``text_export(**fields)``."""
    return parse_exports(db, text=text_export(**fields))


def make_deck(
    session: Session,
    db: CardDatabase,
    name: str,
    link: str | None = None,
    decklist: DeckList | None = None,
) -> int:
    """Save a deck of ``text_export()``'s cards (all main); return its id."""
    decklist = decklist or DeckList(
        DORINTHEA,
        db,
        main={SINK: 3, STEELBLADE: 2, BLOOD: 2, HALA: 1},
        default_loadout={TALISHAR: 1},
    )
    deck = create_deck(
        session,
        name=name,
        deck_format=Format.CC,
        decklist=decklist,
        card_db_version="v0",
    )
    if link is not None:
        set_link(session, deck, link)
    session.commit()
    assert deck.id is not None
    return deck.id
