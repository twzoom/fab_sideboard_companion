"""Services: the Deck screen's edit of the card split and the default loadout.

``EditDraft`` is what Streamlit kept in session state: the staged edit, the
sideboard copies the user set and the worn items. It is frozen: every action
returns a new one, so a draft store can swap it atomically. Nothing is saved
until ``save``. A deck waiting for its matchup review is locked: every action
is refused (``ReviewPendingError``).
"""

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from fab_sideboard_companion.changes import deck_edit
from fab_sideboard_companion.changes.review import ReviewPendingError
from fab_sideboard_companion.services.core import _cards, _session
from fab_sideboard_companion.services.review_flow import (
    count_line,
    equipment_view,
    initial_worn,
    loadout_answer,
    same_worn,
    save_edit,
    split_counts,
    split_rows,
    with_side_edits,
)
from fab_sideboard_companion.services.review_flow import (
    leave_empty as _leave_empty,
)
from fab_sideboard_companion.services.review_flow import (
    toggle as _toggle,
)
from fab_sideboard_companion.services.views import deck_views
from fab_sideboard_companion.services.views.models import (
    Confirmed,
    EditView,
)
from fab_sideboard_companion.store import pending, repo

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fab_sideboard_companion.changes.sync_stage import StagedChange
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.services.views.models import (
        LoadoutAnswer,
        WornState,
    )

LOCKED_NOTICE = (
    "A review is waiting for this deck. Finish or discard it before editing."
)


@dataclass(frozen=True)
class EditDraft:
    """An edit in progress; ``side`` is the sideboard copies by deck card."""

    staged: StagedChange
    side: Mapping[CardKey, int]
    worn: WornState


def _locked(deck_id: int) -> bool:
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        return pending.load_pending(session, deck) is not None


def _fresh(deck_id: int) -> EditDraft:
    with _session() as session:
        staged = deck_edit.stage_edit(session, _cards(), deck_id)
    worn = initial_worn(staged.decklist, staged.kept_choice, staged.kept_zones)
    return EditDraft(staged, {}, worn)


def _answer(draft: EditDraft) -> LoadoutAnswer:
    base = with_side_edits(draft.staged.decklist, draft.side)
    return loadout_answer(base, draft.worn, draft.staged.kept_choice)


def _dirty(draft: EditDraft) -> bool:
    initial = initial_worn(
        draft.staged.decklist, draft.staged.kept_choice, draft.staged.kept_zones
    )
    base = with_side_edits(draft.staged.decklist, draft.side)
    return base != draft.staged.decklist or not same_worn(draft.worn, initial)


def _open(deck_id: int, draft: EditDraft | None) -> EditDraft:
    """Return ``draft``, or the saved deck's fresh one; refuse a locked deck."""
    if _locked(deck_id):
        raise ReviewPendingError(LOCKED_NOTICE)
    return draft or _fresh(deck_id)


def edit_open(deck_id: int) -> EditDraft:
    """Return a draft of the saved deck (for a save that drops unreadable cards).

    Raises:
        ReviewPendingError: the deck waits for its matchup review.

    """
    return _open(deck_id, None)


def edit_view(deck_id: int, draft: EditDraft | None = None) -> EditView:
    """Return the screen's edit of ``deck_id``: ``draft``, else the saved deck.

    Raises:
        DeckNotFoundError: the deck was deleted.
        SyncError: the deck can't be edited (no version, unreadable hero).

    """
    locked = _locked(deck_id)
    shown = _fresh(deck_id) if draft is None or locked else draft
    answer = _answer(shown)
    main, side = split_counts(answer.decklist)
    dirty = False if locked else _dirty(shown)
    left_out = tuple(
        f"{card.key}: will be dropped on save, "
        f"{card.problem(shown.staged.card_db_version)}"
        for card in shown.staged.left_out
    )
    with _session() as session:
        hero = repo.get_deck(session, deck_id).hero_name
    return EditView(
        deck_id=deck_id,
        hero=hero,
        rows=tuple(split_rows(answer.decklist, shown.staged.decklist)),
        main=main,
        side=side,
        count_line=count_line(answer.decklist),
        equipment=equipment_view(answer.decklist, shown.worn),
        dirty=dirty,
        can_save=not locked and (dirty or bool(left_out)) and answer.ready,
        locked=locked,
        notice=LOCKED_NOTICE if locked else None,
        missing=tuple(title.lower() for title in answer.missing),
        problems=tuple(answer.problems.values()) if dirty else (),
        left_out=left_out,
    )


def edit_move(
    deck_id: int,
    draft: EditDraft | None,
    key: CardKey,
    *,
    to_sideboard: bool,
) -> EditDraft:
    """Return the draft after moving one copy of the deck card ``key``.

    Raises:
        ValueError: no such deck card, or no copy to move that way.
        ReviewPendingError: the deck waits for its matchup review.

    """
    current = _open(deck_id, draft)
    answer = _answer(current)
    row = next(
        (
            r
            for r in split_rows(answer.decklist, current.staged.decklist)
            if r.key == key
        ),
        None,
    )
    if row is None:
        msg = f"{key} is not a deck card"
        raise ValueError(msg)
    side = deck_views.move_one_copy(row, to_sideboard=to_sideboard)
    return replace(current, side={**current.side, key: side})


def edit_reset_row(deck_id: int, draft: EditDraft | None, key: CardKey) -> EditDraft:
    """Return the draft with the row of ``key`` back at the saved split."""
    current = _open(deck_id, draft)
    original = split_rows(current.staged.decklist, current.staged.decklist)
    row = next((r for r in original if r.key == key), None)
    if row is None:
        msg = f"{key} is not a deck card"
        raise ValueError(msg)
    return replace(current, side={**current.side, key: row.side})


def edit_toggle(
    deck_id: int,
    draft: EditDraft | None,
    row: str,
    key: CardKey,
    copy: int,
) -> EditDraft:
    """Return the draft after a click on the item ``key`` (copy ``copy``) of slot ``row``.

    Raises:
        ValueError: no such item in that row, or it can't be worn.
        ReviewPendingError: the deck waits for its matchup review.

    """
    current = _open(deck_id, draft)
    answer = _answer(current)
    shown = equipment_view(answer.decklist, current.worn)
    chip = next(
        (
            c
            for r in shown.rows
            if r.group == row
            for c in r.chips
            if c.key == key and c.copy == copy
        ),
        None,
    )
    if chip is None:
        msg = f"{key} is not an item of {row}"
        raise ValueError(msg)
    if chip.reason and not chip.worn:
        raise ValueError(chip.reason)
    worn = _toggle(current.worn, row, chip, answer.decklist)
    return replace(current, worn=worn)


def edit_leave_empty(deck_id: int, draft: EditDraft | None, subject: str) -> EditDraft:
    """Return the draft with the pending group ``subject`` left empty."""
    current = _open(deck_id, draft)
    return replace(current, worn=_leave_empty(current.worn, subject))


def edit_is_clean(draft: EditDraft) -> bool:
    """Whether the draft equals the saved deck (the screen then drops it)."""
    return not _dirty(draft)


def edit_save(draft: EditDraft) -> tuple[Confirmed, str]:
    """Save the edit like a sync; return what was written and its message.

    Raises:
        StaleSyncError, ReviewPendingError, SyncError: see ``confirm_sync``.

    """
    answer = _answer(draft)
    if not answer.ready:
        msg = "Pick the open equipment before saving."
        raise ValueError(msg)
    result = save_edit(draft.staged, answer)
    name = result.deck_name
    if result.pending:
        message = (
            f"Saved for review: {name} keeps its last approved state until you "
            "finish the review."
        )
    elif result.version_added:
        message = f"Saved {name}: a new version."
    else:
        message = f"Saved {name}."
    return result, message
