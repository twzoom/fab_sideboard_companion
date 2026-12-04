"""Tests for editing a saved deck's split and loadout (#127)."""

from collections import Counter
from datetime import date
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes.change_log import read_log
from fab_sideboard_companion.changes.deck_edit import edited, stage_edit
from fab_sideboard_companion.changes.review import (
    Answers,
    Applied,
    Pending,
    open_review,
    submit_sync,
)
from fab_sideboard_companion.changes.review_apply import apply_review
from fab_sideboard_companion.changes.sync_stage import StaleSyncError
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import PdfSplitMode
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.models import decode_choice
from tests.changes.test_sync import (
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

if TYPE_CHECKING:
    from sqlmodel import Session

TODAY = date(2026, 12, 1)


@pytest.fixture(scope="module")
def db(card_db: CardDatabase) -> CardDatabase:
    return CardDatabase({card.key: card for card in card_db}, version=VERSION)


def saved_deck(session: Session, db: CardDatabase, *, matchup: bool = False) -> int:
    two = DeckList(
        DORINTHEA,
        db,
        main={SINK: 3, STEELBLADE: 2, BLOOD: 2, HALA: 1},
        default_loadout={TALISHAR: 1, PARRY: 1},
    )
    deck_id = make_deck(session, db, "Deck", decklist=two)
    deck = repo.get_deck(session, deck_id)
    repo.update_deck(session, deck, card_db_version=VERSION)
    repo.set_loadout_choice(session, deck, {TALISHAR: 1})
    if matchup:
        plans.create_matchup(session, deck, Matchup(hero=CardKey(GRAVY.name)))
    session.commit()
    return deck_id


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
    assert staged.is_empty
    assert staged.kept_choice == {TALISHAR: 1}
    assert edited(staged, staged.decklist) is staged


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
    (entry,) = read_log(session, deck)
    assert entry.entry.changes  # type: ignore[union-attr]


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
