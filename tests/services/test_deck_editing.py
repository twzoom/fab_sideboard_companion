"""Tests of the Deck screen's edit: split moves, equipment clicks and saving."""

import threading
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.changes.review import ReviewPendingError
from fab_sideboard_companion.changes.sync_stage import StaleSyncError
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.services.drafts import DraftStore
from fab_sideboard_companion.store import repo
from fab_sideboard_companion.store.db import get_session
from tests.services.services_helpers import import_new, lose_cards

if TYPE_CHECKING:
    from collections.abc import Callable

    from fab_sideboard_companion.services.views.models import EditView

SINK = CardKey("Sink Below", Pitch.RED)
TALISHAR = CardKey("Talishar, the Lost Prince")
PARRY = CardKey("Parry Blade")


def _side(view: EditView, key: CardKey) -> int:
    return next(row.side for row in view.rows if row.key == key)


@pytest.fixture
def deck_id(library: services.core.Library, text_export: Callable[..., str]) -> int:
    return import_new(text_export())


def test_the_saved_deck_is_clean(deck_id: int) -> None:
    view = services.edit_view(deck_id)
    assert (view.dirty, view.can_save, view.locked) == (False, False, False)
    assert _side(view, SINK) == 0


def test_move_does_not_write(deck_id: int) -> None:
    draft = services.edit_move(deck_id, None, SINK, to_sideboard=True)
    view = services.edit_view(deck_id, draft)
    assert (_side(view, SINK), view.dirty, view.can_save) == (1, True, True)
    assert _side(services.edit_view(deck_id), SINK) == 0
    assert services.deck_view(deck_id).metrics[2].value == 0


def test_edit_counts_follow_the_draft(deck_id: int) -> None:
    def counts(view: EditView) -> tuple[int, int, int]:
        total, main, side = (metric.value for metric in view.metrics)
        return total, main, side

    total, main, side = counts(services.edit_view(deck_id))
    draft = services.edit_move(deck_id, None, SINK, to_sideboard=True)
    moved = counts(services.edit_view(deck_id, draft))
    assert moved == (total, main - 1, side + 1)
    assert moved[1] + moved[2] == moved[0]


def test_undo_leaves_clean(deck_id: int) -> None:
    draft = services.edit_move(deck_id, None, SINK, to_sideboard=True)
    draft = services.edit_move(deck_id, draft, SINK, to_sideboard=False)
    assert services.edit_is_clean(draft)
    assert not services.edit_view(deck_id, draft).dirty
    moved = services.edit_move(deck_id, None, SINK, to_sideboard=True)
    reset = services.edit_reset_row(deck_id, moved, SINK)
    assert services.edit_is_clean(reset)


def test_a_move_with_nothing_to_move_is_refused(deck_id: int) -> None:
    with pytest.raises(ValueError, match="no copy"):
        services.edit_move(deck_id, None, SINK, to_sideboard=False)
    with pytest.raises(ValueError, match="not a deck card"):
        services.edit_move(deck_id, None, TALISHAR, to_sideboard=True)


def test_save_writes_version(deck_id: int) -> None:
    draft = services.edit_move(deck_id, None, SINK, to_sideboard=True)
    result, message = services.edit_save(draft)
    assert (result.version_added, result.pending) == (True, False)
    assert message.startswith("Saved")
    assert services.deck_view(deck_id).metrics[2].value == 1
    assert _side(services.edit_view(deck_id), SINK) == 1


def test_save_refused_keeps_the_deck(deck_id: int) -> None:
    draft = services.edit_move(deck_id, None, SINK, to_sideboard=True)
    services.edit_save(draft)
    # The deck changed under the draft: its save is stale and writes nothing.
    with pytest.raises(StaleSyncError):
        services.edit_save(draft)
    assert _side(services.edit_view(deck_id), SINK) == 1


def test_toggle_equipment_swaps_slot(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    text = text_export(arena="1x Talishar, the Lost Prince\n1x Parry Blade")
    deck = import_new(text)
    view = services.edit_view(deck)
    hands = view.equipment.rows[0]
    assert {c.key: c.worn for c in hands.chips}[PARRY] is False
    draft = services.edit_toggle(deck, None, hands.group, PARRY, 0)
    after = services.edit_view(deck, draft)
    worn = {c.key: c.worn for c in after.equipment.rows[0].chips}
    assert worn[PARRY] is True
    assert after.dirty
    with pytest.raises(ValueError, match="not an item"):
        services.edit_toggle(deck, draft, hands.group, CardKey("Nothing"), 0)


def test_locked_refuses_all(pending_deck: int) -> None:
    view = services.edit_view(pending_deck)
    assert (view.locked, view.can_save, view.dirty) == (True, False, False)
    assert view.notice is not None
    with pytest.raises(ReviewPendingError):
        services.edit_move(pending_deck, None, SINK, to_sideboard=True)
    with pytest.raises(ReviewPendingError):
        services.edit_toggle(pending_deck, None, "Hands", TALISHAR, 0)


def test_concurrent_moves(deck_id: int) -> None:
    store = DraftStore()
    draft_id = store.add(services.edit_move(deck_id, None, SINK, to_sideboard=True))
    barrier = threading.Barrier(2)

    def move(draft: services.EditDraft) -> services.EditDraft:
        return services.edit_move(deck_id, draft, SINK, to_sideboard=True)

    def go() -> None:
        barrier.wait()
        store.update(draft_id, services.EditDraft, move)

    threads = [threading.Thread(target=go) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    final = store.get(draft_id, services.EditDraft)
    assert _side(services.edit_view(deck_id, final), SINK) == 3


def test_left_out_can_save(
    monkeypatch: pytest.MonkeyPatch,
    library: services.core.Library,
    text_export: Callable[..., str],
) -> None:
    deck = import_new(text_export())
    lose_cards(monkeypatch, library, SINK)
    view = services.edit_view(deck)
    assert (view.dirty, view.can_save) == (False, True)
    assert view.left_out
    result, _message = services.edit_save(services.edit_open(deck))
    assert result.version_added
    assert not services.edit_view(deck).left_out


def test_missing_blocks_save(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    # Main equipment that overflows the slots with no saved choice: a pick is open.
    text = text_export(arena="1x Talishar, the Lost Prince\n1x Parry Blade")
    deck = import_new(text)
    with get_session(library.engine) as session:
        repo.get_deck(session, deck).default_loadout_choice = [["Ball Breaker", 0, 1]]
        session.commit()
    draft = services.edit_move(deck, None, SINK, to_sideboard=True)
    view = services.edit_view(deck, draft)
    assert view.dirty
    assert view.missing
    assert not view.can_save
    with pytest.raises(ValueError, match="Pick"):
        services.edit_save(draft)


def test_locked_save_is_refused(pending_deck: int) -> None:
    with pytest.raises(ReviewPendingError):
        services.edit_open(pending_deck)
