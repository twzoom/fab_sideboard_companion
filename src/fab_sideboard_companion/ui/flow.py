"""The import flow's steps, without drawing: read, pick, stage, confirm.

Screens drive the flow through these functions; each catches the library's
errors and leaves the next screen and its message in the session state.
"""

from dataclasses import replace
from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion.changes import matchup_inbox
from fab_sideboard_companion.changes.matchup_import import (
    HeroAnswer,
    MatchupImportError,
)
from fab_sideboard_companion.changes.matchup_inbox import EntryAnswer
from fab_sideboard_companion.changes.sync_stage import (
    FormatNeededError,
    StaleSyncError,
    SyncError,
)
from fab_sideboard_companion.changes.sync_target import NEW_DECK, DeckChoice
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import PlanKind
from fab_sideboard_companion.importers import ImportFailedError, ParsedExports
from fab_sideboard_companion.ui import services, state, views
from fab_sideboard_companion.ui.state import Flash, Page

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fab_sideboard_companion.changes.matchup_import import (
        HeroQuestion,
        StagedMatchupImport,
    )
    from fab_sideboard_companion.changes.sync_stage import StagedChange, StagedSync
    from fab_sideboard_companion.changes.sync_target import SyncTarget
    from fab_sideboard_companion.domain.enums import Format, PdfSplitMode
    from fab_sideboard_companion.domain.loadout import LoadoutChoice
    from fab_sideboard_companion.ui.import_box import ImportItem
    from fab_sideboard_companion.ui.models import (
        Confirmed,
        LoadoutAnswer,
        MatchupImportView,
    )


def _failed(error: ImportFailedError) -> None:
    state.put(state.IMPORT_ERROR, (error.reason, error.problems))
    state.go(Page.IMPORT)


def read_exports(items: Sequence[ImportItem]) -> None:
    """Parse what the box holds, then pick the target: a choice, or the review."""
    state.drop_import_notes()
    try:
        parsed = services.parse_items(items)
    except ImportFailedError as error:
        _failed(error)
        return
    state.drop_flow()
    state.put(state.PARSED, parsed)
    pick()


def pick() -> None:
    """Pick the target of the parsed exports and show the next step.

    A new deck whose format is open asks for it on the target page first.
    """
    parsed = state.parsed()
    if parsed is None:
        state.go(Page.IMPORT)
        return
    state.drop_choice_widgets()
    target = services.pick_target(parsed, state.open_deck_id())
    if isinstance(target, DeckChoice):
        state.put(state.CHOICE, target)
        state.go(Page.CHOICE)
        return
    if target == NEW_DECK and parsed.format is None:
        state.put(state.CHOICE, None)
        state.put(state.FORMAT_STEP, value=True)
        state.go(Page.CHOICE)
        return
    stage(target)


def stage(
    target: SyncTarget, fmt: Format | None = None, copy_from: int | None = None
) -> None:
    """Stage the parsed exports into ``target`` (forgetting a chosen split mode).

    ``fmt`` is the format picked for a new deck whose format is open;
    ``copy_from`` the saved deck a new deck copies its plan from (a sync never
    copies). Both are kept for later stages of the same target.
    """
    state.put(state.SPLIT_CHOICE, None)
    state.put(state.FORMAT_CHOICE, fmt)
    state.put(state.COPY_CHOICE, copy_from if target == NEW_DECK else None)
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
        staged = services.stage_sync(
            parsed,
            target,
            state.split_choice(),
            fmt=state.format_choice(),
            copy_from=state.copy_choice(),
        )
    except FormatNeededError:
        state.put(state.STAGED, None)
        pick()
        return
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
    if staged.is_new:  # a new deck has no review
        _create(staged)
        return
    state.put(state.STAGED, staged)
    state.go(Page.REVIEW)


def stage_again() -> None:
    """Stage the kept exports again into the same target (after a stale stage)."""
    target = state.chosen_target()
    if target is None:
        pick()
        return
    _stage(target)


def _create(staged: StagedSync) -> None:
    """Create the new deck at once; a failure shows on the stage-error page."""
    try:
        result = services.confirm_sync(staged, parsed=state.parsed())
    except SyncError as error:
        state.put(state.STAGED, None)
        state.put(state.STAGE_ERROR, str(error))
        state.go(Page.REVIEW)
        return
    _confirmed(staged, result)


def confirm(staged: StagedSync, loadout_choice: LoadoutChoice | None) -> None:
    """Confirm the sync review; on success open the deck with a one-time message."""
    try:
        result = services.confirm_sync(
            staged, None, loadout_choice, parsed=state.parsed()
        )
    except StaleSyncError as error:
        state.put(state.REVIEW_STALE, str(error))
        return
    except SyncError as error:
        state.put(state.REVIEW_ERROR, str(error))
        return
    _confirmed(staged, result)


def _pending_message(result: Confirmed) -> str:
    if services.pending_pick(result.deck_id) is not None:
        return (
            f"Saved for review: pick {result.deck_name}'s default loadout on its "
            "Deck tab. Until then it keeps its last approved state."
        )
    return (
        f"Saved for review: {result.deck_name} keeps its last approved state until "
        "you finish the review."
    )


def _confirmed(staged: StagedSync, result: Confirmed) -> None:
    """Open the confirmed deck with a one-time message.

    A new deck gets the "About this import" box; it is set after the deck is
    opened (``drop_flow``). What the automatic Fabrary matchup import did is
    part of the message (and of the box).
    """
    parsed = state.parsed()
    if result.is_new:
        message = f"Created {result.deck_name}."
    elif result.version_added:
        message = f"Synced {result.deck_name}: a new version was saved."
    else:
        message = (
            f"Synced {result.deck_name}: no new version: the decklist is unchanged."
        )
    if result.pending:
        message = _pending_message(result)
    held = _held_text(staged, parsed, result)
    message = _with_matchups(message, result, held)
    state.flash(Flash.SUCCESS, message)
    state.drop_flow()
    state.open_deck(result.deck_id)
    _offer_suggestions(result)
    if not result.is_new:
        return
    notes = services.import_notes(result.deck_id, staged)
    text = _matchups_text(result, held)
    state.put(state.IMPORT_NOTES, replace(notes, matchups=text))


def _held_text(
    staged: StagedSync, parsed: ParsedExports | None, result: Confirmed
) -> str | None:
    """Return why the PDF's matchups wait, when they do."""
    if result.matchups is not None or parsed is None:
        return None
    if not (parsed.pdf and parsed.pdf.matchups and matchup_inbox.wants_import(staged)):
        return None
    if result.pending:
        return "Its Fabrary matchups are imported once you apply the review."
    return "Its Fabrary matchups are imported once the default loadout is picked."


def _matchups_text(result: Confirmed, held: str | None) -> str | None:
    if result.matchups is not None:
        return views.matchups_message(result.matchups)
    return held


def _with_matchups(message: str, result: Confirmed, held: str | None = None) -> str:
    """Append what the Fabrary matchup import did (or waits for) to ``message``."""
    text = _matchups_text(result, held)
    return message if text is None else f"{message} {text}"


def _offer_suggestions(result: Confirmed) -> None:
    """Offer the rule suggestions after matchups were imported."""
    if (
        result.matchups
        and result.matchups.created
        and services.suggestions(result.deck_id)
    ):
        state.put(state.SUGGESTION_OFFER, result.deck_id)


# --- Deck page edits and open loadout picks -------------------------------------


def save_edit(staged: StagedChange, answer: LoadoutAnswer) -> None:
    """Save the deck page's edit like a sync; a refusal keeps the editor open."""
    try:
        result = services.save_edit(staged, answer)
    except SyncError as error:
        state.put(state.DECK_EDIT_ERROR, str(error))
        return
    state.drop_deck_edit()
    if result.pending:
        message = _pending_message(result)
    elif result.version_added:
        message = f"Saved {result.deck_name}: a new version."
    else:
        message = f"Saved {result.deck_name}."
    state.flash(Flash.SUCCESS, _with_matchups(message, result))
    _offer_suggestions(result)


def save_pick(deck_id: int, staged: StagedChange, answer: LoadoutAnswer) -> None:
    """Save the pending change with its loadout pick and the edits."""
    try:
        result = services.answer_pick(deck_id, staged, answer)
    except SyncError as error:
        state.put(state.DECK_EDIT_ERROR, str(error))
        return
    state.drop_deck_edit()
    if result.pending:
        message = (
            f"Loadout picked: some matchups of {result.deck_name} change. Review "
            "them before the new decklist applies."
        )
    else:
        message = f"Loadout picked: {result.deck_name} is up to date."
    state.flash(Flash.SUCCESS, _with_matchups(message, result))
    _offer_suggestions(result)


# --- Change review -------------------------------------------------------------


def apply_change_review(deck_id: int) -> None:
    """Approve the deck's pending review and open the deck with a message."""
    state.put(state.CHANGE_REVIEW_ERROR, None)
    try:
        result = services.apply_review(deck_id)
    except SyncError as error:  # incl. ReviewIncompleteError, StaleSyncError
        state.put(state.CHANGE_REVIEW_ERROR, str(error))
        return
    suffix = "a new version was saved" if result.version_added else "no new version"
    message = f"Finished the review of {result.deck_name}: {suffix}."
    state.flash(Flash.SUCCESS, _with_matchups(message, result))
    state.drop_change_review_page()
    state.open_deck(deck_id)
    _offer_suggestions(result)


def discard_change_review(deck_id: int) -> None:
    """Drop the deck's pending review and open the deck."""
    try:
        services.discard_review(deck_id)
    except SyncError as error:
        state.put(state.CHANGE_REVIEW_ERROR, str(error))
        return
    state.flash(Flash.INFO, "Review discarded: the deck stays as it was.")
    state.drop_change_review_page()
    state.open_deck(deck_id)


def cancel() -> None:
    """Drop the parsed exports, the box and the stage; back to the open deck."""
    state.drop_flow()
    state.drop_import_box()
    state.go(Page.HOME)


# --- Fabrary matchup entries ----------------------------------------------------


def _seed_entry(staged: StagedMatchupImport, question: HeroQuestion) -> None:
    """Write an entry's preselection to the session once (never as a widget default)."""
    key = state.inbox_key("heroes", question.name)
    if key in st.session_state:
        return
    state.put(key, [hero for hero in question.preselected if hero in staged.offered])
    state.put(state.inbox_key("plan", question.name), question.kind)
    if question.target is not None:
        state.put(state.inbox_key("use", question.name), state.USE_TARGET)
        state.put(state.inbox_key("target", question.name), question.target)


def seed_entries(staged: StagedMatchupImport) -> None:
    """Preselect every entry of the stage that has no picks yet."""
    for question in staged.hero_questions:
        _seed_entry(staged, question)


def entry_answer(question: HeroQuestion) -> HeroAnswer:
    """Return the heroes (or target) and plan picked for an entry (none: not yet)."""
    name = question.name
    if state.get(state.inbox_key("use", name)) == state.USE_TARGET:
        value = state.get(state.inbox_key("target", name))
        heroes = (value,) if isinstance(value, CardKey) else ()
    else:
        value = state.get(state.inbox_key("heroes", name))
        heroes = tuple(value) if isinstance(value, list) else ()
    kind = state.get(state.inbox_key("plan", name))
    kind = kind if isinstance(kind, PlanKind) else question.kind
    custom = ""
    if kind is PlanKind.CUSTOM:
        typed = state.get(state.inbox_key("name", name))
        custom = (question.variant_name if typed is None else str(typed)).strip()
    return HeroAnswer(heroes, kind, custom)


def pick_equipment(name: str, subject: str, key: CardKey) -> None:
    """Answer one conflict of an entry's loadout question."""
    state.inbox_picks().setdefault(name, {})[subject] = key


def create_entry(
    deck_id: int,
    staged: StagedMatchupImport,
    question: HeroQuestion,
    view: MatchupImportView,
) -> None:
    """Create the matchups of one entry from its picks; stay on the Matchups tab."""
    state.put(state.inbox_key("error", question.name), None)
    loadout = {
        pick.index: pick.choice
        for pick in view.picks
        if pick.index == question.index and pick.choice is not None
    }
    answer = EntryAnswer(question.name, entry_answer(question), loadout)
    try:
        result = services.resolve_entry(staged, answer)
    except MatchupImportError as error:
        state.put(state.inbox_key("error", question.name), "; ".join(error.problems))
        return
    state.drop_inbox_entry(question.name)
    count = views.counted(len(result.created), "matchup")
    state.flash(Flash.INFO, f"Created {count} from Fabrary matchup {question.name}.")
    if result.created and services.suggestions(deck_id):
        state.put(state.SUGGESTION_OFFER, deck_id)


def skip_entry(deck_id: int, name: str) -> None:
    """Skip an entry for good: its name never comes back."""
    services.skip_entry(deck_id, name)
    state.drop_inbox_entry(name)
