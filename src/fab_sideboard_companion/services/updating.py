"""Services: update the open deck from a new Fabrary export (the new app's dialog).

``UpdateDraft`` is what the drafts store keeps between the steps: the exports
and their staged sync. It is frozen; every step returns a new one. Nothing is
saved until ``update_confirm``, which works like a sync's Confirm (a sync that
changes a matchup is stored as a pending review, see ``review_flow``).
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.changes import matchup_inbox
from fab_sideboard_companion.changes.review import ReviewPendingError
from fab_sideboard_companion.changes.sync_target import SyncTarget
from fab_sideboard_companion.importers import ImportFailedError
from fab_sideboard_companion.services import import_box
from fab_sideboard_companion.services.core import _session
from fab_sideboard_companion.services.importing import (
    confirm_sync,
    parse_items,
    stage_sync,
)
from fab_sideboard_companion.services.review_flow import (
    export_diff,
    initial_worn,
    loadout_answer,
)
from fab_sideboard_companion.services.views import update_views
from fab_sideboard_companion.store import pending, repo

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fab_sideboard_companion.changes.sync_stage import StagedSync
    from fab_sideboard_companion.domain.enums import PdfSplitMode
    from fab_sideboard_companion.importers import ParsedExports
    from fab_sideboard_companion.services.views.models import Confirmed

LOCKED_NOTICE = (
    "A review is waiting for this deck. Finish or discard it before updating."
)


@dataclass(frozen=True)
class UpdateDraft:
    """An update in progress: the exports read and the sync staged from them."""

    parsed: ParsedExports
    staged: StagedSync


@dataclass(frozen=True)
class UpdateResult:
    """What confirming an update did, for the deck's one-time message."""

    confirmed: Confirmed
    matchups_waiting: bool
    """The PDF's matchups wait for the review (or the loadout pick) to finish."""
    warnings: tuple[str, ...]
    """The import's warnings, with the default loadout the update picked."""


def _stage(
    deck_id: int, parsed: ParsedExports, mode: PdfSplitMode | None
) -> StagedSync:
    return stage_sync(parsed, SyncTarget(deck_id), split_mode=mode)


def update_stage(deck_id: int, payload: Sequence[object]) -> UpdateDraft:
    """Read the box's entries and stage them as a sync into ``deck_id``.

    Raises:
        ImportFailedError: an entry was refused, or the exports can't be read.
        ReviewPendingError: the deck waits for its matchup review.
        DeckNotFoundError: no such deck.
        SyncError: another hero than the deck's (a sync never changes it), or the
            last version no longer fits the card data.

    """
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        if pending.load_pending(session, deck) is not None:
            raise ReviewPendingError(LOCKED_NOTICE)
    box = import_box.fill(payload)
    if box.problems:
        raise ImportFailedError(box.problems[0], box.problems)
    if not box.items:
        msg = "Drop or paste a Fabrary export first."
        raise ImportFailedError(msg)
    parsed = parse_items(box.items)
    return UpdateDraft(parsed, _stage(deck_id, parsed, None))


def update_set_split(draft: UpdateDraft, mode: PdfSplitMode) -> UpdateDraft:
    """Stage the same exports again with the PDF split mode ``mode``.

    Raises:
        StaleSyncError, SyncError: see ``stage_sync``.

    """
    deck_id = draft.staged.before.deck_id if draft.staged.before else None
    if deck_id is None:
        msg = "The update has no deck."
        raise ValueError(msg)
    return UpdateDraft(draft.parsed, _stage(deck_id, draft.parsed, mode))


def update_view(draft: UpdateDraft) -> update_views.UpdateView:
    """Return what the update review shows."""
    staged = draft.staged
    before = staged.before
    previous = staged.previous
    if before is None or previous is None:
        msg = "The update has no approved version to compare with."
        raise ValueError(msg)
    log = export_diff(staged.decklist).human_summary()
    return update_views.build(
        staged, previous, tuple(log), has_text=draft.parsed.text is not None
    )


def update_confirm(draft: UpdateDraft) -> UpdateResult:
    """Save the update (``confirm_sync``), re-saving what the deck wears.

    Raises:
        StaleSyncError: the deck or the store moved since the stage.
        ReviewPendingError: the deck already has a pending review.
        SyncError: see ``confirm_sync``.

    """
    staged = draft.staged
    worn = initial_worn(staged.decklist, staged.kept_choice, staged.kept_zones)
    answer = loadout_answer(staged.decklist, worn, staged.kept_choice)
    done = confirm_sync(
        staged, None, answer.choice if answer.ready else None, parsed=draft.parsed
    )
    warnings = staged.export.warnings
    if done.loadout_warning is not None and done.loadout_warning not in warnings:
        warnings = (*warnings, done.loadout_warning)
    pdf = draft.parsed.pdf
    waiting = (
        done.matchups is None
        and pdf is not None
        and bool(pdf.matchups)
        and matchup_inbox.wants_import(staged)
    )
    return UpdateResult(done, waiting, warnings)
