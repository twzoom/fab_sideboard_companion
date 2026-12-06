"""Tests for the stored Fabrary matchups and skipped names."""

from typing import TYPE_CHECKING

from sqlmodel import select

from fab_sideboard_companion.store import fabrary_inbox, repo
from fab_sideboard_companion.store.db import (
    dispose_engines,
    get_engine,
    get_session,
    upgrade_database,
)
from fab_sideboard_companion.store.fabrary_inbox import StoredEntry
from fab_sideboard_companion.store.models import FabraryMatchupRow, SkippedFabraryRow
from tests.store.plans_helpers import deck_id, new_deck

if TYPE_CHECKING:
    from pathlib import Path

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase

AGGRO = StoredEntry("Aggro", '{"name": "Aggro"}')


def test_entries_survive_reopen(tmp_path: Path, card_db: CardDatabase) -> None:
    db_file = tmp_path / "library.db"
    upgrade_database(db_file)
    with get_session(get_engine(db_file)) as session:
        saved_id = deck_id(new_deck(session, card_db))
        deck = repo.get_deck(session, saved_id)
        fabrary_inbox.put(session, deck, StoredEntry(" Aggro ", "{}", "bad card"))
        fabrary_inbox.skip(session, deck, " Fai ")
        session.commit()
    dispose_engines()

    with get_session(get_engine(db_file)) as session:
        deck = repo.get_deck(session, saved_id)
        assert fabrary_inbox.list_entries(session, deck) == [
            StoredEntry("Aggro", "{}", "bad card")
        ]
        assert fabrary_inbox.skipped_names(session, deck) == {"Fai"}


def test_held_never_touches_the_visible_entry(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    fabrary_inbox.put(session, deck, AGGRO)
    fabrary_inbox.put(session, deck, StoredEntry("Aggro", '{"new": 1}'), held=True)

    fabrary_inbox.drop_held(session, deck)

    assert fabrary_inbox.list_entries(session, deck) == [AGGRO]
    assert fabrary_inbox.list_entries(session, deck, held=True) == []


def test_put_replaces_the_same_name(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db)
    fabrary_inbox.put(session, deck, AGGRO)
    fabrary_inbox.put(session, deck, StoredEntry("Aggro", '{"v": 2}'))

    assert fabrary_inbox.list_entries(session, deck) == [
        StoredEntry("Aggro", '{"v": 2}')
    ]


def test_skip_removes_the_entry_and_is_permanent(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    fabrary_inbox.put(session, deck, AGGRO)
    fabrary_inbox.put(session, deck, AGGRO, held=True)

    fabrary_inbox.skip(session, deck, "Aggro")
    fabrary_inbox.skip(session, deck, "Aggro")

    assert fabrary_inbox.list_entries(session, deck) == []
    assert fabrary_inbox.list_entries(session, deck, held=True) == [AGGRO]
    assert fabrary_inbox.skipped_names(session, deck) == {"Aggro"}


def test_deleting_the_deck_deletes_its_rows(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    fabrary_inbox.put(session, deck, AGGRO)
    fabrary_inbox.skip(session, deck, "Fai")

    repo.delete_deck(session, deck)

    assert session.exec(select(FabraryMatchupRow)).all() == []
    assert session.exec(select(SkippedFabraryRow)).all() == []
