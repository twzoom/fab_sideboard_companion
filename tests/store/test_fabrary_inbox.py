"""Tests for the stored Fabrary matchups and skipped names."""

from typing import TYPE_CHECKING

from sqlmodel import select

from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup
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
    from fab_sideboard_companion.store.models import Deck

AGGRO = StoredEntry("Aggro", '{"name": "Aggro"}')


def skip_for_good(session: Session, deck: Deck, name: str) -> None:
    """Store a name skipped in the old inbox (nothing adds one any more)."""
    session.add(SkippedFabraryRow(deck_id=deck.id or 0, name=name))
    session.flush()


def test_entries_survive_reopen(tmp_path: Path, card_db: CardDatabase) -> None:
    db_file = tmp_path / "library.db"
    upgrade_database(db_file)
    with get_session(get_engine(db_file)) as session:
        saved_id = deck_id(new_deck(session, card_db))
        deck = repo.get_deck(session, saved_id)
        fabrary_inbox.put(session, deck, StoredEntry(" Aggro ", "{}"))
        skip_for_good(session, deck, "Fai")
        session.commit()
    dispose_engines()

    with get_session(get_engine(db_file)) as session:
        deck = repo.get_deck(session, saved_id)
        assert fabrary_inbox.list_entries(session, deck) == [StoredEntry("Aggro", "{}")]
        assert fabrary_inbox.skipped_names(session, deck) == {"Fai"}
        assert fabrary_inbox.waiting_deck_ids(session) == (saved_id,)


def test_a_name_may_repeat_in_order(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db)
    second = StoredEntry("Aggro", '{"v": 2}')
    fabrary_inbox.put(session, deck, AGGRO, held=True)
    fabrary_inbox.put(session, deck, second, held=True)

    assert fabrary_inbox.list_entries(session, deck) == [AGGRO, second]


def test_drop_held_keeps_the_waiting_rows(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    fabrary_inbox.put(session, deck, AGGRO)
    fabrary_inbox.put(session, deck, StoredEntry("Fai", "{}"), held=True)

    fabrary_inbox.drop_held(session, deck)

    assert fabrary_inbox.list_entries(session, deck) == [AGGRO]
    fabrary_inbox.drop_all(session, deck)
    assert fabrary_inbox.list_entries(session, deck) == []
    assert fabrary_inbox.waiting_deck_ids(session) == ()


def test_release_replaces_waiting_rows_of_held_names(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    newer = StoredEntry("Aggro", '{"v": 2}')
    fai = StoredEntry("Fai", "{}")
    fabrary_inbox.put(session, deck, AGGRO)
    fabrary_inbox.put(session, deck, fai)
    fabrary_inbox.put(session, deck, newer, held=True)

    fabrary_inbox.release(session, deck)

    assert fabrary_inbox.list_entries(session, deck) == [fai, newer]
    fabrary_inbox.drop_held(session, deck)  # nothing is held any more
    assert fabrary_inbox.list_entries(session, deck) == [fai, newer]


def test_deleting_the_deck_deletes_its_rows(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    fabrary_inbox.put(session, deck, AGGRO)
    skip_for_good(session, deck, "Fai")

    repo.delete_deck(session, deck)

    assert session.exec(select(FabraryMatchupRow)).all() == []
    assert session.exec(select(SkippedFabraryRow)).all() == []


def test_old_json_loads() -> None:
    """A matchup stored before ``warnings`` existed still loads, without warnings."""
    stored = (
        '{"name": "Aggro", "turn_order": "No preference", "deck_size": 60, '
        '"changes": [], "note": "", "pictured": []}'
    )
    assert FabraryMatchup.model_validate_json(stored).warnings == ()
