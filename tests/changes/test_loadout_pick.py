"""Tests for the default loadout pick: open in a review, or picked by an import."""

from collections import Counter
from datetime import date
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes.loadout_pick import pick_default
from fab_sideboard_companion.changes.review import (
    Answers,
    Applied,
    LoadoutPickNeededError,
    Pending,
    PendingUnreadableError,
    answer_pick,
    open_review,
    pending_pick,
    submit_sync,
)
from fab_sideboard_companion.changes.review_apply import apply_review
from fab_sideboard_companion.changes.sync_stage import (
    StagedSync,
    StaleSyncError,
    SyncError,
    stage_sync,
)
from fab_sideboard_companion.changes.sync_target import SyncTarget
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import EquipZone, HandUse, PdfSplitMode
from fab_sideboard_companion.domain.loadout import NeedsChoice, choice_conflicts
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.importers.fabrary.pdf import (
    ChangeAction,
    FabraryMatchup,
    MatchupChange,
    PdfTurnOrder,
)
from fab_sideboard_companion.store import pending, plans, repo
from fab_sideboard_companion.store.models import (
    decode_choice,
    decode_modular_zones,
)
from tests.changes.sync_helpers import (
    BLOOD,
    DORINTHEA,
    GRAVY,
    HALA,
    PARRY,
    SINK,
    STEELBLADE,
    TALISHAR,
    TWO_WEAPONS,
    VERSION,
    make_deck,
    text_parsed,
)

if TYPE_CHECKING:
    from sqlmodel import Session

TODAY = date(2026, 12, 1)
LANTERN = CardKey("Arcane Lantern")


@pytest.fixture(scope="module")
def db(card_db: CardDatabase) -> CardDatabase:
    return CardDatabase({card.key: card for card in card_db}, version=VERSION)


def saved_deck(session: Session, db: CardDatabase, *, matchup: bool = False) -> int:
    deck_id = make_deck(session, db, "Deck")
    deck = repo.get_deck(session, deck_id)
    repo.update_deck(session, deck, card_db_version=VERSION)
    if matchup:
        plans.create_matchup(session, deck, Matchup(hero=CardKey(GRAVY.name)))
    session.commit()
    return deck_id


def two_weapons(session: Session, db: CardDatabase, deck_id: int) -> StagedSync:
    return stage_sync(
        session, db, text_parsed(db, arena=TWO_WEAPONS), SyncTarget(deck_id)
    )


def submit_open(session: Session, db: CardDatabase, deck_id: int) -> None:
    staged = two_weapons(session, db, deck_id)
    assert isinstance(staged.loadout, NeedsChoice)
    assert isinstance(submit_sync(session, db, staged, today=TODAY), Pending)
    session.commit()


def test_open_pick_is_held_back_even_without_matchups(
    session: Session, db: CardDatabase
) -> None:
    deck_id = saved_deck(session, db)
    version = repo.latest_version_id(session, repo.get_deck(session, deck_id))
    submit_open(session, db, deck_id)
    assert repo.latest_version_id(session, repo.get_deck(session, deck_id)) == version
    staged = pending_pick(session, db, deck_id)
    assert staged is not None
    assert isinstance(staged.loadout, NeedsChoice)
    with pytest.raises(LoadoutPickNeededError, match="Deck tab"):
        open_review(session, db, deck_id, today=TODAY)
    with pytest.raises(LoadoutPickNeededError):
        apply_review(session, db, deck_id, today=TODAY)


def test_no_pending_review_means_no_pick(session: Session, db: CardDatabase) -> None:
    deck_id = saved_deck(session, db)
    assert pending_pick(session, db, deck_id) is None
    with pytest.raises(SyncError, match="No default loadout pick"):
        answer_pick(
            session, db, deck_id, Answers(loadout_choice={PARRY: 1}), today=TODAY
        )


def test_answering_applies_at_once_without_a_changed_matchup(
    session: Session, db: CardDatabase
) -> None:
    deck_id = saved_deck(session, db)
    submit_open(session, db, deck_id)
    outcome = answer_pick(
        session, db, deck_id, Answers(loadout_choice={PARRY: 1}), today=TODAY
    )
    assert isinstance(outcome, Applied)
    deck = repo.get_deck(session, deck_id)
    assert pending.load_pending(session, deck) is None
    assert decode_choice(deck.default_loadout_choice) == Counter({PARRY: 1})


def test_answering_leaves_a_normal_review_when_a_matchup_changes(
    session: Session, db: CardDatabase
) -> None:
    deck_id = saved_deck(session, db, matchup=True)
    submit_open(session, db, deck_id)
    outcome = answer_pick(
        session, db, deck_id, Answers(loadout_choice={PARRY: 1}), today=TODAY
    )
    assert isinstance(outcome, Pending)
    session.commit()
    assert pending_pick(session, db, deck_id) is None
    review = open_review(session, db, deck_id, today=TODAY)
    assert review.loadout_choice == {PARRY: 1}
    apply_review(session, db, deck_id, today=TODAY)
    deck = repo.get_deck(session, deck_id)
    assert decode_choice(deck.default_loadout_choice) == Counter({PARRY: 1})


def test_an_illegal_answer_keeps_the_pending_review(
    session: Session, db: CardDatabase
) -> None:
    deck_id = saved_deck(session, db)
    submit_open(session, db, deck_id)
    with pytest.raises(SyncError, match="loadout choice"):
        answer_pick(
            session,
            db,
            deck_id,
            Answers(loadout_choice={TALISHAR: 1, PARRY: 1}),
            today=TODAY,
        )
    assert pending_pick(session, db, deck_id) is not None


def test_a_stored_deck_needing_a_choice_applies_at_once(
    session: Session, db: CardDatabase
) -> None:
    """Nothing to compare: the open slot stays open on the saved deck."""
    deck_id = saved_deck(session, db, matchup=True)
    first = two_weapons(session, db, deck_id)
    submit_sync(session, db, first, today=TODAY)
    answer_pick(session, db, deck_id, Answers(loadout_choice={PARRY: 1}), today=TODAY)
    apply_review(session, db, deck_id, today=TODAY)
    repo.set_loadout_choice(session, repo.get_deck(session, deck_id), None)
    session.commit()
    outcome = submit_sync(session, db, two_weapons(session, db, deck_id), today=TODAY)
    assert isinstance(outcome, Applied)


def test_a_pick_on_a_changed_deck_is_stale(session: Session, db: CardDatabase) -> None:
    deck_id = make_deck(session, db, "Deck")
    repo.update_deck(session, repo.get_deck(session, deck_id), card_db_version=VERSION)
    submit_open(session, db, deck_id)
    repo.set_loadout_choice(session, repo.get_deck(session, deck_id), {TALISHAR: 1})
    session.commit()
    with pytest.raises(StaleSyncError):
        pending_pick(session, db, deck_id)


def test_an_unreadable_pick_is_refused(session: Session, db: CardDatabase) -> None:
    deck_id = saved_deck(session, db)
    submit_open(session, db, deck_id)
    deck = repo.get_deck(session, deck_id)
    pending.replace_stage(session, deck, "{}")
    with pytest.raises(PendingUnreadableError):
        pending_pick(session, db, deck_id)


def test_new_card_data_restages_the_pick(session: Session, db: CardDatabase) -> None:
    deck_id = saved_deck(session, db)
    submit_open(session, db, deck_id)
    newer = CardDatabase({card.key: card for card in db}, version="newer")
    repo.set_card_db_version(session, repo.get_deck(session, deck_id), "newer")
    session.commit()
    staged = pending_pick(session, newer, deck_id)
    assert staged is not None
    assert staged.card_db_version == "newer"
    outcome = answer_pick(
        session, newer, deck_id, Answers(loadout_choice={PARRY: 1}), today=TODAY
    )
    assert isinstance(outcome, Applied)


def test_a_pick_keeps_the_stage_split_mode(session: Session, db: CardDatabase) -> None:
    deck_id = saved_deck(session, db)
    submit_open(session, db, deck_id)
    answer_pick(session, db, deck_id, Answers(loadout_choice={PARRY: 1}), today=TODAY)
    assert repo.get_deck(session, deck_id).pdf_split_mode is PdfSplitMode.INFER


def with_hands(db: CardDatabase, key: CardKey, use: HandUse) -> CardDatabase:
    """Return card data "newer" in which ``key`` uses the hands as ``use``."""
    cards = {card.key: card for card in db}
    cards[key] = cards[key].model_copy(update={"hand_use": use})
    return CardDatabase(cards, version="newer")


def test_a_pick_while_the_stored_deck_needs_one_too(
    session: Session, db: CardDatabase
) -> None:
    """Only reachable after a card data update: the pick applies at once."""
    fits = DeckList(
        DORINTHEA,
        db,
        main={SINK: 3, STEELBLADE: 2, BLOOD: 2, HALA: 1},
        default_loadout={PARRY: 1, LANTERN: 1},
    )
    deck_id = make_deck(session, db, "Deck", decklist=fits)
    repo.update_deck(session, repo.get_deck(session, deck_id), card_db_version=VERSION)
    plans.create_matchup(
        session, repo.get_deck(session, deck_id), Matchup(hero=CardKey(GRAVY.name))
    )
    submit_open(session, db, deck_id)
    newer = with_hands(db, PARRY, HandUse.TWO_HANDED)
    repo.set_card_db_version(session, repo.get_deck(session, deck_id), "newer")
    session.commit()
    assert pending_pick(session, newer, deck_id) is not None
    outcome = answer_pick(
        session, newer, deck_id, Answers(loadout_choice={PARRY: 1}), today=TODAY
    )
    assert isinstance(outcome, Applied)


def test_new_card_data_can_remove_the_need_for_a_pick(
    session: Session, db: CardDatabase
) -> None:
    deck_id = saved_deck(session, db, matchup=True)
    submit_open(session, db, deck_id)
    newer = with_hands(db, TALISHAR, HandUse.ONE_HANDED)
    repo.set_card_db_version(session, repo.get_deck(session, deck_id), "newer")
    session.commit()
    assert pending_pick(session, newer, deck_id) is None
    review = open_review(session, newer, deck_id, today=TODAY)
    assert review.loadout_choice is None


def test_answer_pick_with_edits(session: Session, db: CardDatabase) -> None:
    """The pick, a moved card and modular slots are saved together."""
    deck_id = saved_deck(session, db)
    submit_open(session, db, deck_id)
    staged = pending_pick(session, db, deck_id)
    assert staged is not None
    base = staged.decklist
    card = min(base.main)
    final = DeckList(
        base.hero,
        db,
        main=base.main - Counter({card: 1}),
        side_cards=base.side_cards + Counter({card: 1}),
        default_loadout=base.default_loadout,
        side_equipment=base.side_equipment,
        demi_heroes=base.demi_heroes,
    )
    zones = ((EquipZone.LEGS, CardKey("Adaptive Plating")),)
    answers = Answers(decklist=final, loadout_choice={PARRY: 1}, modular_zones=zones)
    outcome = answer_pick(session, db, deck_id, answers, today=TODAY)
    assert isinstance(outcome, Applied)
    deck = repo.get_deck(session, deck_id)
    assert repo.latest_version(session, deck, db) == final
    assert deck.pdf_split_mode is PdfSplitMode.KEEP
    assert decode_modular_zones(deck.default_modular_zones) == zones


def test_answer_pick_needs_a_choice(session: Session, db: CardDatabase) -> None:
    deck_id = saved_deck(session, db)
    submit_open(session, db, deck_id)
    with pytest.raises(SyncError, match="needs a choice"):
        answer_pick(session, db, deck_id, Answers(), today=TODAY)
    assert pending_pick(session, db, deck_id) is not None


# --- The pick an import makes (pick_default) ---------------------------------

HEAD = CardKey("Teklo Base Head")
HEAD_B = CardKey("Second Head")
HEAD_C = CardKey("Third Head")
CHEST = CardKey("Alluvion Constellas")
ANOTHOS = CardKey("Anothos")  # two-handed
BALL_BREAKER = CardKey("Ball Breaker")  # one-handed


@pytest.fixture(scope="module")
def heads(card_db: CardDatabase) -> CardDatabase:
    """Return the sample cards plus two more head pieces (copies of Teklo Base Head)."""
    head = card_db.get(HEAD)
    extra = {key: head.model_copy(update={"key": key}) for key in (HEAD_B, HEAD_C)}
    return CardDatabase({card.key: card for card in card_db} | extra)


def equipped(db: CardDatabase, *keys: CardKey) -> DeckList:
    return DeckList(DORINTHEA, db, main={SINK: 3}, default_loadout=Counter(keys))


def cutting(*keys: CardKey) -> FabraryMatchup:
    changes = tuple(
        MatchupChange(key=key, count=1, action=ChangeAction.REMOVE) for key in keys
    )
    return FabraryMatchup(
        name="Kano",
        turn_order=PdfTurnOrder.NO_PREFERENCE,
        deck_size=60,
        changes=changes,
        note="",
    )


def test_most_used_then_alphabetical(heads: CardDatabase) -> None:
    decklist = equipped(heads, HEAD, HEAD_B, HEAD_C)
    matchups = [cutting(HEAD, HEAD_B), cutting(HEAD), cutting(HEAD_B)]
    pick = pick_default(decklist, matchups, heads, None)
    assert pick is not None
    assert pick.choice == {HEAD_C: 1}
    assert "head: Third Head (left out: Second Head, Teklo Base Head)" in pick.warning
    tie = pick_default(decklist, [cutting(HEAD)], heads, None)
    assert tie is not None
    assert tie.choice == {HEAD_B: 1}


def test_no_matchups_picks_by_name(heads: CardDatabase) -> None:
    pick = pick_default(equipped(heads, HEAD, HEAD_C), [], heads, None)
    assert pick is not None
    assert pick.choice == {HEAD: 1}
    assert pick.warning.startswith("The default loadout was picked for you, by name:")
    assert "Deck tab" in pick.warning


def test_overlapping_slots(heads: CardDatabase) -> None:
    """Two-handed weapons and a one-handed one are settled together, legally."""
    decklist = equipped(heads, TALISHAR, ANOTHOS, BALL_BREAKER, CHEST)
    matchups = [cutting(TALISHAR, ANOTHOS), cutting(ANOTHOS)]
    pick = pick_default(decklist, matchups, heads, None)
    assert pick is not None
    assert pick.choice == {BALL_BREAKER: 1, CHEST: 1}
    assert not choice_conflicts(pick.choice, heads, DORINTHEA)


def test_stored_choice_wins(heads: CardDatabase) -> None:
    decklist = equipped(heads, HEAD, HEAD_B)
    assert pick_default(decklist, [cutting(HEAD)], heads, {HEAD: 1}) is None


def test_unambiguous_has_no_warning(heads: CardDatabase) -> None:
    assert pick_default(equipped(heads, HEAD, CHEST), [], heads, None) is None
