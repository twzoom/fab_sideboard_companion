"""Tests for the automatic Fabrary matchup import and its stored rows."""

import datetime as dt
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes import core_lock, matchup_inbox
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.matchup import PlanKey
from fab_sideboard_companion.domain.targets import name_target
from fab_sideboard_companion.engine.deck_resolution import LoadoutChoiceNeededError
from fab_sideboard_companion.store import fabrary_inbox, pending, plans, repo
from fab_sideboard_companion.store.fabrary_inbox import StoredEntry
from tests.changes.matchup_inbox_helpers import (
    ANOTHOS,
    BRAVO,
    DORINTHEA,
    GRAVY,
    HALA,
    SINK,
    STEELBLADE,
    SWAP,
    TALISHAR,
    block,
    change,
    make_deck,
    sample_db,
)

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.changes.matchup_inbox import AutoImportResult
    from fab_sideboard_companion.store.models import Deck


TODAY = dt.date(2026, 11, 21)


@pytest.fixture(scope="module")
def db(card_db: CardDatabase) -> CardDatabase:
    return sample_db(card_db)


def heroes(session: Session, deck: Deck) -> set[CardKey]:
    return {m.hero for m in plans.list_matchups(session, deck)}


def arrive(
    session: Session, db: CardDatabase, deck: Deck, *names: str
) -> AutoImportResult | None:
    matchup_inbox.hold(session, deck, [block(name) for name in names])
    return matchup_inbox.release_held(session, db, deck, today=TODAY)


def row_names(session: Session, deck: Deck) -> list[str]:
    return [e.name for e in fabrary_inbox.list_entries(session, deck)]


def wait(session: Session, deck: Deck, name: str, note: str = "") -> None:
    """Store a row waiting for release (as migrated from the old inbox)."""
    matchup = block(name, note=note)
    fabrary_inbox.put(session, deck, StoredEntry(name, matchup.model_dump_json()))


def test_every_matchup_imports(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)

    result = arrive(session, db, deck, "Bravo", "Aggro", "Gravy Bones")

    assert result is not None
    aggro = CardKey(name_target("Aggro").name)
    assert result.created == (PlanKey(BRAVO), PlanKey(aggro), PlanKey(GRAVY))
    assert heroes(session, deck) == {BRAVO, aggro, GRAVY}
    assert row_names(session, deck) == []


def test_a_name_skipped_before_imports(session: Session, db: CardDatabase) -> None:
    """A skip stored by an older version of the app no longer holds a name back."""
    deck = make_deck(session, db)
    old = session.connection()
    old.exec_driver_sql("CREATE TABLE skippedfabraryrow (deck_id INTEGER, name TEXT)")
    old.exec_driver_sql(
        "INSERT INTO skippedfabraryrow VALUES (?, ?)", (deck.id, "Aggro")
    )

    result = arrive(session, db, deck, "Aggro")

    assert result is not None
    assert result.skipped == ()
    assert result.created == (PlanKey(CardKey(name_target("Aggro").name)),)


def test_sync_adds_only_missing(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)
    arrive(session, db, deck, "Bravo")
    before = plans.list_matchups(session, deck)

    result = arrive(session, db, deck, "Bravo", "Gravy Bones")

    assert result is not None
    assert result.created == (PlanKey(GRAVY),)
    assert [s.name for s in result.skipped] == ["Bravo"]
    assert plans.list_matchups(session, deck)[0] == before[0]


def test_deleted_matchup_returns(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)
    arrive(session, db, deck, "Bravo")
    plans.delete_matchup(session, deck, PlanKey(BRAVO))

    result = arrive(session, db, deck, "Bravo")

    assert result is not None
    assert result.created == (PlanKey(BRAVO),)


def test_pending_review_keeps_matchups_held(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)
    pending.save_pending(session, deck, "{}")

    assert arrive(session, db, deck, "Bravo") is None

    assert heroes(session, deck) == set()
    assert row_names(session, deck) == ["Bravo"]
    pending.delete_pending(session, deck)
    result = matchup_inbox.release_held(session, db, deck, today=TODAY)
    assert result is not None
    assert result.created == (PlanKey(BRAVO),)


def test_discard_drops_held_keeps_waiting(session: Session, db: CardDatabase) -> None:
    """A row of the old inbox outlives a review that was pending at the upgrade."""
    deck = make_deck(session, db)
    pending.save_pending(session, deck, "{}")
    wait(session, deck, "Aggro")
    matchup_inbox.hold(session, deck, [block("Bravo")])

    fabrary_inbox.drop_held(session, deck)
    pending.delete_pending(session, deck)

    assert row_names(session, deck) == ["Aggro"]
    result = matchup_inbox.release_held(session, db, deck, today=TODAY)
    assert result is not None
    assert result.created == (PlanKey(CardKey(name_target("Aggro").name)),)


def test_newer_pdf_replaces_a_waiting_row(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)
    pending.save_pending(session, deck, "{}")
    wait(session, deck, "Aggro", note="older")
    wait(session, deck, "Zyx")
    matchup_inbox.hold(session, deck, [block(" Aggro", note="newer")])
    assert row_names(session, deck) == ["Aggro", "Zyx", "Aggro"]

    pending.delete_pending(session, deck)  # the review is applied
    fabrary_inbox.release(session, deck)

    entries = fabrary_inbox.list_entries(session, deck)
    assert [e.name for e in entries] == ["Zyx", "Aggro"]
    assert "newer" in entries[1].matchup_json


def test_discard_keeps_the_older_row_of_a_name(
    session: Session, db: CardDatabase
) -> None:
    deck = make_deck(session, db)
    pending.save_pending(session, deck, "{}")
    wait(session, deck, "Aggro", note="older")
    matchup_inbox.hold(session, deck, [block("Aggro", note="newer")])

    fabrary_inbox.drop_held(session, deck)

    entries = fabrary_inbox.list_entries(session, deck)
    assert [e.name for e in entries] == ["Aggro"]
    assert "older" in entries[0].matchup_json


def test_rows_a_release_could_not_import_outlive_a_discard(
    session: Session, db: CardDatabase
) -> None:
    """An applied review whose release failed keeps its rows through a discarded sync."""
    deck = make_deck(session, db)
    matchup_inbox.hold(session, deck, [block("Bravo")])
    other = CardDatabase({card.key: card for card in db}, version="sample-2")
    assert matchup_inbox.release_held(session, other, deck, today=TODAY) is None

    pending.save_pending(session, deck, "{}")
    matchup_inbox.hold(session, deck, [block("Gravy Bones")])
    fabrary_inbox.drop_held(session, deck)

    assert row_names(session, deck) == ["Bravo"]


def test_open_loadout_pick_keeps_rows(session: Session, db: CardDatabase) -> None:
    """Owner decision: releasing never picks the default loadout; the rows wait."""
    deck = make_deck(session, db)
    two_weapons = DeckList(
        DORINTHEA, db, main={SINK: 2}, default_loadout={TALISHAR: 1, ANOTHOS: 1}
    )
    repo.add_version(session, deck, two_weapons)

    assert arrive(session, db, deck, "Bravo") is None

    assert row_names(session, deck) == ["Bravo"]


def test_other_card_data_keeps_rows(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)
    other = CardDatabase({card.key: card for card in db}, version="sample-2")
    matchup_inbox.hold(session, deck, [block("Bravo")])

    assert matchup_inbox.release_held(session, other, deck, today=TODAY) is None

    assert row_names(session, deck) == ["Bravo"]


def test_deck_hero_gone_keeps_rows(session: Session, db: CardDatabase) -> None:
    """A release never raises when the deck's own hero left the card data."""
    deck = make_deck(session, db)
    hero = repo.load_latest(session, deck, db).decklist.hero
    without = CardDatabase(
        {card.key: card for card in db if card.key != hero}, version=db.version
    )
    matchup_inbox.hold(session, deck, [block("Bravo")])

    assert matchup_inbox.release_held(session, without, deck, today=TODAY) is None

    assert row_names(session, deck) == ["Bravo"]


def test_missing_card_is_a_warning(session: Session, db: CardDatabase) -> None:
    """A held line naming a card gone from the card data is left out, named."""
    deck = make_deck(session, db)
    gone = change(+1, CardKey("Not In This Deck"))
    matchup_inbox.hold(session, deck, [block("Bravo", gone, *SWAP)])

    result = matchup_inbox.release_held(session, db, deck, today=TODAY)

    assert result is not None
    assert result.created == (PlanKey(BRAVO),)
    (matchup,) = plans.list_matchups(session, deck)
    (warning,) = matchup.import_warnings
    assert "Not In This Deck" in warning
    assert warning.endswith("left out")


# --- core tagging at import (the deck had no matchups) ------------------


def core_cards(session: Session, deck: Deck) -> set[CardKey]:
    return set(plans.load_tags(session, deck).core)


def test_import_tags_untouched(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)

    arrive(session, db, deck, "Bravo")

    # SWAP boards Sink Below in and Blood on Her Hands out; the loadout is never tagged.
    assert core_cards(session, deck) == {STEELBLADE, HALA}
    ranked = {r.tag: r.order for r in plans.load_tags(session, deck).rankings}
    assert set(ranked["core"]) == {STEELBLADE, HALA}


def test_no_matchups_no_tags(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)

    assert matchup_inbox.release_held(session, db, deck, today=TODAY) is None

    assert core_cards(session, deck) == set()


def test_later_import_never_tags(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)
    arrive(session, db, deck, "Bravo")
    plans.save_tags(session, deck, plans.load_tags(session, deck).unlock(HALA))

    arrive(session, db, deck, "Gravy Bones")

    assert HALA not in core_cards(session, deck)


def test_archived_only_not_tagged(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)
    arrive(session, db, deck, "Bravo")
    plans.save_tags(session, deck, plans.load_tags(session, deck).unlock(HALA))
    matchup = plans.list_matchups(session, deck)[0]
    plans.save_matchup(session, deck, matchup.replace(archived=True))

    arrive(session, db, deck, "Gravy Bones")

    assert HALA not in core_cards(session, deck)


def test_tag_failure_keeps_import(
    session: Session, db: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise LoadoutChoiceNeededError

    monkeypatch.setattr(core_lock, "tag_untouched", fail)
    deck = make_deck(session, db)

    result = arrive(session, db, deck, "Bravo")

    assert result is not None
    assert result.created == (PlanKey(BRAVO),)
    assert core_cards(session, deck) == set()
