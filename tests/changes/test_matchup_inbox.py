"""Tests for the automatic Fabrary matchup import and its stored entries."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.changes import matchup_inbox
from fab_sideboard_companion.changes.matchup_import import (
    HeroAnswer,
    MatchupImportError,
)
from fab_sideboard_companion.changes.matchup_inbox import EntryAnswer
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import PlanKind
from fab_sideboard_companion.domain.matchup import PlanKey
from fab_sideboard_companion.store import fabrary_inbox, pending, plans
from tests.changes.matchup_inbox_helpers import (
    BRAVO,
    GRAVY,
    SINK,
    block,
    change,
    make_deck,
    sample_db,
)

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.changes.matchup_inbox import AutoImportResult
    from fab_sideboard_companion.store.models import Deck


@pytest.fixture(scope="module")
def db(card_db: CardDatabase) -> CardDatabase:
    return sample_db(card_db)


def heroes(session: Session, deck: Deck) -> set[CardKey]:
    return {m.hero for m in plans.list_matchups(session, deck)}


def arrive(
    session: Session, db: CardDatabase, deck: Deck, *names: str
) -> AutoImportResult | None:
    matchup_inbox.hold(session, deck, [block(name) for name in names])
    return matchup_inbox.release_held(session, db, deck)


def entry_names(session: Session, deck: Deck) -> list[str]:
    return [e.name for e in fabrary_inbox.list_entries(session, deck)]


def test_new_deck_imports_mapped(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)

    result = arrive(session, db, deck, "Bravo", "Gravy Bones")

    assert result is not None
    assert set(result.created) == {PlanKey(BRAVO), PlanKey(GRAVY)}
    assert result.waiting == ()
    assert heroes(session, deck) == {BRAVO, GRAVY}
    assert fabrary_inbox.list_entries(session, deck, held=True) == []


def test_unclear_matchups_wait(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)

    result = arrive(session, db, deck, "Bravo", "Aggro")

    assert result is not None
    assert result.created == (PlanKey(BRAVO),)
    assert result.waiting == ("Aggro",)
    assert entry_names(session, deck) == ["Aggro"]
    assert heroes(session, deck) == {BRAVO}


def test_clash_names_both_wait(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)

    result = arrive(session, db, deck, "Bravo", "Bravo, Star of the Show")

    assert result is not None
    assert result.created == ()
    assert set(result.waiting) == {"Bravo", "Bravo, Star of the Show"}
    assert heroes(session, deck) == set()


def test_stored_entry_not_auto_created(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)
    arrive(session, db, deck, "Bravo", "Bravo, Star of the Show")
    matchup_inbox.skip_entry(session, deck, "Bravo, Star of the Show")

    inbox = matchup_inbox.inbox_stage(session, db, deck)

    assert heroes(session, deck) == set()
    assert inbox.staged is not None
    (question,) = inbox.staged.hero_questions
    assert question.name == "Bravo"
    assert question.preselected == (BRAVO,)


def test_resolve_entry(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)
    arrive(session, db, deck, "Aggro")
    inbox = matchup_inbox.inbox_stage(session, db, deck)
    assert inbox.staged is not None

    result = matchup_inbox.resolve_entry(
        session,
        db,
        inbox.staged,
        EntryAnswer("Aggro", HeroAnswer(heroes=(BRAVO, GRAVY)), {}),
    )

    assert set(result.created) == {PlanKey(BRAVO), PlanKey(GRAVY)}
    assert entry_names(session, deck) == []
    assert heroes(session, deck) == {BRAVO, GRAVY}


def test_resolve_needs_heroes(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)
    arrive(session, db, deck, "Aggro")
    inbox = matchup_inbox.inbox_stage(session, db, deck)
    assert inbox.staged is not None

    with pytest.raises(MatchupImportError):
        matchup_inbox.resolve_entry(
            session, db, inbox.staged, EntryAnswer("Aggro", HeroAnswer(), {})
        )


def test_skip_entry(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)
    arrive(session, db, deck, "Aggro")

    matchup_inbox.skip_entry(session, deck, "Aggro")

    assert entry_names(session, deck) == []


def test_skipped_name_stays_skipped(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)
    arrive(session, db, deck, "Aggro")
    matchup_inbox.skip_entry(session, deck, "Aggro")

    result = arrive(session, db, deck, "Aggro", "Bravo")

    assert result is not None
    assert [s.name for s in result.skipped] == ["Aggro"]
    assert result.created == (PlanKey(BRAVO),)
    assert entry_names(session, deck) == []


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
    assert len(fabrary_inbox.list_entries(session, deck, held=True)) == 1
    pending.delete_pending(session, deck)
    result = matchup_inbox.release_held(session, db, deck)
    assert result is not None
    assert result.created == (PlanKey(BRAVO),)


def test_discard_drops_held_keeps_entry(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)
    arrive(session, db, deck, "Aggro")
    before = fabrary_inbox.list_entries(session, deck)
    pending.save_pending(session, deck, "{}")
    matchup_inbox.hold(session, deck, [block("Aggro", note="newer")])

    matchup_inbox.drop_held(session, deck)

    assert fabrary_inbox.list_entries(session, deck) == before
    assert fabrary_inbox.list_entries(session, deck, held=True) == []


def test_entry_replaced_not_dropped(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)
    arrive(session, db, deck, "Aggro", "Zyx")

    matchup_inbox.hold(session, deck, [block("Aggro", note="newer")])
    matchup_inbox.release_held(session, db, deck)

    entries = {e.name: e for e in fabrary_inbox.list_entries(session, deck)}
    assert set(entries) == {"Aggro", "Zyx"}
    assert "newer" in entries["Aggro"].matchup_json


def test_failed_matchup_becomes_problem_entry(
    session: Session, db: CardDatabase
) -> None:
    deck = make_deck(session, db)
    broken = block("Aggro", change(+1, CardKey("Not In This Deck")))
    matchup_inbox.hold(session, deck, [broken, block("Bravo")])

    result = matchup_inbox.release_held(session, db, deck)

    assert result is not None
    assert result.created == (PlanKey(BRAVO),)
    assert result.waiting == ("Aggro",)
    (entry,) = fabrary_inbox.list_entries(session, deck)
    assert entry.name == "Aggro"
    assert entry.problem
    inbox = matchup_inbox.inbox_stage(session, db, deck)
    assert inbox.staged is None
    assert [name for name, _ in inbox.problems] == ["Aggro"]
    assert SINK  # the swap lines are valid; only the unknown card is not


def test_entry_with_a_taken_plan_stays_listed(
    session: Session, db: CardDatabase
) -> None:
    deck = make_deck(session, db)
    arrive(session, db, deck, "Bravo", "Bravo, Star of the Show")
    first = matchup_inbox.inbox_stage(session, db, deck)
    assert first.staged is not None
    matchup_inbox.resolve_entry(
        session, db, first.staged, EntryAnswer("Bravo", HeroAnswer((BRAVO,)), {})
    )

    inbox = matchup_inbox.inbox_stage(session, db, deck)

    assert inbox.staged is not None
    (question,) = inbox.staged.hero_questions
    assert question.name == "Bravo, Star of the Show"
    assert question.preselected == ()
    assert inbox.count == 1


def test_inbox_keeps_mapped_variant_as_question(
    session: Session, db: CardDatabase
) -> None:
    deck = make_deck(session, db)
    arrive(session, db, deck, "Bravo: Anthony", "Bravo anthony")
    matchup_inbox.skip_entry(session, deck, "Bravo anthony")

    inbox = matchup_inbox.inbox_stage(session, db, deck)

    assert heroes(session, deck) == set()
    assert inbox.staged is not None
    (question,) = inbox.staged.hero_questions
    assert question.preselected == (BRAVO,)
    assert (question.kind, question.variant_name, question.name_guess) == (
        PlanKind.CUSTOM,
        "Anthony",
        "Anthony",
    )
