"""The update routes: a new export staged into the open deck, and the change review.

An update in progress is an ``UpdateDraft`` in the drafts store; the pending
review is stored with the deck, so it survives a restart. Plain ``def``
routes; each ``operation_id`` is its function's name.
"""

from types import SimpleNamespace
from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, Depends, Path, Query, Response

from fab_sideboard_companion import services
from fab_sideboard_companion.api.errors import NoReviewError
from fab_sideboard_companion.api.routes import (
    MAX_ID,
    Drafts,
    decks_router,
    require_ready,
)
from fab_sideboard_companion.api.schemas import entry_payload
from fab_sideboard_companion.api.update_schemas import (
    ChoiceAllIn,
    ChoiceIn,
    ConfirmIn,
    CoreIn,
    FixIn,
    ReviewOut,
    ReviewState,
    SplitIn,
    UpdatedOut,
    UpdateIn,
    UpdateOut,
    UpdateViewOut,
)
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.services.drafts import DraftNotFoundError

if TYPE_CHECKING:
    from fab_sideboard_companion.services.views.models import Confirmed

__all__ = ["update_router"]

DeckId = Annotated[int, Path(ge=1, le=MAX_ID)]

update_router = APIRouter(
    prefix="/api",
    dependencies=[Depends(require_ready)],
    responses=decks_router.responses,
)


def _of_deck(deck_id: int, draft: services.UpdateDraft) -> services.UpdateDraft:
    """Return ``draft`` if it is an update of this deck."""
    before = draft.staged.before
    if before is None or before.deck_id != deck_id:
        msg = "That update belongs to another deck."
        raise DraftNotFoundError(msg)
    return draft


def _shown(draft_id: str, draft: services.UpdateDraft) -> UpdateOut:
    view = UpdateViewOut.model_validate(services.update_view(draft))
    return UpdateOut(draft=draft_id, view=view)


@update_router.post(
    "/decks/{deck_id}/update", operation_id="stage_update", response_model=UpdateOut
)
def stage_update(deck_id: DeckId, body: UpdateIn, store: Drafts) -> UpdateOut:
    """Read the entries and stage them as a sync into the open deck; nothing is saved."""
    if body.replace is not None:
        store.remove(body.replace)
    made = services.update_stage(deck_id, entry_payload(body.entries))
    return _shown(store.add(made), made)


@update_router.post(
    "/decks/{deck_id}/update/split",
    operation_id="set_update_split",
    response_model=UpdateOut,
)
def set_update_split(deck_id: DeckId, body: SplitIn, store: Drafts) -> UpdateOut:
    """Stage the same exports again with the chosen PDF split mode."""
    draft = _of_deck(deck_id, store.get(body.draft, services.UpdateDraft))
    made = services.update_set_split(draft, body.split_mode)
    store.replace(body.draft, made)
    return _shown(body.draft, made)


def _updated(
    done: Confirmed, *, waiting: bool, warnings: tuple[str, ...]
) -> UpdatedOut:
    return UpdatedOut(
        deck_id=done.deck_id,
        deck_name=done.deck_name,
        pending=done.pending,
        version_added=done.version_added,
        matchups_created=0 if done.matchups is None else len(done.matchups.created),
        matchups_waiting=waiting,
        warnings=list(warnings),
    )


@update_router.post(
    "/decks/{deck_id}/update/confirm",
    operation_id="confirm_update",
    response_model=UpdatedOut,
)
def confirm_update(deck_id: DeckId, body: ConfirmIn, store: Drafts) -> UpdatedOut:
    """Save the update: at once, or as a pending review when a matchup changes."""
    draft = _of_deck(deck_id, store.get(body.draft, services.UpdateDraft))
    done = services.update_confirm(draft)
    store.remove(body.draft)
    return _updated(
        done.confirmed, waiting=done.matchups_waiting, warnings=done.warnings
    )


@update_router.delete("/updates", operation_id="cancel_update", status_code=204)
def cancel_update(store: Drafts, draft: Annotated[str, Query()]) -> Response:
    """Drop the draft; an unknown one is no error."""
    store.remove(draft)
    return Response(status_code=204)


# --- The change review ----------------------------------------------------------------


def _review(deck_id: int) -> ReviewOut:
    """Return the pending review as sent; 404 without one."""
    view = services.review_view(deck_id)
    if view is None:
        if services.pending_pick(deck_id) is None:
            raise NoReviewError
        name = services.deck_name(deck_id)
        shown = SimpleNamespace(
            state=ReviewState.NEEDS_PICK,
            name=name,
            changes=(),
            breaks=(),
            causes=(),
            matchups=0,
            preserving=0,
            blockers=(),
            problem=None,
            can_apply=False,
            core=(),
        )
        return ReviewOut.model_validate(shown)
    shown = SimpleNamespace(
        state=ReviewState.REVIEW,
        name=view.name,
        changes=view.changes,
        breaks=view.breaks,
        causes=view.causes,
        matchups=view.matchups,
        preserving=view.preserving,
        blockers=view.blockers,
        problem=view.problem,
        can_apply=view.can_apply,
        core=view.core,
    )
    return ReviewOut.model_validate(shown)


@update_router.get(
    "/decks/{deck_id}/review", operation_id="deck_review", response_model=ReviewOut
)
def deck_review(deck_id: DeckId) -> ReviewOut:
    """Return the deck's pending review (404 `no_review` without one)."""
    return _review(deck_id)


@update_router.put(
    "/decks/{deck_id}/review/choice",
    operation_id="choose_review_matchup",
    response_model=ReviewOut,
)
def choose_review_matchup(deck_id: DeckId, body: ChoiceIn) -> ReviewOut:
    """Choose Apply or Ignore of a cause for one matchup."""
    services.choose_matchup(deck_id, body.ref, body.plan.key(), body.choice)
    return _review(deck_id)


@update_router.put(
    "/decks/{deck_id}/review/choice-all",
    operation_id="choose_review_all",
    response_model=ReviewOut,
)
def choose_review_all(deck_id: DeckId, body: ChoiceAllIn) -> ReviewOut:
    """Choose Apply or Ignore of a cause for every matchup that offers it."""
    services.choose_all(deck_id, body.ref, body.choice)
    return _review(deck_id)


@update_router.put(
    "/decks/{deck_id}/review/core",
    operation_id="choose_review_core",
    response_model=ReviewOut,
)
def choose_review_core(deck_id: DeckId, body: CoreIn) -> ReviewOut:
    """Choose whether a suggested card ends core."""
    services.choose_core(
        deck_id, CardKey(body.card.name, body.card.pitch), core=body.core
    )
    return _review(deck_id)


@update_router.put(
    "/decks/{deck_id}/review/fix",
    operation_id="choose_review_fix",
    response_model=ReviewOut,
)
def choose_review_fix(deck_id: DeckId, body: FixIn) -> ReviewOut:
    """Choose the fix of a broken rule; no kind clears it."""
    replacement = (
        None
        if body.replacement is None
        else CardKey(body.replacement.name, body.replacement.pitch)
    )
    services.choose_fix(
        deck_id,
        body.rule_id,
        CardKey(body.card.name, body.card.pitch),
        body.kind,
        replacement,
    )
    return _review(deck_id)


@update_router.post(
    "/decks/{deck_id}/review/apply",
    operation_id="apply_review",
    response_model=UpdatedOut,
)
def apply_review(deck_id: DeckId) -> UpdatedOut:
    """Finish the review: save the update with the choices."""
    done = services.apply_review(deck_id)
    return _updated(done, waiting=False, warnings=())


@update_router.delete(
    "/decks/{deck_id}/review", operation_id="discard_review", status_code=204
)
def discard_review(deck_id: DeckId) -> Response:
    """Drop the pending review (and the Fabrary matchups it held)."""
    services.discard_review(deck_id)
    return Response(status_code=204)
