"""The API's routes: the app's status, its icons, the decks, imports and a deck's pdf.

Plain ``def`` routes: FastAPI runs them in its thread pool. Each route's
``operation_id`` is its function's name (the generated client's method name).
"""

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Path, Response

from fab_sideboard_companion import services
from fab_sideboard_companion.api.errors import (
    ErrorOut,
    FormatNeededOut,
    NotReadyError,
    PdfNotReadyError,
)
from fab_sideboard_companion.api.schemas import (
    BoxOut,
    CheckIn,
    DeckOut,
    DeckSummaryOut,
    IconsOut,
    ImportedOut,
    ImportIn,
    StatusOut,
    box_out,
    entry_payload,
)
from fab_sideboard_companion.domain import icons

MAX_ID = 2**63 - 1
"""The largest id SQLite stores; a larger one overflows it."""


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
