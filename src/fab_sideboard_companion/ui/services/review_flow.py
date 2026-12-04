"""Services: the sync review."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.changes import deck_edit, review, review_apply
from fab_sideboard_companion.changes.diff import diff
from fab_sideboard_companion.changes.sync_stage import SyncError
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.engine.deck_resolution import LoadoutChoiceNeededError
from fab_sideboard_companion.store import repo
from fab_sideboard_companion.ui import (
    review_views,
    views,
)
from fab_sideboard_companion.ui.models import (
    Confirmed,
    format_title,
)
from fab_sideboard_companion.ui.services.core import _cards, _session, today
from fab_sideboard_companion.ui.services.importing import confirm_sync
from fab_sideboard_companion.ui.services.pdf_export import _hero_namer
lazy from fab_sideboard_companion.domain.cards import CardKey

if TYPE_CHECKING:
    from collections.abc import Mapping

    from sqlmodel import Session

    from fab_sideboard_companion.changes.causes import Cause
    from fab_sideboard_companion.changes.diff import DecklistDiff
    from fab_sideboard_companion.changes.sync_stage import StagedSync
    from fab_sideboard_companion.domain.enums import (
        Choice,
        FixKind,
        Format,
    )
    from fab_sideboard_companion.domain.loadout import LoadoutChoice, ModularZones
    from fab_sideboard_companion.domain.matchup import PlanKey
    from fab_sideboard_companion.ui.models import (
        ChoiceNeeded,
        ConflictView,
        EquipmentView,
        ImportNotes,
        ItemChip,
        LoadoutAnswer,
        LoadoutView,
        Metric,
        SplitRow,
        WornState,
    )
    from fab_sideboard_companion.ui.review_views import ReviewView


# --- Review -------------------------------------------------------------------


def review_diff(staged: StagedSync, decklist: DeckList) -> DecklistDiff:
    """Return the diff of ``decklist`` against the last approved version.

    A new deck compares with an empty decklist, so every card is "added".
    """
    previous = staged.previous or DeckList(decklist.hero, _cards())
    return diff(previous, decklist)


def export_diff(decklist: DeckList) -> DecklistDiff:
    """Return ``decklist`` against an empty one: every card of the export, "added"."""
    return diff(DeckList(decklist.hero, _cards()), decklist)


def split_differences(saved: DeckList, fabrary: DeckList) -> tuple[str, ...]:
    """Return the cards two splits place differently (``views.split_differences``)."""
    return views.split_differences(saved, fabrary)


def option_caption(staged: StagedSync, decklist: DeckList) -> str:
    """Return what a split option changes (``views.option_caption``)."""
    return views.option_caption(review_diff(staged, decklist))


def import_notes(deck_id: int, staged: StagedSync) -> ImportNotes:
    """Return the "About this import" box of a new deck (``views.import_notes``)."""
    log = export_diff(staged.decklist).human_summary()
    return views.import_notes(deck_id, staged, log)


# --- Deck page edits and open loadout picks (#127) ------------------------------


def stage_edit(deck_id: int) -> StagedSync:
    """Stage an edit of the saved deck; nothing is saved (``deck_edit.stage_edit``).

    Raises:
        SyncError: no such deck, or its hero no longer fits the card data.

    """
    with _session() as session:
        return deck_edit.stage_edit(session, _cards(), deck_id)


def _new_zones(staged: StagedSync, answer: LoadoutAnswer) -> ModularZones | None:
    """Return the modular slots to write (``None``: as stored)."""
    return None if answer.zones == staged.kept_zones else answer.zones


def save_edit(staged: StagedSync, answer: LoadoutAnswer) -> Confirmed:
    """Save an edit like a sync (``confirm_sync``).

    Raises:
        StaleSyncError, ReviewPendingError, SyncError: see ``confirm_sync``.

    """
    decklist = answer.decklist
    corrected = None if decklist == staged.decklist else decklist
    return confirm_sync(
        deck_edit.edited(staged, decklist),
        corrected,
        answer.choice,
        _new_zones(staged, answer),
    )


def pending_pick(deck_id: int) -> StagedSync | None:
    """Return the pending stage waiting for a loadout pick, if any.

    A stale or unreadable stage gives ``None``: the review page shows why.
    """
    with _session() as session:
        try:
            return review.pending_pick(session, _cards(), deck_id)
        except SyncError, LoadoutChoiceNeededError:
            return None


def answer_pick(deck_id: int, staged: StagedSync, answer: LoadoutAnswer) -> Confirmed:
    """Answer the open pick of ``staged`` with the edits and submit it again; commit.

    Raises:
        SyncError: no pick is open, the choice is illegal, or the stage is stale.

    """
    with _session() as session:
        decklist = None if answer.decklist == staged.decklist else answer.decklist
        answers = review.Answers(decklist, answer.choice, _new_zones(staged, answer))
        outcome = review.answer_pick(session, _cards(), deck_id, answers, today=today())
        name = repo.get_deck(session, deck_id).name
        session.commit()
    if isinstance(outcome, review.Pending):
        return Confirmed(deck_id, name, is_new=False, version_added=False, pending=True)
    added = outcome.result.version_added
    return Confirmed(deck_id, name, is_new=False, version_added=added)


def deck_counts(decklist: DeckList) -> tuple[Metric, Metric, Metric]:
    """Return Decklist, Main Cards and Sideboard Cards (``views.deck_counts``)."""
    return views.deck_counts(decklist)


def count_line(decklist: DeckList) -> str:
    """Return the review's count line (the deck page's labels and captions)."""
    return views.count_line(decklist)


def split_rows(decklist: DeckList, staged: DeckList) -> list[SplitRow]:
    """Return one row per deck card, defaults from ``staged``."""
    return views.split_rows(decklist, staged)


def split_counts(decklist: DeckList) -> tuple[int, int]:
    """Return the deck cards' copies in ``(main, sideboard)``."""
    return views.split_counts(decklist)


def with_side_edits(decklist: DeckList, side: Mapping[CardKey, int]) -> DeckList:
    """Return ``decklist`` with the split editor's sideboard copies of deck cards."""
    return views.with_side_edits(decklist, _cards(), side)


def describe_loadout(
    decklist: DeckList, choice: LoadoutChoice | None
) -> LoadoutView | ChoiceNeeded:
    """Return the default loadout of ``decklist`` with ``choice``."""
    return views.describe_loadout(decklist, _cards(), choice)


def format_name(deck_format: Format) -> str:
    """Return the format as Fabrary writes it ("Classic Constructed")."""
    return format_title(deck_format)


def initial_worn(
    decklist: DeckList,
    kept_choice: LoadoutChoice | None,
    kept_zones: ModularZones = (),
) -> WornState:
    """Return what is worn at the start of an edit (``views.initial_worn``)."""
    return views.initial_worn(decklist, _cards(), kept_choice, kept_zones)


def toggle(state: WornState, row: str, chip: ItemChip, decklist: DeckList) -> WornState:
    """Return ``state`` after a click on an item (``views.toggle``)."""
    return views.toggle(state, row, chip, decklist, _cards())


def same_worn(first: WornState, second: WornState) -> bool:
    """Whether two worn states show the same loadout (``views.same_worn``)."""
    return views.same_worn(first, second, _cards())


def leave_empty(state: WornState, subject: str) -> WornState:
    """Return ``state`` with a pending group left empty (``views.leave_empty``)."""
    return views.leave_empty(state, subject)


def loadout_answer(
    base: DeckList, state: WornState, kept_choice: LoadoutChoice | None
) -> LoadoutAnswer:
    """Return the decklist and choice to confirm (``views.loadout_answer``)."""
    return views.loadout_answer(base, _cards(), state, kept_choice)


def equipment_view(decklist: DeckList, state: WornState) -> EquipmentView:
    """Return the Default loadout section for a worn state (``views.equipment_view``)."""
    return views.equipment_view(decklist, _cards(), state)


def unanswered(state: WornState) -> tuple[ConflictView, ...]:
    """Return the pending groups still to answer (``views.unanswered``)."""
    return views.unanswered(state)


# --- Change review (#30) --------------------------------------------------------


def _open(session: Session, deck_id: int) -> review.Review:
    return review.open_review(session, _cards(), deck_id, today=today())


def review_view(deck_id: int) -> ReviewView | None:
    """Return the deck's pending review for the screen; ``None`` without one.

    A review that can't be shown (stale, unreadable, a loadout needing a
    choice) gives a view with ``problem``: the only way out is Discard.
    """
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        name = deck.name
        try:
            found = _open(session, deck_id)
        except review.NoPendingReviewError, review.LoadoutPickNeededError:
            return None  # an open pick is answered on the deck page
        except (SyncError, LoadoutChoiceNeededError) as error:
            session.rollback()
            return review_views.problem_view(deck_id, name, str(error))
        namer = _hero_namer(session, deck.format, _cards())
        view = review_views.build(found, name, namer.label)
        session.commit()  # open_review may have re-staged after a card data update
    return view


def choose_matchup(deck_id: int, ref: str, plan: PlanKey, choice: Choice) -> None:
    """Save ``choice`` of the cause ``ref`` in the matchup ``plan``.

    Raises:
        ValueError: no such cause, matchup or choice.
        SyncError: the review is stale or gone.

    """
    with _session() as session:
        found = _open(session, deck_id)
        review.choose(session, found, _cause(found, ref), plan, choice)
        session.commit()


def choose_all(deck_id: int, ref: str, choice: Choice) -> None:
    """Save ``choice`` of the cause ``ref`` in every matchup that offers it."""
    with _session() as session:
        found = _open(session, deck_id)
        cause = _cause(found, ref)
        for effect in found.analysis.causes:
            if effect.cause != cause:
                continue
            for change in effect.matchups:
                plan = change.before.matchup.key
                if choice in found.report.choices_for(cause, plan):
                    review.choose(session, found, cause, plan, choice)
        session.commit()


def choose_fix(
    deck_id: int,
    rule_id: str,
    card: CardKey,
    kind: FixKind | None,
    replacement: CardKey | None = None,
) -> None:
    """Save the fix of ``kind`` (and ``replacement``) for the break; ``None`` clears it."""
    with _session() as session:
        found = _open(session, deck_id)
        fix = None
        if kind is not None:
            fix = next(
                (
                    f
                    for broken in (*found.offered, *found.report.breaks)
                    if broken.rule.id == rule_id and broken.card == card
                    for f in broken.fixes
                    if f.kind is kind and f.card == replacement
                ),
                None,
            )
            if fix is None:
                msg = f"No break of rule {rule_id} on {card} offers {kind.value}"
                raise ValueError(msg)
        review.choose_fix(session, found, rule_id, card, fix)
        session.commit()


def apply_review(deck_id: int) -> Confirmed:
    """Approve the pending review and commit.

    Raises:
        ReviewIncompleteError: a Preserve ended in an error.
        SyncError: the review is stale, unreadable or gone.

    """
    with _session() as session:
        applied = review_apply.apply_review(session, _cards(), deck_id, today=today())
        name = repo.get_deck(session, deck_id).name
        session.commit()
    return Confirmed(
        deck_id, name, is_new=False, version_added=applied.result.version_added
    )


def discard_review(deck_id: int) -> None:
    """Drop the deck's pending review and commit."""
    with _session() as session:
        review.discard_pending(session, deck_id)
        session.commit()


def _cause(found: review.Review, ref: str) -> Cause:
    for effect in found.analysis.causes:
        if review.cause_ref(effect.cause) == ref:
            return effect.cause
    msg = f"The review has no cause {ref}"
    raise ValueError(msg)
