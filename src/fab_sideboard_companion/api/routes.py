"""The API's routes: the app's status, its icons, the decks, imports and a deck's pdf.

Plain ``def`` routes: FastAPI runs them in its thread pool. Each route's
``operation_id`` is its function's name (the generated client's method name).
"""

from typing import TYPE_CHECKING, Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from fab_sideboard_companion import services
from fab_sideboard_companion.api.errors import (
    ErrorOut,
    FormatNeededOut,
    NotReadyError,
    PdfNotReadyError,
)
from fab_sideboard_companion.api.schemas import (
    BoxOut,
    CardCoreIn,
    CardRolesIn,
    CheckIn,
    CombinedTagEditIn,
    CombinedTagIn,
    DeckOut,
    DeckSummaryOut,
    EditIn,
    EditOut,
    IconsOut,
    ImportedOut,
    ImportIn,
    ItemIn,
    LeaveEmptyIn,
    MoveIn,
    NameIn,
    RankIn,
    RowIn,
    SavedOut,
    SplitModeIn,
    StatusOut,
    TagsOut,
    TurnOrderIn,
    box_out,
    edit_out,
    entry_payload,
    tags_out,
)
from fab_sideboard_companion.domain import icons
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.services.drafts import DraftNotFoundError, DraftStore

if TYPE_CHECKING:
    from collections.abc import Callable

MAX_ID = 2**63 - 1
"""The largest id SQLite stores; a larger one overflows it."""


def drafts(request: Request) -> DraftStore:
    """Return the app's drafts store (a dependency of the routes that keep drafts)."""
    return request.app.state.drafts


def require_ready() -> None:
    """Refuse a call while a startup problem keeps the decks from being used.

    Raises:
        NotReadyError: the problem (``services.startup_problem``).

    """
    problem = services.startup_problem()
    if problem is not None:
        raise NotReadyError(problem)


status_router = APIRouter(prefix="/api")
decks_router = APIRouter(
    prefix="/api",
    dependencies=[Depends(require_ready)],
    responses={
        code: {"model": ErrorOut, "description": description}
        for code, description in (
            (404, "Not found"),
            (422, "Invalid request"),
            (500, "Internal error"),
            (503, "The decks can't be used yet"),
        )
    },
)


@status_router.get("/status", operation_id="status", response_model=StatusOut)
def status() -> StatusOut:
    """Return the database, the card data and any startup problem (always 200)."""
    return StatusOut.model_validate(services.app_status())


@decks_router.get("/decks", operation_id="decks", response_model=list[DeckSummaryOut])
def decks() -> list[DeckSummaryOut]:
    """Return the saved decks, most recently modified first."""
    return [DeckSummaryOut.model_validate(deck) for deck in services.list_decks()]


@decks_router.get("/decks/{deck_id}", operation_id="deck", response_model=DeckOut)
def deck(deck_id: Annotated[int, Path(ge=1, le=MAX_ID)]) -> DeckOut:
    """Return one deck's page; a deck that can't be read has its ``problem``."""
    return DeckOut.model_validate(services.deck_view(deck_id))


@status_router.get("/icons", operation_id="icons", response_model=IconsOut)
def icon_art() -> IconsOut:
    """Return the icon art, which needs no database (always 200)."""
    return IconsOut(
        view_box=icons.VIEW_BOX,
        paths=icons.ICONS,
        fallback=icons.UNKNOWN,
        credit=icons.CREDIT,
    )


@decks_router.post("/imports/check", operation_id="check_import", response_model=BoxOut)
def check_import(body: CheckIn) -> BoxOut:
    """Return what the drop box holds after these entries, and what it refused."""
    return box_out(services.box_state(entry_payload(body.entries)))


@decks_router.post(
    "/imports",
    operation_id="import_deck",
    response_model=ImportedOut,
    responses={409: {"model": FormatNeededOut, "description": "Format needed"}},
)
def import_deck(body: ImportIn) -> ImportedOut:
    """Import the entries as a new deck; the format is asked only when open."""
    done = services.import_new_deck(entry_payload(body.entries), body.format)
    return ImportedOut.model_validate(done)


@decks_router.delete("/decks/{deck_id}", operation_id="delete_deck", status_code=204)
def delete_deck(deck_id: Annotated[int, Path(ge=1, le=MAX_ID)]) -> Response:
    """Delete the deck and everything stored for it."""
    services.delete_deck(deck_id)
    return Response(status_code=204)


@decks_router.get(
    "/decks/{deck_id}/pdf",
    operation_id="deck_pdf",
    response_class=Response,
    responses={
        200: {
            "content": {
                "application/pdf": {"schema": {"type": "string", "format": "binary"}}
            }
        }
    },
)
def deck_pdf(deck_id: Annotated[int, Path(ge=1, le=MAX_ID)]) -> Response:
    """Return the deck's matchups as a PDF with the saved settings."""
    try:
        made = services.export_pdf(deck_id, services.pdf_settings())
    except ValueError as error:
        raise PdfNotReadyError(str(error)) from error
    ascii_name = made.file_name.encode("ascii", "replace").decode().replace("?", "_")
    disposition = (
        f'attachment; filename="{ascii_name}"; '
        f"filename*=UTF-8''{quote(made.file_name)}"
    )
    return Response(
        made.pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": disposition},
    )


# --- The Deck screen: the card split and equipment edit ---------------------------

DeckId = Annotated[int, Path(ge=1, le=MAX_ID)]
Drafts = Annotated[DraftStore, Depends(drafts)]


def _of_deck(deck_id: int, draft: services.EditDraft) -> services.EditDraft:
    """Return ``draft`` if it is an edit of this deck."""
    before = draft.staged.before
    if before is None or before.deck_id != deck_id:
        msg = "That edit belongs to another deck."
        raise DraftNotFoundError(msg)
    return draft


def _shown(
    deck_id: int, draft_id: str | None, draft: services.EditDraft | None
) -> EditOut:
    return edit_out(services.edit_view(deck_id, draft), draft_id)


def _act(
    store: DraftStore,
    deck_id: int,
    draft_id: str | None,
    change: Callable[[services.EditDraft | None], services.EditDraft],
) -> EditOut:
    """Apply ``change`` to the open edit (the saved deck without a draft).

    The first change makes the draft; one that leaves the deck as saved drops it.
    An unknown or expired draft is a 404, and so is one of another deck.
    """

    def update(draft: services.EditDraft) -> services.EditDraft:
        return change(_of_deck(deck_id, draft))

    if draft_id is None:
        made = change(None)
        if services.edit_is_clean(made):
            return _shown(deck_id, None, None)
        return _shown(deck_id, store.add(made), made)
    made = store.update(
        draft_id, services.EditDraft, update, drop_if=services.edit_is_clean
    )
    if services.edit_is_clean(made):
        return _shown(deck_id, None, None)
    return _shown(deck_id, draft_id, made)


@decks_router.get(
    "/decks/{deck_id}/edit", operation_id="deck_edit", response_model=EditOut
)
def deck_edit(
    deck_id: DeckId, store: Drafts, draft: Annotated[str | None, Query()] = None
) -> EditOut:
    """Return the edit: the saved deck, or the open draft (404 when it expired)."""
    if draft is None:
        return _shown(deck_id, None, None)
    found = _of_deck(deck_id, store.get(draft, services.EditDraft))
    return _shown(deck_id, draft, found)


@decks_router.post(
    "/decks/{deck_id}/edit/moves", operation_id="move_copy", response_model=EditOut
)
def move_copy(deck_id: DeckId, body: MoveIn, store: Drafts) -> EditOut:
    """Move one copy of a deck card between main and sideboard."""
    key = CardKey(body.name, body.pitch)
    return _act(
        store,
        deck_id,
        body.draft,
        lambda d: services.edit_move(deck_id, d, key, to_sideboard=body.to_sideboard),
    )


@decks_router.post(
    "/decks/{deck_id}/edit/reset", operation_id="reset_row", response_model=EditOut
)
def reset_row(deck_id: DeckId, body: RowIn, store: Drafts) -> EditOut:
    """Put one deck card's row back at the saved split."""
    key = CardKey(body.name, body.pitch)
    return _act(
        store, deck_id, body.draft, lambda d: services.edit_reset_row(deck_id, d, key)
    )


@decks_router.post(
    "/decks/{deck_id}/edit/items", operation_id="toggle_item", response_model=EditOut
)
def toggle_item(deck_id: DeckId, body: ItemIn, store: Drafts) -> EditOut:
    """Click an item of a slot row: wear it, or take it off."""
    key = CardKey(body.name, body.pitch)
    return _act(
        store,
        deck_id,
        body.draft,
        lambda d: services.edit_toggle(deck_id, d, body.row, key, body.number),
    )


@decks_router.post(
    "/decks/{deck_id}/edit/leave-empty",
    operation_id="leave_empty",
    response_model=EditOut,
)
def leave_empty(deck_id: DeckId, body: LeaveEmptyIn, store: Drafts) -> EditOut:
    """Answer a pending equipment group with nothing equipped."""
    return _act(
        store,
        deck_id,
        body.draft,
        lambda d: services.edit_leave_empty(deck_id, d, body.subject),
    )


@decks_router.post(
    "/decks/{deck_id}/edit/save", operation_id="save_edit", response_model=SavedOut
)
def save_edit(deck_id: DeckId, body: EditIn, store: Drafts) -> SavedOut:
    """Save the draft like a sync; a refusal keeps the draft."""
    # No draft: the saved deck itself, which saves when it drops unreadable cards.
    draft = (
        services.edit_open(deck_id)
        if body.draft is None
        else _of_deck(deck_id, store.get(body.draft, services.EditDraft))
    )
    done, message = services.edit_save(draft)
    if body.draft is not None:
        store.remove(body.draft)
    return SavedOut(
        message=message, pending=done.pending, version_added=done.version_added
    )


@decks_router.delete("/edits", operation_id="cancel_edit", status_code=204)
def cancel_edit(store: Drafts, draft: Annotated[str, Query()]) -> Response:
    """Drop the draft; an unknown one is no error."""
    store.remove(draft)
    return Response(status_code=204)


# --- The Deck screen: tags and settings (saved at once) ---------------------------


@decks_router.get(
    "/decks/{deck_id}/tags", operation_id="deck_tags", response_model=TagsOut
)
def deck_tags(deck_id: DeckId) -> TagsOut:
    """Return the deck's tags per card and the order of each tag's cards."""
    found = services.tags_view(deck_id)
    if found is None:
        msg = "The deck's last version can't be read."
        raise ValueError(msg)
    return tags_out(found)


@decks_router.put(
    "/decks/{deck_id}/tags/roles", operation_id="set_card_tags", status_code=204
)
def set_card_tags(deck_id: DeckId, body: CardRolesIn) -> Response:
    """Give a card exactly these role tags."""
    services.set_role_tags(deck_id, CardKey(body.name, body.pitch), body.tags)
    return Response(status_code=204)


# A name goes in the body or the query, never in the path: it may hold a "/".
@decks_router.post(
    "/decks/{deck_id}/tags/combined", operation_id="add_combined_tag", status_code=204
)
def add_combined_tag(deck_id: DeckId, body: CombinedTagIn) -> Response:
    """Create a combined tag."""
    services.add_combined_tag(deck_id, body.name, body.formula)
    return Response(status_code=204)


@decks_router.put(
    "/decks/{deck_id}/tags/combined", operation_id="edit_combined_tag", status_code=204
)
def edit_combined_tag(deck_id: DeckId, body: CombinedTagEditIn) -> Response:
    """Rename a combined tag, everywhere it is used, and set its formula."""
    services.edit_combined_tag(deck_id, body.name, body.new_name, body.formula)
    return Response(status_code=204)


@decks_router.delete(
    "/decks/{deck_id}/tags/combined",
    operation_id="delete_combined_tag",
    status_code=204,
)
def delete_combined_tag(deck_id: DeckId, name: str) -> Response:
    """Delete a combined tag no formula and no rule uses."""
    services.delete_combined_tag(deck_id, name)
    return Response(status_code=204)


@decks_router.put(
    "/decks/{deck_id}/tags/core", operation_id="set_card_core", status_code=204
)
def set_card_core(deck_id: DeckId, body: CardCoreIn) -> Response:
    """Lock or unlock a card."""
    services.set_core(deck_id, CardKey(body.name, body.pitch), locked=body.locked)
    return Response(status_code=204)


@decks_router.put(
    "/decks/{deck_id}/tags/order", operation_id="move_ranked_card", status_code=204
)
def move_ranked_card(deck_id: DeckId, body: RankIn) -> Response:
    """Move a card to a place in a tag's order."""
    services.move_ranked(deck_id, body.tag, CardKey(body.name, body.pitch), body.index)
    return Response(status_code=204)


@decks_router.put("/decks/{deck_id}/name", operation_id="rename_deck", status_code=204)
def rename_deck(deck_id: DeckId, body: NameIn) -> Response:
    """Give the deck its own name."""
    services.rename_deck(deck_id, body.name)
    return Response(status_code=204)


@decks_router.put(
    "/decks/{deck_id}/turn-order", operation_id="set_turn_order", status_code=204
)
def set_turn_order(deck_id: DeckId, body: TurnOrderIn) -> Response:
    """Save the deck's default turn order."""
    services.set_turn_order_default(deck_id, body.turn_order)
    return Response(status_code=204)


@decks_router.put(
    "/decks/{deck_id}/split-mode", operation_id="set_split_mode", status_code=204
)
def set_split_mode(deck_id: DeckId, body: SplitModeIn) -> Response:
    """Save the deck's PDF split mode."""
    services.set_pdf_split_mode(deck_id, body.split_mode)
    return Response(status_code=204)
