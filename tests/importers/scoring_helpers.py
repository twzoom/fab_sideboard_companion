"""A small scoring set deck, shared by the scoring set's tests."""

import datetime as dt
import itertools
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Format, Pitch, TurnOrder
from fab_sideboard_companion.importers.scoring.folder import LoadedDeck
from fab_sideboard_companion.importers.scoring.parts import Part, part_of
from fab_sideboard_companion.importers.scoring.reading import ReadDeck
from fab_sideboard_companion.importers.scoring.schema import (
    CardCount,
    ManifestEntry,
    ScoringDeck,
    ScoringMatchup,
    SourceKind,
    Split,
    SplitKind,
    counts_of,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase

DORINTHEA = CardKey("Dorinthea Ironsong")
GRAVY = CardKey("Gravy Bones, Shipwrecked Looter")
SINK = CardKey("Sink Below", Pitch.RED)
STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)
PARRY_BLADE = CardKey("Parry Blade")
TALISHAR = CardKey("Talishar, the Lost Prince")


def cards(key: CardKey, count: int = 1) -> tuple[CardCount, ...]:
    """Build a card list of one card."""
    return (CardCount(card=key, count=count),)


def small_deck() -> ScoringDeck:
    """Build an exact deck: 3 cards, 2 in the sideboard, one plan of 3 cards."""
    return ScoringDeck(
        version=1,
        split=Split(kind=SplitKind.EXACT),
        main=cards(SINK, 3),
        default_loadout=cards(TALISHAR),
        side_cards=cards(STEELBLADE, 2),
        side_equipment=cards(PARRY_BLADE),
        matchups=(
            ScoringMatchup(
                opponent=GRAVY,
                turn_order=TurnOrder.SECOND,
                deck_size=3,
                cards_in=(*cards(STEELBLADE, 2), *cards(PARRY_BLADE)),
                cards_out=(*cards(SINK, 2), *cards(TALISHAR)),
            ),
        ),
    )


def read_deck(deck: ScoringDeck | None = None) -> ReadDeck:
    """Build an importer's result around ``deck`` (default ``small_deck``)."""
    return ReadDeck(
        hero=DORINTHEA,
        format=Format.CC,
        updated=dt.date(2026, 1, 5),
        deck=deck or small_deck(),
        notes=("matchup 'Some Player': no clear opponent; left out",),
    )


def loaded_deck(
    database: CardDatabase,
    number: int = 1,
    *,
    deck: ScoringDeck | None = None,
    source: SourceKind = SourceKind.CRAWL,
    author_key: str | None = None,
) -> LoadedDeck:
    """Build a deck of a loaded set without a folder (default ``small_deck``)."""
    deck = deck or small_deck()
    entry = ManifestEntry(
        file=f"deck-{number:04d}.json",
        hero=DORINTHEA,
        format=Format.CC,
        updated=dt.date(2026, 1, 5),
        source=source,
        card_data="vault-2026-01-02-0123abcd",
        author_key=author_key,
    )
    decklist = DeckList(
        DORINTHEA,
        database,
        main=counts_of(deck.main),
        default_loadout=counts_of(deck.default_loadout),
        side_cards=counts_of(deck.side_cards),
        side_equipment=counts_of(deck.side_equipment),
    )
    return LoadedDeck(entry, deck, decklist)


def deck_with(*plans: ScoringMatchup, main: int = 3) -> ScoringDeck:
    """Build ``small_deck`` with other plans and another count of ``SINK``."""
    return ScoringDeck(
        version=1,
        split=Split(kind=SplitKind.EXACT),
        main=cards(SINK, main),
        default_loadout=cards(TALISHAR),
        side_cards=cards(STEELBLADE, 2),
        side_equipment=cards(PARRY_BLADE),
        matchups=plans,
    )


def plan(
    *, steelblade: int = 0, sink: int = 0, main: int = 3, opponent: CardKey = GRAVY
) -> ScoringMatchup:
    """Build a plan: that many copies of ``STEELBLADE`` in and of ``SINK`` out."""
    return ScoringMatchup(
        opponent=opponent,
        deck_size=main + steelblade - sink,
        cards_in=cards(STEELBLADE, steelblade) if steelblade else (),
        cards_out=cards(SINK, sink) if sink else (),
    )


def numbers_in(part: Part, database: CardDatabase, count: int) -> list[int]:
    """Return the first deck numbers that fall in ``part`` (decks without author)."""
    found = (n for n in range(1, 1000) if part_of(loaded_deck(database, n)) is part)
    return list(itertools.islice(found, count))
