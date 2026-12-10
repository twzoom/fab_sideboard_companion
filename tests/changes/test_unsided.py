"""Tests for reading an ``UnsidedReport`` again and moving its cards."""

from collections import Counter
from datetime import date
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes.review import (
    Applied,
    Pending,
    ReviewPendingError,
    open_review,
)
from fab_sideboard_companion.changes.review_apply import apply_review
from fab_sideboard_companion.changes.unsided import (
    MoveRefusedError,
    current_report,
    move_to_sideboard,
)
from fab_sideboard_companion.domain.enums import PdfSplitMode
from fab_sideboard_companion.importers.fabrary.deck import UnsidedReport
from fab_sideboard_companion.store import pending, repo
from tests.changes.deck_edit_helpers import saved_deck
from tests.changes.sync_helpers import (
    BLOOD,
    HALA,
    SINK,
    STEELBLADE,
    TALISHAR,
    VERSION,
)

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.domain.cards import CardKey

TODAY = date(2026, 12, 1)


@pytest.fixture(scope="module")
def db(card_db: CardDatabase) -> CardDatabase:
    return CardDatabase({card.key: card for card in card_db}, version=VERSION)


@pytest.mark.parametrize("matchup", [False, True], ids=["applied", "reviewed"])
def test_move_is_a_split_edit(
    session: Session, db: CardDatabase, *, matchup: bool
) -> None:
    """The copies go to the sideboard and the split mode becomes KEEP.

    A changed matchup is reviewed first, as with the split editor.
    """
    deck_id = saved_deck(session, db, matchup=matchup)
    deck = repo.get_deck(session, deck_id)
    before = repo.latest_version(session, deck, db)
    outcome = move_to_sideboard(session, db, deck_id, {BLOOD: 2, SINK: 1}, today=TODAY)
    assert isinstance(outcome, Pending if matchup else Applied)
    if matchup:
        session.commit()
        apply_review(session, db, deck_id, today=TODAY)
    after = repo.latest_version(session, deck, db)
    assert after.main == before.main - Counter({BLOOD: 2, SINK: 1})
    assert after.side_cards == Counter({BLOOD: 2, SINK: 1})
    assert after.default_loadout == before.default_loadout
    assert deck.pdf_split_mode is PdfSplitMode.KEEP


def test_a_pending_review_blocks_a_move(session: Session, db: CardDatabase) -> None:
    deck_id = saved_deck(session, db, matchup=True)
    move_to_sideboard(session, db, deck_id, {BLOOD: 1}, today=TODAY)
    session.commit()
    with pytest.raises(ReviewPendingError):
        move_to_sideboard(session, db, deck_id, {HALA: 1}, today=TODAY)
    staged = open_review(session, db, deck_id, today=TODAY).staged
    assert staged.decklist.side_cards == Counter({BLOOD: 1})


@pytest.mark.parametrize("default", [6, None])
def test_report_after_a_move(
    session: Session, db: CardDatabase, default: int | None
) -> None:
    """Moved copies leave the report; the surplus falls by every card moved.

    The saved deck has 8 deck cards in main; Glistening Steelblade is a card
    some matchup mentions.
    """

    def surplus(left: int) -> int | None:
        return None if default is None else left

    report = UnsidedReport(surplus(2), default, ((BLOOD, 2), (HALA, 1)))
    deck_id = saved_deck(session, db)
    deck = repo.get_deck(session, deck_id)

    def now() -> UnsidedReport | None:
        return current_report(report, repo.latest_version(session, deck, db))

    assert now() == report
    move_to_sideboard(session, db, deck_id, {BLOOD: 1}, today=TODAY)
    left = ((BLOOD, 1), (HALA, 1))
    assert now() == UnsidedReport(surplus(1), default, left)
    move_to_sideboard(session, db, deck_id, {STEELBLADE: 1}, today=TODAY)
    assert now() == UnsidedReport(surplus(0), default, left)
    move_to_sideboard(session, db, deck_id, {BLOOD: 1, HALA: 1}, today=TODAY)
    assert now() is None
    assert current_report(None, repo.latest_version(session, deck, db)) is None


@pytest.mark.parametrize(
    ("moves", "expected"),
    [
        pytest.param({}, "no copies to move", id="no moves"),
        pytest.param({BLOOD: 0}, "move at least 1 copy, not 0", id="zero"),
        pytest.param({BLOOD: 3}, "3 copies, but main has 2", id="too many"),
        pytest.param({TALISHAR: 1}, "not a card of the main deck", id="loadout"),
        pytest.param(
            {BLOOD: 1, HALA: -1}, "Hala Goldenhelm: move at least 1", id="one bad"
        ),
    ],
)
def test_refused_moves(
    session: Session, db: CardDatabase, moves: dict[CardKey, int], expected: str
) -> None:
    deck_id = saved_deck(session, db)
    deck = repo.get_deck(session, deck_id)
    before = repo.latest_version(session, deck, db)
    with pytest.raises(MoveRefusedError, match=expected):
        move_to_sideboard(session, db, deck_id, moves, today=TODAY)
    assert repo.latest_version(session, deck, db) == before
    assert pending.load_pending(session, deck) is None
    assert deck.pdf_split_mode is PdfSplitMode.INFER
