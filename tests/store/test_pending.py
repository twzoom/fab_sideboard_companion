"""Tests for the pending review storage (``store/pending.py``)."""

import datetime as dt
from typing import TYPE_CHECKING

import pytest
from sqlmodel import Session, select

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Choice, FixKind, Pitch
from fab_sideboard_companion.domain.matchup import PlanKey
from fab_sideboard_companion.store import pending, repo
from fab_sideboard_companion.store.db import (
    dispose_engines,
    get_engine,
    get_session,
    upgrade_database,
)
from fab_sideboard_companion.store.models import (
    PendingChoiceRow,
    PendingCoreRow,
    PendingFixRow,
    PendingReviewRow,
)
from fab_sideboard_companion.store.pending import StoredFix
from tests.store.plans_helpers import KANO, RULE_A, SINGULARITY, deck_id, new_deck

if TYPE_CHECKING:
    from pathlib import Path

    from fab_sideboard_companion.cards.database import CardDatabase

BRAVO = CardKey("Bravo")
REF = "moved:Singularity:1"
FIX = StoredFix(
    RULE_A, SINGULARITY, FixKind.REPLACE, CardKey("Ball Lightning", Pitch.RED)
)


def test_pending_review_roundtrip(tmp_path: Path, card_db: CardDatabase) -> None:
    db_file = tmp_path / "library.db"
    upgrade_database(db_file)
    with get_session(get_engine(db_file)) as session:
        saved_id = deck_id(new_deck(session, card_db))
        deck = repo.get_deck(session, saved_id)
        pending.save_pending(session, deck, '{"stage": 1}')
        pending.set_choice(session, deck, PlanKey(KANO), REF, Choice.PRESERVE)
        pending.set_choice(session, deck, PlanKey(BRAVO), REF, Choice.FOLLOW)
        pending.set_fix(session, deck, FIX)
        pending.set_fix(session, deck, StoredFix(RULE_A, BRAVO, FixKind.DROP))
        session.commit()
    dispose_engines()

    with get_session(get_engine(db_file)) as session:
        deck = repo.get_deck(session, saved_id)
        assert pending.load_pending(session, deck) == '{"stage": 1}'
        assert pending.load_choices(session, deck) == {
            (PlanKey(KANO), REF): Choice.PRESERVE,
            (PlanKey(BRAVO), REF): Choice.FOLLOW,
        }
        assert pending.load_fixes(session, deck) == (
            FIX,
            StoredFix(RULE_A, BRAVO, FixKind.DROP),
        )
    dispose_engines()


def test_choice_and_fix_are_replaced_in_place(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    pending.save_pending(session, deck, "{}")
    pending.set_choice(session, deck, PlanKey(KANO), REF, Choice.PRESERVE)
    pending.set_choice(session, deck, PlanKey(KANO), REF, Choice.FOLLOW)
    pending.set_fix(session, deck, FIX)
    pending.set_fix(session, deck, StoredFix(RULE_A, SINGULARITY, FixKind.DROP))
    assert pending.load_choices(session, deck) == {(PlanKey(KANO), REF): Choice.FOLLOW}
    assert pending.load_fixes(session, deck) == (
        StoredFix(RULE_A, SINGULARITY, FixKind.DROP),
    )
    pending.clear_fix(session, deck, RULE_A, SINGULARITY)
    assert pending.load_fixes(session, deck) == ()


def test_save_pending_replaces_stage_choices_and_fixes(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    pending.save_pending(session, deck, "one")
    pending.set_choice(session, deck, PlanKey(KANO), REF, Choice.PRESERVE)
    pending.set_fix(session, deck, FIX)
    pending.save_pending(session, deck, "two")
    assert pending.load_pending(session, deck) == "two"
    assert pending.load_choices(session, deck) == {}
    assert pending.load_fixes(session, deck) == ()


def test_replace_stage_keeps_choices(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db)
    with pytest.raises(LookupError, match="no pending review"):
        pending.replace_stage(session, deck, "x")
    pending.save_pending(session, deck, "one")
    pending.set_choice(session, deck, PlanKey(KANO), REF, Choice.PRESERVE)
    pending.replace_stage(session, deck, "two")
    assert pending.load_pending(session, deck) == "two"
    assert pending.load_choices(session, deck) == {
        (PlanKey(KANO), REF): Choice.PRESERVE
    }


def test_delete_pending_and_no_pending(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db)
    assert pending.load_pending(session, deck) is None
    pending.save_pending(session, deck, "x")
    pending.set_choice(session, deck, PlanKey(KANO), REF, Choice.FOLLOW)
    pending.delete_pending(session, deck)
    assert pending.load_pending(session, deck) is None
    assert pending.load_choices(session, deck) == {}


def test_a_pending_review_does_not_touch_the_deck(
    session: Session, card_db: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    deck = new_deck(session, card_db)
    stamp = deck.modified_at
    monkeypatch.setattr(repo, "_now", lambda: dt.datetime(2030, 1, 1, tzinfo=dt.UTC))
    pending.save_pending(session, deck, "x")
    pending.set_choice(session, deck, PlanKey(KANO), REF, Choice.FOLLOW)
    assert deck.modified_at == stamp


def test_everything_goes_with_the_deck(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db)
    pending.save_pending(session, deck, "x")
    pending.set_choice(session, deck, PlanKey(KANO), REF, Choice.FOLLOW)
    pending.set_fix(session, deck, FIX)
    pending.set_core(session, deck, KANO, core=True)
    other = new_deck(session, card_db, name="Other")
    pending.save_pending(session, other, "y")
    repo.delete_deck(session, deck)
    for table in (PendingReviewRow, PendingChoiceRow, PendingFixRow, PendingCoreRow):
        rows = session.exec(select(table)).all()
        assert all(row.deck_id == deck_id(other) for row in rows)
    assert len(session.exec(select(PendingReviewRow)).all()) == 1


def test_deck_must_be_loaded_in_the_session(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    with (
        Session(session.get_bind()) as other,
        pytest.raises(ValueError, match="not loaded"),
    ):
        pending.save_pending(other, deck, "x")


def test_core_answers_round_trip_and_clear(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    pending.save_pending(session, deck, "x")
    pending.set_core(session, deck, KANO, core=True)
    pending.set_core(session, deck, KANO, core=False)

    assert pending.load_core(session, deck) == {KANO: False}

    pending.delete_pending(session, deck)

    assert pending.load_core(session, deck) == {}
