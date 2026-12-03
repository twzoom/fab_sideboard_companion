"""Tests for the stored new sideboard cards and their dismissals (#130)."""

from typing import TYPE_CHECKING

import pytest
from sqlmodel import select

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format, Pitch
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.store import new_cards, plan_copy, plans, repo
from fab_sideboard_companion.store.models import NewCardDismissalRow, NewCardRow
from tests.factories import SIDE_FILLERS, SPARE_HEAD, clean_card_db, clean_decklist

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.store.models import Deck

BRAVO = CardKey("Bravo, Star of the Show")
DORI = CardKey("Dorinthea Ironsong")
CARD = SIDE_FILLERS[0]


@pytest.fixture
def db(card_db: CardDatabase) -> CardDatabase:
    return clean_card_db(card_db)


def make_deck(session: Session, db: CardDatabase) -> Deck:
    return repo.create_deck(
        session,
        name="Test",
        deck_format=Format.CC,
        decklist=clean_decklist(db),
        card_db_version=db.version or "sample-1",
    )


def test_add_list_delete(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)
    stamp = deck.modified_at

    new_cards.add_new_cards(session, deck, [CARD, SPARE_HEAD])
    new_cards.add_new_cards(session, deck, [CARD])

    found = new_cards.list_new_cards(session, deck)
    assert [n.key for n in found] == sorted([CARD, SPARE_HEAD])
    assert SPARE_HEAD.pitch is Pitch.WHITE
    assert deck.modified_at == stamp
    new_cards.delete_new_cards(session, deck, [CARD])
    assert [n.key for n in new_cards.list_new_cards(session, deck)] == [SPARE_HEAD]


def test_dismiss_for_plan(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)
    plans.create_matchup(session, deck, Matchup(hero=BRAVO))
    new_cards.add_new_cards(session, deck, [CARD])

    new_cards.dismiss_for_plan(session, deck, CARD, PlanKey(BRAVO))
    new_cards.dismiss_for_plan(session, deck, CARD, PlanKey(BRAVO))

    (found,) = new_cards.list_new_cards(session, deck)
    assert found.dismissed == {PlanKey(BRAVO)}


def test_dismiss_without_matchup(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)
    new_cards.add_new_cards(session, deck, [CARD])

    new_cards.dismiss_for_plan(session, deck, CARD, PlanKey(BRAVO))
    new_cards.dismiss_for_plan(session, deck, SPARE_HEAD, PlanKey(BRAVO))

    assert new_cards.list_new_cards(session, deck) == [new_cards.NewCard(CARD)]


def test_deleting_a_matchup_forgets_its_dismissals(
    session: Session, db: CardDatabase
) -> None:
    deck = make_deck(session, db)
    new_cards.add_new_cards(session, deck, [CARD])
    for hero in (BRAVO, DORI):
        plans.create_matchup(session, deck, Matchup(hero=hero))
        new_cards.dismiss_for_plan(session, deck, CARD, PlanKey(hero))

    plans.delete_matchup(session, deck, PlanKey(BRAVO))

    (found,) = new_cards.list_new_cards(session, deck)
    assert found.dismissed == {PlanKey(DORI)}


def test_rows_cascade(session: Session, db: CardDatabase) -> None:
    deck = make_deck(session, db)
    plans.create_matchup(session, deck, Matchup(hero=BRAVO))
    new_cards.add_new_cards(session, deck, [CARD])
    new_cards.dismiss_for_plan(session, deck, CARD, PlanKey(BRAVO))

    repo.delete_deck(session, deck)

    assert session.exec(select(NewCardRow)).all() == []
    assert session.exec(select(NewCardDismissalRow)).all() == []


def test_a_fork_copies_none(session: Session, db: CardDatabase) -> None:
    source = make_deck(session, db)
    plans.create_matchup(session, source, Matchup(hero=BRAVO))
    new_cards.add_new_cards(session, source, [CARD])
    target = make_deck(session, db)

    plan_copy.copy_plan(session, source, target)

    assert new_cards.list_new_cards(session, target) == []
