"""Tests for the staged sync review: submit, open, choices, fixes and apply."""

import dataclasses
from datetime import date
from typing import TYPE_CHECKING

import pytest
from sqlmodel import Session

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes import review_apply
from fab_sideboard_companion.changes.breaks import FixKind
from fab_sideboard_companion.changes.change_log import (
    CardDataEntry,
    add_entry,
    read_log,
)
from fab_sideboard_companion.changes.preserve import NO_PROGRESS
from fab_sideboard_companion.changes.review import (
    Answers,
    Applied,
    NoPendingReviewError,
    Pending,
    PendingUnreadableError,
    ReviewPendingError,
    cause_ref,
    choose,
    choose_fix,
    discard_pending,
    open_review,
    submit_sync,
)
from fab_sideboard_companion.changes.review_apply import (
    ReviewIncompleteError,
    apply_review,
)
from fab_sideboard_companion.changes.sync_stage import (
    StaleSyncError,
    stage_hero_change,
    stage_sync,
)
from fab_sideboard_companion.changes.sync_target import SyncTarget
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Choice, FlagLevel, LogKind
from fab_sideboard_companion.domain.flags import Flag
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.rules import GENERAL, AddCut, Condition, Rule
from fab_sideboard_companion.store import pending, plans, repo, resolution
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
    from fab_sideboard_companion.changes.sync_stage import StagedSync
    from fab_sideboard_companion.engine.deck_resolution import MatchupResult

TODAY = date(2026, 12, 1)
OPPONENT = CardKey(GRAVY.name)
RULE_ID = "01968a2e-4c1d-7a3b-9f00-0123456789aa"
LESS_BLOOD = DECK_CARDS.replace("2x Blood on Her Hands (yellow)\n", "")


@pytest.fixture(scope="module")
def db(card_db: CardDatabase) -> CardDatabase:
    return CardDatabase({card.key: card for card in card_db}, version=VERSION)


def saved_deck(session: Session, db: CardDatabase, *, matchup: bool = True) -> int:
    """Return a saved deck (current card data) with one matchup, as the app has it."""
    deck_id = make_deck(session, db, "Deck")
    deck = repo.get_deck(session, deck_id)
    repo.update_deck(session, deck, card_db_version=VERSION)
    if matchup:
        plans.create_matchup(session, deck, Matchup(hero=OPPONENT))
    session.commit()
    return deck_id


def stage(session: Session, db: CardDatabase, deck_id: int, cards: str) -> StagedSync:
    return stage_sync(session, db, text_parsed(db, cards=cards), SyncTarget(deck_id))


def moved_split(db: CardDatabase, *, blood: int = 2) -> Answers:
    """Answers moving one Sink Below from main to the sideboard."""
    return Answers(
        decklist=DeckList(
            DORINTHEA,
            db,
            main={SINK: 2, STEELBLADE: 2, HALA: 1} | ({BLOOD: blood} if blood else {}),
            side_cards={SINK: 1},
            default_loadout={TALISHAR: 1},
        )
    )


def match_deck(session: Session, db: CardDatabase, deck_id: int) -> MatchupResult:
    return resolution.resolve_matchup(session, deck_id, OPPONENT, db, today=TODAY)


def submit_moved(session: Session, db: CardDatabase, deck_id: int) -> Pending:
    staged = stage(session, db, deck_id, DECK_CARDS)
    outcome = submit_sync(session, db, staged, moved_split(db), today=TODAY)
    assert isinstance(outcome, Pending)
    session.commit()
    return outcome


def test_sync_that_changes_no_matchup_applies_at_once(
    session: Session, db: CardDatabase
) -> None:
    deck_id = saved_deck(session, db, matchup=False)
    staged = stage(session, db, deck_id, LESS_BLOOD)
    outcome = submit_sync(session, db, staged, today=TODAY)
    assert isinstance(outcome, Applied)
    deck = repo.get_deck(session, deck_id)
    assert pending.load_pending(session, deck) is None
    (entry,) = read_log(session, deck)
    assert entry.entry.kind == "sync"
    assert entry.entry.changes  # the diff lines


def test_matchups_use_last_approved_while_pending(
    session: Session, db: CardDatabase
) -> None:
    deck_id = saved_deck(session, db)
    before = match_deck(session, db, deck_id)
    versions = repo.latest_version_id(session, repo.get_deck(session, deck_id))
    submit_moved(session, db, deck_id)
    after = match_deck(session, db, deck_id)
    assert after.resolved.config == before.resolved.config
    deck = repo.get_deck(session, deck_id)
    assert repo.latest_version_id(session, deck) == versions
    assert pending.load_pending(session, deck) is not None
    assert read_log(session, deck) == []  # nothing approved yet
    with pytest.raises(ReviewPendingError):
        submit_sync(
            session,
            db,
            stage(session, db, deck_id, DECK_CARDS),
            moved_split(db),
            today=TODAY,
        )


def test_review_shows_the_causes_and_survives_a_new_session(
    session: Session, db: CardDatabase
) -> None:
    deck_id = saved_deck(session, db)
    submit_moved(session, db, deck_id)
    with Session(session.get_bind()) as other:
        review = open_review(other, db, deck_id, today=TODAY)
    assert [m.after.matchup.hero for m in review.analysis.reviewed] == [OPPONENT]
    (effect,) = [e for e in review.analysis.causes if e.matchups]
    assert effect.cause.default_choice is Choice.PRESERVE
    assert review.choice_of(effect.cause, OPPONENT) is Choice.PRESERVE
    (result,) = review.preserved
    assert result.reached
    assert cause_ref(effect.cause) == cause_ref(effect.cause)


def test_apply_writes_version_and_log(session: Session, db: CardDatabase) -> None:
    deck_id = saved_deck(session, db)
    before = match_deck(session, db, deck_id)
    submit_moved(session, db, deck_id)
    outcome = apply_review(session, db, deck_id, today=TODAY)
    session.commit()
    assert outcome.result.version_added
    deck = repo.get_deck(session, deck_id)
    assert pending.load_pending(session, deck) is None
    assert pending.load_choices(session, deck) == {}
    # Preserve froze the old deck: the matchup resolves as before the sync.
    assert match_deck(session, db, deck_id).resolved.config == before.resolved.config
    assert plans.list_rules(session, deck)  # the frozen hero rule
    (entry,) = read_log(session, deck)
    (logged,) = entry.entry.matchups  # type: ignore[union-attr]
    assert logged.hero == OPPONENT
    assert logged.causes[0].choice is Choice.PRESERVE


def test_follow_changes_the_matchup(session: Session, db: CardDatabase) -> None:
    deck_id = saved_deck(session, db)
    before = match_deck(session, db, deck_id)
    submit_moved(session, db, deck_id)
    review = open_review(session, db, deck_id, today=TODAY)
    (effect,) = [e for e in review.analysis.causes if e.matchups]
    choose(session, review, effect.cause, OPPONENT, Choice.FOLLOW)
    apply_review(session, db, deck_id, today=TODAY)
    deck = repo.get_deck(session, deck_id)
    assert plans.list_rules(session, deck) == ()
    assert match_deck(session, db, deck_id).resolved.config != before.resolved.config


def test_a_choice_the_review_does_not_offer_is_refused(
    session: Session, db: CardDatabase
) -> None:
    deck_id = saved_deck(session, db)
    submit_moved(session, db, deck_id)
    review = open_review(session, db, deck_id, today=TODAY)
    (effect,) = [e for e in review.analysis.causes if e.matchups]
    with pytest.raises(ValueError, match="not offered"):
        choose(session, review, effect.cause, CardKey("Nobody"), Choice.FOLLOW)


def test_stale_review_is_refused_and_a_discard_clears_it(
    session: Session, db: CardDatabase
) -> None:
    deck_id = saved_deck(session, db)
    submit_moved(session, db, deck_id)
    deck = repo.get_deck(session, deck_id)
    repo.set_link(session, deck, "01ARZ3NDEKTSV4RRFFQ69G5FAW")
    session.commit()
    with pytest.raises(StaleSyncError):
        open_review(session, db, deck_id, today=TODAY)
    discard_pending(session, deck_id)
    with pytest.raises(NoPendingReviewError):
        open_review(session, db, deck_id, today=TODAY)


def test_unreadable_stage_is_refused(session: Session, db: CardDatabase) -> None:
    deck_id = saved_deck(session, db)
    pending.save_pending(session, repo.get_deck(session, deck_id), '{"old": 1}')
    with pytest.raises(PendingUnreadableError):
        open_review(session, db, deck_id, today=TODAY)


def test_card_data_update_restages_the_review(
    session: Session, db: CardDatabase
) -> None:
    deck_id = saved_deck(session, db)
    submit_moved(session, db, deck_id)
    newer = CardDatabase({card.key: card for card in db}, version="sample-2")
    deck = repo.get_deck(session, deck_id)
    repo.set_card_db_version(session, deck, "sample-2")  # apply_card_data moves it
    session.commit()
    review = open_review(session, newer, deck_id, today=TODAY)
    assert review.staged.card_db_version == "sample-2"
    stored = pending.load_pending(session, deck) or ""
    assert '"card_db_version":"sample-2"' in stored
    apply_review(session, newer, deck_id, today=TODAY)
    assert repo.get_deck(session, deck_id).card_db_version == "sample-2"


def test_apply_refuses_a_preserve_error_and_writes_nothing(
    session: Session, db: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    deck_id = saved_deck(session, db)
    submit_moved(session, db, deck_id)
    opened = open_review(session, db, deck_id, today=TODAY)
    (result,) = opened.preserved
    broken = dataclasses.replace(
        opened, preserved=(dataclasses.replace(result, error=_flag()),)
    )
    monkeypatch.setattr(review_apply, "open_review", lambda *_a, **_k: broken)
    with pytest.raises(ReviewIncompleteError, match="Gravy"):
        apply_review(session, db, deck_id, today=TODAY)
    deck = repo.get_deck(session, deck_id)
    assert pending.load_pending(session, deck) is not None
    assert read_log(session, deck) == []


def _flag() -> Flag:
    return Flag.create(FlagLevel.ERROR, NO_PROGRESS, "stuck", str(OPPONENT))


def broken_rule() -> Rule:
    return Rule(
        id=RULE_ID,
        name="Cut Blood",
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"aggro"})),
        actions=(AddCut(key=BLOOD, delta=-1),),
        priority=0,
    )


def test_dropping_a_broken_rule_removes_it_and_its_disabled_entries(
    session: Session, db: CardDatabase
) -> None:
    deck_id = saved_deck(session, db)
    deck = repo.get_deck(session, deck_id)
    plans.save_rule(session, deck, broken_rule())
    plans.save_matchup(
        session, deck, Matchup(hero=OPPONENT, disabled_rule_ids=frozenset({RULE_ID}))
    )
    session.commit()
    staged = stage(session, db, deck_id, LESS_BLOOD)
    outcome = submit_sync(session, db, staged, today=TODAY)
    assert isinstance(outcome, Pending)
    review = open_review(session, db, deck_id, today=TODAY)
    (found,) = [b for b in review.offered if b.rule.id == RULE_ID]
    drop = next(f for f in found.fixes if f.kind is FixKind.DROP)
    choose_fix(session, review, RULE_ID, found.card, drop)
    apply_review(session, db, deck_id, today=TODAY)
    assert plans.list_rules(session, deck) == ()
    assert plans.get_matchup(session, deck, OPPONENT) == Matchup(hero=OPPONENT)
    (applied_fix,) = read_log(session, deck)[0].entry.fixes  # type: ignore[union-attr]
    assert applied_fix.fix is FixKind.DROP


def test_a_break_without_a_reviewed_matchup_is_logged_as_open(
    session: Session, db: CardDatabase
) -> None:
    deck_id = saved_deck(session, db, matchup=False)
    deck = repo.get_deck(session, deck_id)
    plans.save_rule(session, deck, broken_rule())
    session.commit()
    outcome = submit_sync(
        session, db, stage(session, db, deck_id, LESS_BLOOD), today=TODAY
    )
    assert isinstance(outcome, Applied)
    (entry,) = read_log(session, deck)
    assert [b.rule for b in entry.entry.open_breaks] == ["Cut Blood"]  # type: ignore[union-attr]
    assert plans.list_rules(session, deck) == (broken_rule(),)  # the rule stays


def test_fix_and_explicit_preserve_in_one_review(
    session: Session, db: CardDatabase
) -> None:
    """A fix that changes a matchup's causes never leaves a choice that raises."""
    deck_id = saved_deck(session, db)
    deck = repo.get_deck(session, deck_id)
    plans.save_rule(session, deck, broken_rule())
    session.commit()
    outcome = submit_sync(
        session,
        db,
        stage(session, db, deck_id, LESS_BLOOD),
        moved_split(db, blood=0),
        today=TODAY,
    )
    assert isinstance(outcome, Pending)
    review = open_review(session, db, deck_id, today=TODAY)
    for effect in review.analysis.causes:
        for change in effect.matchups:
            hero = change.before.matchup.hero
            if Choice.PRESERVE in review.report.choices_for(effect.cause, hero):
                choose(session, review, effect.cause, hero, Choice.PRESERVE)
    (found,) = [b for b in review.offered if b.rule.id == RULE_ID]
    choose_fix(session, review, RULE_ID, found.card, found.fixes[0])
    choose_fix(session, review, "no-such-rule", found.card, None)  # clearing is a no-op
    again = open_review(session, db, deck_id, today=TODAY)
    assert [a.fix.kind for a in again.fixes] == [found.fixes[0].kind]
    apply_review(session, db, deck_id, today=TODAY)
    entry = read_log(session, deck)[0].entry
    assert [f.fix for f in entry.fixes] == [found.fixes[0].kind]  # type: ignore[union-attr]


def test_hero_change_and_new_deck_apply_at_once_without_a_review(
    session: Session, db: CardDatabase
) -> None:
    deck_id = saved_deck(session, db)
    parsed = text_parsed(
        db, hero=GRAVY.name, fmt="Silver Age", link="01ARZ3NDEKTSV4RRFFQ69G5FAW"
    )
    staged = stage_hero_change(session, db, parsed, SyncTarget(deck_id))
    outcome = submit_sync(session, db, staged, today=TODAY)
    assert isinstance(outcome, Applied)
    deck = repo.get_deck(session, deck_id)
    assert deck.hero_key == GRAVY
    assert pending.load_pending(session, deck) is None
    assert len(read_log(session, deck)) == 1
    fresh = stage_sync(session, db, text_parsed(db, link=None), SyncTarget())
    created = submit_sync(session, db, fresh, today=TODAY)
    assert isinstance(created, Applied)
    new_deck = repo.get_deck(session, created.result.deck_id)
    assert len(read_log(session, new_deck)) == 1


def test_unreadable_log_rows_are_skipped(session: Session, db: CardDatabase) -> None:
    deck = repo.get_deck(session, saved_deck(session, db))
    pending.add_log_entry(session, deck, LogKind.SYNC, '{"kind": "sync", "gone": 1}')
    add_entry(
        session, deck, CardDataEntry(from_version=None, to_version="v2", lines=("x",))
    )
    assert [e.entry.kind for e in read_log(session, deck)] == ["card_data"]
