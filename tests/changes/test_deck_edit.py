"""Tests for editing a saved deck's split and loadout."""

import json
from collections import Counter
from datetime import date
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes import review
from fab_sideboard_companion.changes.core_suggestions import CoreSuggestion, CoreWhy
from fab_sideboard_companion.changes.deck_edit import edited, stage_edit
from fab_sideboard_companion.changes.review import (
    Answers,
    Applied,
    Pending,
    open_review,
    submit_sync,
)
from fab_sideboard_companion.changes.review_apply import apply_review
from fab_sideboard_companion.changes.sync_stage import StagedChange, StaleSyncError
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import EquipZone, PdfSplitMode
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.rules import HeroScope, Rule
from fab_sideboard_companion.store import pending, plans, repo
from fab_sideboard_companion.store.models import decode_choice, decode_modular_zones
from fab_sideboard_companion.store.resolution import resolve_all
from tests.changes.deck_edit_helpers import saved_deck
from tests.changes.sync_helpers import (
    BLOOD,
    DORINTHEA,
    GRAVY,
    HALA,
    PARRY,
    SINK,
    STEELBLADE,
    TALISHAR,
    VERSION,
    make_deck,
)
from tests.factories import swap_lines

if TYPE_CHECKING:
    from sqlmodel import Session


TODAY = date(2026, 12, 1)


@pytest.fixture(scope="module")
def db(card_db: CardDatabase) -> CardDatabase:
    return CardDatabase({card.key: card for card in card_db}, version=VERSION)


def moved(db: CardDatabase, base: DeckList) -> DeckList:
    return DeckList(
        base.hero,
        db,
        main=base.main - Counter({SINK: 1}),
        side_cards={SINK: 1},
        default_loadout=base.default_loadout,
    )


def test_an_untouched_edit_is_empty(session: Session, db: CardDatabase) -> None:
    staged = stage_edit(session, db, saved_deck(session, db))
    assert staged.previous == staged.decklist
    assert staged.deck_changes() == ()
    assert staged.kept_choice == {TALISHAR: 1}
    assert edited(staged, staged.decklist) is staged


def test_an_edit_has_no_sync_data(session: Session, db: CardDatabase) -> None:
    staged = stage_edit(session, db, saved_deck(session, db))
    assert type(staged) is StagedChange
    assert staged.export is None
    assert type(edited(staged, moved(db, staged.decklist))) is StagedChange


def test_moving_a_card_saves_a_version_and_keep(
    session: Session, db: CardDatabase
) -> None:
    deck_id = saved_deck(session, db)
    staged = stage_edit(session, db, deck_id)
    final = moved(db, staged.decklist)
    outcome = submit_sync(
        session, db, edited(staged, final), Answers(decklist=final), today=TODAY
    )
    assert isinstance(outcome, Applied)
    assert outcome.result.version_added
    deck = repo.get_deck(session, deck_id)
    assert deck.pdf_split_mode is PdfSplitMode.KEEP
    assert repo.latest_version(session, deck, db) == final


def test_a_changed_matchup_is_reviewed_first(
    session: Session, db: CardDatabase
) -> None:
    deck_id = saved_deck(session, db, matchup=True)
    staged = stage_edit(session, db, deck_id)
    final = moved(db, staged.decklist)
    outcome = submit_sync(
        session, db, edited(staged, final), Answers(decklist=final), today=TODAY
    )
    assert isinstance(outcome, Pending)
    assert repo.get_deck(session, deck_id).pdf_split_mode is PdfSplitMode.INFER
    session.commit()
    assert open_review(session, db, deck_id, today=TODAY).staged.decklist == final
    apply_review(session, db, deck_id, today=TODAY)
    assert repo.get_deck(session, deck_id).pdf_split_mode is PdfSplitMode.KEEP


def test_a_loadout_only_edit_keeps_the_split_mode(
    session: Session, db: CardDatabase
) -> None:
    deck_id = saved_deck(session, db)
    staged = stage_edit(session, db, deck_id)
    outcome = submit_sync(
        session, db, staged, Answers(loadout_choice={PARRY: 1}), today=TODAY
    )
    assert isinstance(outcome, Applied)
    assert not outcome.result.version_added
    deck = repo.get_deck(session, deck_id)
    assert deck.pdf_split_mode is PdfSplitMode.INFER
    assert decode_choice(deck.default_loadout_choice) == Counter({PARRY: 1})


def test_an_edit_of_a_changed_deck_is_stale(session: Session, db: CardDatabase) -> None:
    deck_id = saved_deck(session, db)
    staged = stage_edit(session, db, deck_id)
    repo.set_loadout_choice(session, repo.get_deck(session, deck_id), {PARRY: 1})
    session.commit()
    with pytest.raises(StaleSyncError):
        submit_sync(session, db, staged, today=TODAY)


def test_no_such_deck(session: Session, db: CardDatabase) -> None:
    with pytest.raises(StaleSyncError, match="no longer exists"):
        stage_edit(session, db, 999)


def test_an_edit_drops_cards_the_card_data_lacks(
    session: Session, db: CardDatabase
) -> None:
    deck_id = saved_deck(session, db)
    without = CardDatabase(
        {card.key: card for card in db if card.key != HALA}, version=VERSION
    )
    staged = stage_edit(session, without, deck_id)
    assert [card.key for card in staged.left_out] == [HALA]
    outcome = submit_sync(session, without, staged, today=TODAY)
    assert isinstance(outcome, Applied)
    assert outcome.result.version_added
    assert not stage_edit(session, without, deck_id).left_out


PLATING = CardKey("Adaptive Plating")


DISSOLVER = CardKey("Adaptive Dissolver")


HEAD = CardKey("Teklo Base Head")


LEGS = ((EquipZone.LEGS, PLATING),)


ARMS = ((EquipZone.ARMS, PLATING),)


RULE = "00000000-0000-4000-8000-0000000000c1"


def modular_deck(session: Session, db: CardDatabase) -> int:
    """Save a deck with two modular items and a matchup whose rule fills a zone."""
    decklist = DeckList(
        DORINTHEA,
        db,
        main={SINK: 3, STEELBLADE: 2, BLOOD: 2, HALA: 1},
        default_loadout={PLATING: 1, DISSOLVER: 1},
        side_equipment={HEAD: 1},
    )
    deck_id = make_deck(session, db, "Modular", decklist=decklist)
    deck = repo.get_deck(session, deck_id)
    repo.update_deck(session, deck, card_db_version=VERSION)
    gravy = CardKey(GRAVY.name)
    rule = Rule(
        id=RULE,
        scope=HeroScope(hero=gravy),
        lines=swap_lines(DISSOLVER, HEAD),
        priority=0,
    )
    plans.save_rule(session, deck, rule)
    plans.create_matchup(session, deck, Matchup(hero=gravy))
    session.commit()
    return deck_id


def stored_zones(session: Session, deck_id: int) -> object:
    return decode_modular_zones(repo.get_deck(session, deck_id).default_modular_zones)


def test_zone_only_save_applies_at_once(session: Session, db: CardDatabase) -> None:
    deck_id = modular_deck(session, db)
    staged = stage_edit(session, db, deck_id)
    outcome = submit_sync(session, db, staged, Answers(modular_zones=LEGS), today=TODAY)
    assert isinstance(outcome, Applied)
    assert not outcome.result.version_added
    assert stored_zones(session, deck_id) == LEGS
    again = stage_edit(session, db, deck_id)
    assert again.kept_zones == LEGS


def configs(session: Session, deck_id: int, db: CardDatabase) -> list[object]:
    """Return what each matchup plays: the match deck and the worn items."""
    results = resolve_all(session, deck_id, db, today=TODAY)
    assert results
    return [
        (r.resolved.config.match_deck, sorted(r.resolved.config.loadout.items))
        for r in results
        if r.resolved is not None
    ]


def test_zone_swap_changes_no_matchup(session: Session, db: CardDatabase) -> None:
    """Swapping two modular items reviews nothing, also beside a zone rule."""
    deck_id = modular_deck(session, db)
    before = configs(session, deck_id, db)
    assert len(before) == 1
    for zones in (
        ((EquipZone.ARMS, PLATING), (EquipZone.LEGS, DISSOLVER)),
        ((EquipZone.ARMS, DISSOLVER), (EquipZone.LEGS, PLATING)),
    ):
        staged = stage_edit(session, db, deck_id)
        outcome = submit_sync(
            session, db, staged, Answers(modular_zones=zones), today=TODAY
        )
        assert isinstance(outcome, Applied)
        assert configs(session, deck_id, db) == before


def pending_with_zones(session: Session, db: CardDatabase) -> tuple[int, DeckList]:
    deck_id = saved_deck(session, db, matchup=True)
    staged = stage_edit(session, db, deck_id)
    final = moved(db, staged.decklist)
    answers = Answers(decklist=final, modular_zones=LEGS)
    outcome = submit_sync(session, db, edited(staged, final), answers, today=TODAY)
    assert isinstance(outcome, Pending)
    session.commit()
    return deck_id, final


def test_zones_stored_after_apply_review(session: Session, db: CardDatabase) -> None:
    deck_id, _ = pending_with_zones(session, db)
    assert stored_zones(session, deck_id) == ()
    apply_review(session, db, deck_id, today=TODAY)
    assert stored_zones(session, deck_id) == LEGS


def test_zones_survive_pending_review(session: Session, db: CardDatabase) -> None:
    """New card data re-stages the pending change with its slots."""
    deck_id, _ = pending_with_zones(session, db)
    newer = CardDatabase({card.key: card for card in db}, version="newer")
    repo.set_card_db_version(session, repo.get_deck(session, deck_id), "newer")
    session.commit()
    assert open_review(session, newer, deck_id, today=TODAY).modular_zones == LEGS
    apply_review(session, newer, deck_id, today=TODAY)
    assert stored_zones(session, deck_id) == LEGS


def test_old_pending_stage_without_zones(session: Session, db: CardDatabase) -> None:
    deck_id, _ = pending_with_zones(session, db)
    deck = repo.get_deck(session, deck_id)
    raw = json.loads(pending.load_pending(session, deck) or "")
    del raw["modular_zones"], raw["before"]["modular_zones"]
    pending.replace_stage(session, deck, json.dumps(raw))
    assert open_review(session, db, deck_id, today=TODAY).modular_zones is None


def test_zone_stale_check(session: Session, db: CardDatabase) -> None:
    deck_id = saved_deck(session, db)
    staged = stage_edit(session, db, deck_id)
    repo.set_modular_zones(session, repo.get_deck(session, deck_id), LEGS)
    session.commit()
    with pytest.raises(StaleSyncError):
        submit_sync(session, db, staged, Answers(modular_zones=ARMS), today=TODAY)


def test_edit_with_a_core_suggestion_reviews(
    session: Session, db: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    suggestion = CoreSuggestion(SINK, core=True, why=CoreWhy.UNTOUCHED)
    monkeypatch.setattr(review, "suggest", lambda *_a, **_k: (suggestion,))
    deck_id = saved_deck(session, db, matchup=True)
    staged = stage_edit(session, db, deck_id)

    outcome = submit_sync(session, db, staged, Answers(), today=TODAY)

    assert isinstance(outcome, Pending)
