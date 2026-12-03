"""Tests for recording the sideboard cards a sync adds (#130)."""

import dataclasses
from collections import Counter
from datetime import date
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes import new_cards
from fab_sideboard_companion.changes.review import (
    Answers,
    Applied,
    Pending,
    choose,
    discard_pending,
    open_review,
    submit_sync,
)
from fab_sideboard_companion.changes.review_apply import apply_review
from fab_sideboard_companion.changes.sync_stage import stage_hero_change, stage_sync
from fab_sideboard_companion.changes.sync_target import SyncTarget
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Choice, EquipZone, Pitch
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.rules import (
    AddCut,
    HeroScope,
    Rule,
    TagSwap,
    ZoneChange,
)
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine.deck_resolution import LoadoutChoiceNeededError
from fab_sideboard_companion.store import new_cards as stored
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.repo import LeftOutCard, LeftOutReason
from tests.changes.test_sync import (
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

    from fab_sideboard_companion.changes.sync_stage import StagedSync

TODAY = date(2026, 12, 3)
OPPONENT = CardKey(GRAVY.name)
FLARE = CardKey("Aether Flare", Pitch.RED)
LIGHTNING = CardKey("Ball Lightning", Pitch.RED)
HEAD = CardKey("Teklo Base Head")
ANOTHOS = CardKey("Anothos")
RULE_ID = "01968a2e-4c1d-7a3b-9f00-0123456789aa"


@pytest.fixture(scope="module")
def db(card_db: CardDatabase) -> CardDatabase:
    return CardDatabase({card.key: card for card in card_db}, version=VERSION)


def saved_deck(session: Session, db: CardDatabase) -> int:
    deck_id = make_deck(session, db, "Deck")
    deck = repo.get_deck(session, deck_id)
    repo.update_deck(session, deck, card_db_version=VERSION)
    plans.create_matchup(session, deck, Matchup(hero=OPPONENT))
    session.commit()
    return deck_id


def rule(action: object) -> Rule:
    return Rule(
        id=RULE_ID, scope=HeroScope(hero=OPPONENT), actions=(action,), priority=0
    )


def sync(
    session: Session,
    db: CardDatabase,
    deck_id: int,
    side: dict[CardKey, int],
    *,
    sink: int = 3,
) -> Applied | Pending:
    """Sync the test deck with ``side`` in the sideboard and ``sink`` in main."""
    lines = DECK_CARDS
    lines += "".join(f"\n{count}x {key}" for key, count in side.items())
    moved = 3 - sink
    staged = stage_sync(session, db, text_parsed(db, cards=lines), SyncTarget(deck_id))
    final = DeckList(
        DORINTHEA,
        db,
        main={SINK: sink, STEELBLADE: 2, HALA: 1, BLOOD: 2},
        side_cards=side | ({SINK: moved} if moved > 0 else {}),
        default_loadout={TALISHAR: 1},
    )
    outcome = submit_sync(session, db, staged, Answers(decklist=final), today=TODAY)
    session.commit()
    return outcome


def recorded(session: Session, deck_id: int) -> list[CardKey]:
    deck = repo.get_deck(session, deck_id)
    return [card.key for card in stored.list_new_cards(session, deck)]


def save_rule(session: Session, deck_id: int, action: object) -> None:
    plans.save_rule(session, repo.get_deck(session, deck_id), rule(action))
    session.commit()


def test_applied_sync_records(session: Session, db: CardDatabase) -> None:
    deck_id = saved_deck(session, db)

    assert isinstance(sync(session, db, deck_id, {FLARE: 1}), Applied)

    assert recorded(session, deck_id) == [FLARE]


def test_review_records_on_apply(session: Session, db: CardDatabase) -> None:
    deck_id = saved_deck(session, db)
    save_rule(session, deck_id, AddCut(key=BLOOD, delta=-1))

    # Blood moves to the sideboard, which the rule cuts; FLARE is not involved.
    lines = DECK_CARDS + f"\n1x {FLARE}"
    staged = stage_sync(session, db, text_parsed(db, cards=lines), SyncTarget(deck_id))
    final = DeckList(
        DORINTHEA,
        db,
        main={SINK: 3, STEELBLADE: 2, HALA: 1, BLOOD: 1},
        side_cards={BLOOD: 1, FLARE: 1},
        default_loadout={TALISHAR: 1},
    )
    outcome = submit_sync(session, db, staged, Answers(decklist=final), today=TODAY)
    session.commit()

    assert isinstance(outcome, Pending)
    assert recorded(session, deck_id) == []
    apply_review(session, db, deck_id, today=TODAY)
    assert recorded(session, deck_id) == [FLARE]


def test_discarded_review_records_nothing(session: Session, db: CardDatabase) -> None:
    deck_id = saved_deck(session, db)
    save_rule(session, deck_id, AddCut(key=FLARE, delta=1))

    assert isinstance(sync(session, db, deck_id, {FLARE: 1}), Pending)
    discard_pending(session, deck_id)

    assert recorded(session, deck_id) == []


@pytest.mark.parametrize(
    ("choice", "expected"), [(Choice.FOLLOW, []), (Choice.PRESERVE, [FLARE])]
)
def test_the_saved_result_decides(
    session: Session, db: CardDatabase, choice: Choice, expected: list[CardKey]
) -> None:
    # Held after the review: not recorded. Preserved away: recorded.
    deck_id = saved_deck(session, db)
    deck = repo.get_deck(session, deck_id)
    tags = DeckTags().add_role_tag(BLOOD, "slow").add_role_tag(FLARE, "wall")
    plans.save_tags(session, deck, tags)
    # Without FLARE the swap only cuts: the new card fills its shortfall.
    save_rule(session, deck_id, TagSwap(cut_tag="slow", add_tag="wall", count=1))
    assert isinstance(sync(session, db, deck_id, {FLARE: 1}), Pending)
    review = open_review(session, db, deck_id, today=TODAY)
    (effect,) = [e for e in review.analysis.causes if e.matchups]
    choose(session, review, effect.cause, PlanKey(OPPONENT), choice)

    apply_review(session, db, deck_id, today=TODAY)

    assert recorded(session, deck_id) == expected


def test_replacement_not_recorded(session: Session, db: CardDatabase) -> None:
    deck_id = saved_deck(session, db)
    sync(session, db, deck_id, {FLARE: 1})
    deck = repo.get_deck(session, deck_id)
    tags = DeckTags().add_role_tag(FLARE, "wall").add_role_tag(LIGHTNING, "wall")
    plans.save_tags(session, deck, tags.add_role_tag(BLOOD, "slow"))
    save_rule(session, deck_id, TagSwap(cut_tag="slow", add_tag="wall", count=1))

    # FLARE leaves, LIGHTNING takes its pick.
    assert isinstance(sync(session, db, deck_id, {LIGHTNING: 1}), Pending)
    apply_review(session, db, deck_id, today=TODAY)

    assert recorded(session, deck_id) == []


def test_pruned(session: Session, db: CardDatabase) -> None:
    deck_id = saved_deck(session, db)
    sync(session, db, deck_id, {FLARE: 1})

    assert isinstance(sync(session, db, deck_id, {LIGHTNING: 1}), Applied)

    assert recorded(session, deck_id) == [LIGHTNING]


def test_pruned_by_review(session: Session, db: CardDatabase) -> None:
    deck_id = saved_deck(session, db)
    sync(session, db, deck_id, {FLARE: 1})
    save_rule(session, deck_id, AddCut(key=BLOOD, delta=-1))

    assert isinstance(sync(session, db, deck_id, {}, sink=2), Pending)
    assert recorded(session, deck_id) == [FLARE]
    apply_review(session, db, deck_id, today=TODAY)

    assert recorded(session, deck_id) == []


def test_not_new(session: Session, db: CardDatabase) -> None:
    fresh = stage_sync(session, db, text_parsed(db, link=None), SyncTarget())
    created = submit_sync(session, db, fresh, today=TODAY)
    assert isinstance(created, Applied)
    assert recorded(session, created.result.deck_id) == []
    deck_id = saved_deck(session, db)

    # Sink Below only moves from main to the sideboard.
    sync(session, db, deck_id, {}, sink=2)

    assert recorded(session, deck_id) == []


def staged_with_flare(session: Session, db: CardDatabase, deck_id: int) -> StagedSync:
    lines = DECK_CARDS + f"\n1x {FLARE}"
    return stage_sync(session, db, text_parsed(db, cards=lines), SyncTarget(deck_id))


def side_flare(db: CardDatabase) -> DeckList:
    return DeckList(DORINTHEA, db, main={SINK: 3}, side_cards={FLARE: 1})


def record(
    session: Session, db: CardDatabase, deck_id: int, staged: StagedSync
) -> None:
    assert staged.before is not None
    assert staged.before.deck_id == deck_id
    new_cards.record(session, db, staged, side_flare(db), today=TODAY)


def test_left_out_not_new(session: Session, db: CardDatabase) -> None:
    deck_id = saved_deck(session, db)
    left = LeftOutCard(FLARE, repo.DeckZone.SIDE_CARDS, 1, LeftOutReason.MISSING, "x")
    staged = dataclasses.replace(
        staged_with_flare(session, db, deck_id), left_out=(left,)
    )

    record(session, db, deck_id, staged)

    assert recorded(session, deck_id) == []


def test_choice_needed_records_all(
    session: Session, db: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    deck_id = saved_deck(session, db)

    def needs_choice(*_args: object, **_kwargs: object) -> None:
        msg = "choose"
        raise LoadoutChoiceNeededError(msg)

    monkeypatch.setattr(new_cards, "resolve_all", needs_choice)
    record(session, db, deck_id, staged_with_flare(session, db, deck_id))

    assert recorded(session, deck_id) == [FLARE]


def test_hero_change_clears(session: Session, db: CardDatabase) -> None:
    deck_id = saved_deck(session, db)
    sync(session, db, deck_id, {FLARE: 1})
    parsed = text_parsed(
        db, hero=GRAVY.name, fmt="Silver Age", link="01ARZ3NDEKTSV4RRFFQ69G5FAW"
    )
    staged = stage_hero_change(session, db, parsed, SyncTarget(deck_id))

    submit_sync(session, db, staged, today=TODAY)

    assert recorded(session, deck_id) == []


def sync_head(session: Session, db: CardDatabase, deck_id: int) -> Applied | Pending:
    """Sync the test deck with ``HEAD`` added as sideboard equipment."""
    arena = chr(10).join((f"1x {TALISHAR}", f"1x {HEAD}"))
    staged = stage_sync(session, db, text_parsed(db, arena=arena), SyncTarget(deck_id))
    final = DeckList(
        DORINTHEA,
        db,
        main={SINK: 3, STEELBLADE: 2, HALA: 1, BLOOD: 2},
        default_loadout={TALISHAR: 1},
        side_equipment={HEAD: 1},
    )
    outcome = submit_sync(session, db, staged, Answers(decklist=final), today=TODAY)
    session.commit()
    return outcome


def test_new_equipment_recorded(session: Session, db: CardDatabase) -> None:
    deck_id = saved_deck(session, db)

    assert isinstance(sync_head(session, db, deck_id), Applied)

    assert recorded(session, deck_id) == [HEAD]


def test_worn_equipment_not_recorded(session: Session, db: CardDatabase) -> None:
    deck_id = saved_deck(session, db)
    save_rule(session, deck_id, ZoneChange(zone=EquipZone.HEAD, item=HEAD))
    assert isinstance(sync_head(session, db, deck_id), Pending)
    review = open_review(session, db, deck_id, today=TODAY)
    (effect,) = [e for e in review.analysis.causes if e.matchups]
    choose(session, review, effect.cause, PlanKey(OPPONENT), Choice.FOLLOW)

    apply_review(session, db, deck_id, today=TODAY)

    assert recorded(session, deck_id) == []


def test_new_spare_equipment_recorded(session: Session, db: CardDatabase) -> None:
    # Without a split every arena card is main equipment; the weapon the loadout
    # choice leaves out is a new sideboard card.
    deck_id = saved_deck(session, db)
    arena = chr(10).join((f"1x {TALISHAR}", f"1x {ANOTHOS}"))
    staged = stage_sync(session, db, text_parsed(db, arena=arena), SyncTarget(deck_id))
    final = DeckList(
        DORINTHEA,
        db,
        main={SINK: 3, STEELBLADE: 2, HALA: 1, BLOOD: 2},
        default_loadout={TALISHAR: 1, ANOTHOS: 1},
    )
    answers = Answers(decklist=final, loadout_choice=Counter({TALISHAR: 1}))

    outcome = submit_sync(session, db, staged, answers, today=TODAY)

    assert isinstance(outcome, Applied)
    assert recorded(session, deck_id) == [ANOTHOS]
