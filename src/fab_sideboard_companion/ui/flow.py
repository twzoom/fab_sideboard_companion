"""The import flow's steps, without drawing: read, pick, stage, confirm.

Screens drive the flow through these functions; each catches the library's
errors and leaves the next screen and its message in the session state.
"""

from typing import TYPE_CHECKING

from fab_sideboard_companion.changes.sync import (
    DeckChoice,
    StaleSyncError,
    SyncError,
)
from fab_sideboard_companion.importers import ImportFailedError
from fab_sideboard_companion.ui import services, state
from fab_sideboard_companion.ui.state import Flash, Page

if TYPE_CHECKING:
    from fab_sideboard_companion.changes.sync import StagedSync, SyncTarget
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.enums import PdfSplitMode
    from fab_sideboard_companion.domain.loadout import LoadoutChoice
    from fab_sideboard_companion.ui.models import DroppedFile


def _failed(error: ImportFailedError) -> None:
    state.put(state.IMPORT_ERROR, (error.reason, error.problems))
    state.go(Page.IMPORT)


def read_exports(text: str | None, dropped: DroppedFile | None) -> None:
    """Parse the inputs, then pick the target: a choice, or straight to the review."""
    try:
        parsed = services.parse_inputs(text, dropped)
    except ImportFailedError as error:
        _failed(error)
        return
    state.drop_flow()
    state.put(state.PARSED, parsed)
    pick()


def pick() -> None:
    """Pick the target of the parsed exports and show the next step."""
    parsed = state.parsed()
    if parsed is None:
        state.go(Page.IMPORT)
        return
    target = services.pick_target(parsed, state.open_deck_id())
    if isinstance(target, DeckChoice):
        state.put(state.CHOICE, target)
        state.go(Page.CHOICE)
        return
    stage(target)


def stage(target: SyncTarget) -> None:
    """Stage the parsed exports into ``target`` (forgetting a chosen split mode)."""
    state.put(state.SPLIT_CHOICE, None)
    _stage(target)


def choose_split_mode(mode: PdfSplitMode) -> None:
    """Stage the same target again with the review's chosen split mode.

    Nothing is saved; a re-stage drops the split edits, loadout picks and
    worn state. Without a target it falls back to ``pick``.
    """
    target = state.chosen_target()
    if target is None:
        pick()
        return
    state.put(state.SPLIT_CHOICE, mode)
    _stage(target)


def _stage(target: SyncTarget) -> None:
    parsed = state.parsed()
    if parsed is None:
        state.go(Page.IMPORT)
        return
    state.keep_target(target)
    for key in (state.STAGE_ERROR, state.REVIEW_ERROR, state.REVIEW_STALE):
        state.put(key, None)
    try:
        staged = services.stage_sync(parsed, target, state.split_choice())
    except StaleSyncError as error:
        state.put(state.CHOICE_ERROR, str(error))
        state.put(state.STAGED, None)
        pick()
        return
    except SyncError as error:
        state.put(state.STAGED, None)
        state.put(state.STAGE_ERROR, str(error))
        state.go(Page.REVIEW)
        return
    except ImportFailedError as error:
        _failed(error)
        return
    state.put(state.CHOICE_ERROR, None)
    state.put(state.STAGED, staged)
    state.put(state.SIDE_EDITS, {})
    state.drop_worn()
    state.go(Page.REVIEW)


def stage_again() -> None:
    """Stage the kept exports again into the same target (after a stale stage)."""
    target = state.chosen_target()
    if target is None:
        pick()
        return
    _stage(target)


def confirm(
    staged: StagedSync,
    decklist: DeckList | None,
    loadout_choice: LoadoutChoice | None,
) -> None:
    """Confirm the review; on success open the deck with a one-time message."""
    try:
        result = services.confirm_sync(staged, decklist, loadout_choice)
    except StaleSyncError as error:
        state.put(state.REVIEW_STALE, str(error))
        return
    except SyncError as error:
        state.put(state.REVIEW_ERROR, str(error))
        return
    if result.is_new:
        message = f"Created {result.deck_name}."
    elif result.version_added:
        message = f"Synced {result.deck_name}: a new version was saved."
    else:
        message = (
            f"Synced {result.deck_name}: no new version: the decklist is unchanged."
        )
    state.flash(Flash.SUCCESS, message)
    state.drop_flow()
    state.open_deck(result.deck_id)


def cancel() -> None:
    """Drop the parsed exports and the stage; back to the open deck or the list."""
    state.drop_flow()
    state.go(Page.HOME)
