"""The import flow's steps, without drawing: read, pick, stage, confirm.

Screens drive the flow through these functions; each catches the library's
errors and leaves the next screen and its message in the session state.
"""

from typing import TYPE_CHECKING

from fab_sideboard_companion.changes.matchup_import import (
    HeroAnswer,
    MatchupImportError,
    StaleMatchupImportError,
)
from fab_sideboard_companion.changes.sync_stage import (
    FormatNeededError,
    StaleSyncError,
    SyncError,
)
from fab_sideboard_companion.changes.sync_target import NEW_DECK, DeckChoice
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import PlanKind
from fab_sideboard_companion.engine.deck_resolution import LoadoutChoiceNeededError
from fab_sideboard_companion.importers import ImportFailedError, ParsedExports
from fab_sideboard_companion.ui import markup, services, state, views
from fab_sideboard_companion.ui.state import Flash, Page

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fab_sideboard_companion.changes.matchup_import import StagedMatchupImport
    from fab_sideboard_companion.changes.sync_stage import StagedSync
    from fab_sideboard_companion.changes.sync_target import SyncTarget
    from fab_sideboard_companion.domain.enums import Format, PdfSplitMode
    from fab_sideboard_companion.domain.loadout import LoadoutChoice
    from fab_sideboard_companion.ui.import_box import ImportItem
    from fab_sideboard_companion.ui.models import (
        Confirmed,
        DroppedFile,
        LoadoutAnswer,
        MatchupImportView,
    )


def _failed(error: ImportFailedError) -> None:
    state.put(state.IMPORT_ERROR, (error.reason, error.problems))
    state.go(Page.IMPORT)


def read_exports(items: Sequence[ImportItem]) -> None:
    """Parse what the box holds, then pick the target: a choice, or the review."""
    state.drop_matchup_offer()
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
        result = services.confirm_sync(staged)
    except SyncError as error:
        state.put(state.STAGED, None)
        state.put(state.STAGE_ERROR, str(error))
        state.go(Page.REVIEW)
        return
    _confirmed(staged, result)


def confirm(staged: StagedSync, loadout_choice: LoadoutChoice | None) -> None:
    """Confirm the sync review; on success open the deck with a one-time message."""
    try:
        result = services.confirm_sync(staged, None, loadout_choice)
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
        "you apply the review."
    )


def _confirmed(staged: StagedSync, result: Confirmed) -> None:
    """Open the confirmed deck with a one-time message.

    A new deck gets the "About this import" box and, from exports with a PDF
    that has matchups, the matchup import offer (Board A); both are set after
    the deck is opened (``drop_flow``).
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
    state.flash(Flash.SUCCESS, message)
    state.drop_flow()
    state.open_deck(result.deck_id)
    if not result.is_new:
        return
    state.put(state.IMPORT_NOTES, services.import_notes(result.deck_id, staged))
    if parsed is not None and parsed.pdf and parsed.pdf.matchups:
        state.put(state.MATCHUP_OFFER, (result.deck_id, parsed))


# --- Deck page edits and open loadout picks (#127) ------------------------------


def start_edit(deck_id: int) -> None:
    """Open the deck page's editor on the deck as stored."""
    state.drop_deck_edit()
    try:
        staged = services.stage_edit(deck_id)
    except SyncError as error:
        state.flash(Flash.ERROR, markup.plain(str(error)))
        return
    state.put(state.DECK_EDIT, staged)


def save_edit(staged: StagedSync, answer: LoadoutAnswer) -> None:
    """Save the deck page's edit like a sync; a refusal keeps the editor open."""
    try:
        result = services.save_edit(staged, answer.decklist, answer.choice)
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
    state.flash(Flash.SUCCESS, message)


def save_pick(deck_id: int, choice: LoadoutChoice) -> None:
    """Answer the pending change's loadout pick."""
    try:
        result = services.answer_pick(deck_id, choice)
    except SyncError as error:
        state.put(state.REVIEW_ERROR, str(error))
        return
    state.drop_deck_edit()
    if result.pending:
        message = (
            f"Loadout picked: some matchups of {result.deck_name} change. Review "
            "them before the new decklist applies."
        )
    else:
        message = f"Loadout picked: {result.deck_name} is up to date."
    state.flash(Flash.SUCCESS, message)


# --- Change review (#30) -------------------------------------------------------


def apply_change_review(deck_id: int) -> None:
    """Approve the deck's pending review and open the deck with a message."""
    state.put(state.CHANGE_REVIEW_ERROR, None)
    try:
        result = services.apply_review(deck_id)
    except SyncError as error:  # incl. ReviewIncompleteError, StaleSyncError
        state.put(state.CHANGE_REVIEW_ERROR, str(error))
        return
    suffix = "a new version was saved" if result.version_added else "no new version"
    state.flash(Flash.SUCCESS, f"Applied the review of {result.deck_name}: {suffix}.")
    state.drop_change_review_page()
    state.open_deck(deck_id)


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


# --- Matchup import (#18) -------------------------------------------------------


def _matchup_failed(reason: str, problems: tuple[str, ...] = ()) -> None:
    state.put(state.MATCHUP_ERROR, (reason, problems))
    state.go(Page.HOME)


def stage_matchups(deck_id: int, parsed: ParsedExports) -> None:
    """Stage the PDF's matchups for the deck and open the import screen.

    The hero and plan pickers' preselection is written to the session once here
    (never as a widget default). A failure is shown in Deck settings.
    """
    state.put(state.MATCHUP_ERROR, None)
    try:
        staged = services.stage_matchup_import(deck_id, parsed)
    except LoadoutChoiceNeededError as error:
        _matchup_failed(str(error))
        return
    except MatchupImportError as error:
        _matchup_failed("The matchups can't be imported.", error.problems)
        return
    state.drop_matchup_import()
    state.drop_matchup_offer()
    state.put(
        state.MATCHUP_STAGE_COUNT, int(str(state.get(state.MATCHUP_STAGE_COUNT, 0))) + 1
    )
    state.put(state.MATCHUP_STAGE, staged)
    state.put(state.MATCHUP_PARSED, parsed)
    for question in staged.hero_questions:
        state.put(
            state.matchup_key("heroes", question.index),
            [key for key in question.preselected if key in staged.offered],
        )
        state.put(state.matchup_key("plan", question.index), question.kind)
        if question.target is not None:
            state.put(state.matchup_key("use", question.index), state.USE_TARGET)
            state.put(state.matchup_key("target", question.index), question.target)
    state.go(Page.MATCHUP_IMPORT)


def read_matchup_pdf(deck_id: int, dropped: DroppedFile) -> None:
    """Read a decklist registration pdf dropped in Deck settings, then stage it."""
    state.put(state.MATCHUP_ERROR, None)
    try:
        parsed = services.parse_inputs(None, dropped)
    except ImportFailedError as error:
        _matchup_failed(error.reason, error.problems)
        return
    if parsed.pdf is None:
        _matchup_failed("Drop the decklist registration pdf (a .pdf file).")
        return
    stage_matchups(deck_id, parsed)


def hero_picks(staged: StagedMatchupImport) -> dict[int, HeroAnswer]:
    """Return the heroes and plan picked per hero question (no heroes: skip)."""
    picks: dict[int, HeroAnswer] = {}
    for question in staged.hero_questions:
        if state.get(state.matchup_key("use", question.index)) == state.USE_TARGET:
            value = state.get(state.matchup_key("target", question.index))
            heroes = (value,) if isinstance(value, CardKey) else ()
        else:
            value = state.get(state.matchup_key("heroes", question.index))
            heroes = tuple(value) if isinstance(value, list) else ()
        kind = state.get(state.matchup_key("plan", question.index))
        kind = kind if isinstance(kind, PlanKind) else question.kind
        name = ""
        if kind is PlanKind.CUSTOM:
            typed = state.get(state.matchup_key("name", question.index))
            name = (question.variant_name if typed is None else str(typed)).strip()
        picks[question.index] = HeroAnswer(heroes, kind, name)
    return picks


def pick_equipment(index: int, subject: str, key: CardKey) -> None:
    """Answer one conflict of a matchup's loadout question."""
    state.matchup_picks().setdefault(index, {})[subject] = key


def confirm_matchups(staged: StagedMatchupImport, view: MatchupImportView) -> None:
    """Import the staged matchups; on success open the deck with the info box."""
    answers = {
        pick.index: pick.choice for pick in view.picks if pick.choice is not None
    }
    state.put(state.MATCHUP_CONFIRM_ERROR, None)
    try:
        result = services.confirm_matchup_import(staged, hero_picks(staged), answers)
    except StaleMatchupImportError as error:
        state.put(state.MATCHUP_STALE, str(error))
        return
    except MatchupImportError as error:
        state.put(state.MATCHUP_CONFIRM_ERROR, "; ".join(error.problems))
        return
    state.flash(Flash.INFO, views.imported_message(result))
    state.drop_matchup_import()
    state.open_deck(staged.deck_id)
    if services.suggestions(staged.deck_id):
        state.put(state.SUGGESTION_OFFER, staged.deck_id)


def stage_matchups_again() -> None:
    """Stage the kept PDF again for the same deck (after a stale stage)."""
    staged = state.matchup_stage()
    parsed = state.get(state.MATCHUP_PARSED)
    if staged is None or not isinstance(parsed, ParsedExports):
        cancel_matchups()
        return
    stage_matchups(staged.deck_id, parsed)


def cancel_matchups() -> None:
    """Drop the matchup import; back to the deck page."""
    state.drop_matchup_import()
    state.go(Page.HOME)
