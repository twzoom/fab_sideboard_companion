"""The API's routes: the app's status, its icons, the deck list and one deck.

Plain ``def`` routes: FastAPI runs them in its thread pool. Each route's
``operation_id`` is its function's name (the generated client's method name).
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Path

from fab_sideboard_companion import services
from fab_sideboard_companion.api.errors import ErrorOut, NotReadyError
from fab_sideboard_companion.api.schemas import (
    DeckOut,
    DeckSummaryOut,
    IconsOut,
    StatusOut,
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
