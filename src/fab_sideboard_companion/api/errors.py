"""One error shape for every failure: ``{"error": {"code": ..., "message": ...}}``.

Later routes add their errors to ``add_error_handlers``. Trap: Starlette
re-raises after the ``Exception`` handler has answered, so tests of it need
``TestClient(app, raise_server_exceptions=False)``.
"""

import logging
from typing import TYPE_CHECKING

from fastapi import status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError
from starlette.exceptions import HTTPException

from fab_sideboard_companion.cards.database import UnknownCardError
from fab_sideboard_companion.changes.matchup_lifecycle import NotSuggestedError
from fab_sideboard_companion.changes.review import (
    NoPendingReviewError,
    PendingUnreadableError,
    ReviewPendingError,
)
from fab_sideboard_companion.changes.review_apply import ReviewIncompleteError
from fab_sideboard_companion.changes.suggestion_apply import StaleSuggestionError
from fab_sideboard_companion.changes.sync_stage import (
    FormatNeededError,
    StaleSyncError,
    SyncError,
)
from fab_sideboard_companion.domain.enums import Format
from fab_sideboard_companion.engine.deck_resolution import LoadoutChoiceNeededError
from fab_sideboard_companion.importers import ImportFailedError
from fab_sideboard_companion.services import CardUpdateRunningError, PdfUnavailableError
from fab_sideboard_companion.services.drafts import DraftNotFoundError
from fab_sideboard_companion.store.plans import MatchupNotFoundError, RuleNotFoundError
from fab_sideboard_companion.store.repo import DeckNotFoundError, NoDeckVersionError

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping

    from fastapi import FastAPI, Request

    from fab_sideboard_companion.services.startup import StartupProblem

UNREADABLE_MESSAGE = "This deck's list can't be read: see the Deck page."
INTERNAL_MESSAGE = "Something went wrong in the app. The details are in its log."
_LOGGER = logging.getLogger(__name__)


class ErrorBody(BaseModel):
    """What went wrong: a stable code and a message for people."""

    code: str
    message: str


class ErrorOut(BaseModel):
    """Every error answer of the API."""

    error: ErrorBody


class FormatNeededBody(ErrorBody):
    """The format is open: ``options`` are the formats to choose from."""

    options: list[Format]


class FormatNeededOut(BaseModel):
    """The answer that asks for the format of a new deck."""

    error: FormatNeededBody


class NotReadyError(Exception):
    """The decks can't be used: a startup problem (``services.startup_problem``)."""

    def __init__(self, problem: StartupProblem) -> None:
        """Keep the problem."""
        super().__init__(problem.title)
        self.problem = problem


class DeckUnreadableError(Exception):
    """The deck's list can't be read with the card data (its page says why)."""


class NoReviewError(Exception):
    """The deck has no pending review."""


class PdfNotReadyError(Exception):
    """Nothing prints, or the deck can't be printed now; the message says why."""


def error_response(
    status_code: int,
    code: str,
    message: str,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    """Return the answer of an error in the API's one shape."""
    body = ErrorOut(error=ErrorBody(code=code, message=message))
    return JSONResponse(body.model_dump(), status_code=status_code, headers=headers)


def _not_found(code: str) -> Callable[[Request, Exception], Awaitable[JSONResponse]]:
    async def handle(_request: Request, error: Exception) -> JSONResponse:
        return error_response(status.HTTP_404_NOT_FOUND, code, str(error))

    return handle


async def _not_ready(_request: Request, error: Exception) -> JSONResponse:
    problem = error.problem if isinstance(error, NotReadyError) else None
    code = "not_ready" if problem is None else problem.code.value
    return error_response(status.HTTP_503_SERVICE_UNAVAILABLE, code, str(error))


async def _format_needed(_request: Request, error: Exception) -> JSONResponse:
    options = error.options if isinstance(error, FormatNeededError) else ()
    body = FormatNeededOut(
        error=FormatNeededBody(
            code="format_needed", message=str(error), options=list(options)
        )
    )
    return JSONResponse(body.model_dump(mode="json"), status_code=409)


async def _import_failed(_request: Request, error: Exception) -> JSONResponse:
    """Say what to fix: the reason and the problems, never the export itself."""
    if isinstance(error, ImportFailedError) and error.problems:
        problems = [p for p in error.problems if p != error.reason]
        message = " ".join([error.reason, *problems])
    else:
        message = str(error)
    return error_response(
        status.HTTP_422_UNPROCESSABLE_CONTENT, "import_failed", message
    )


async def _review_pending(_request: Request, error: Exception) -> JSONResponse:
    return error_response(
        status.HTTP_422_UNPROCESSABLE_CONTENT, "review_pending", str(error)
    )


async def _deck_changed(_request: Request, error: Exception) -> JSONResponse:
    message = f"The deck changed since this edit began: reload it. {error}"
    return error_response(
        status.HTTP_422_UNPROCESSABLE_CONTENT, "deck_changed", message
    )


async def _refused(_request: Request, error: Exception) -> JSONResponse:
    """Answer a service that refused its input (a blank name, a missing card...).

    A pydantic error is a bug of ours (a schema that can't hold what a service
    returned), never the caller's input: it stays an internal error.
    """
    if isinstance(error, ValidationError):
        return await _internal(_request, error)
    _LOGGER.warning("A call was refused: %s", error)
    return error_response(status.HTTP_422_UNPROCESSABLE_CONTENT, "refused", str(error))


async def _conflict(_request: Request, error: Exception) -> JSONResponse:
    """Answer a call that no longer fits the stored data (a stale list or pick)."""
    codes: dict[type[Exception], str] = {
        NotSuggestedError: "not_suggested",
        LoadoutChoiceNeededError: "loadout_pick_needed",
        DeckUnreadableError: "deck_unreadable",
        ReviewIncompleteError: "review_incomplete",
        PendingUnreadableError: "review_unreadable",
        CardUpdateRunningError: "update_running",
    }
    code = codes.get(type(error), "conflict")
    message = str(error) or UNREADABLE_MESSAGE
    return error_response(status.HTTP_409_CONFLICT, code, message)


async def _unreadable(_request: Request, error: Exception) -> JSONResponse:
    """Answer a call that needs a card (or a list) the deck no longer has."""
    _LOGGER.warning("A deck can't be read: %s", error)
    message = f"{UNREADABLE_MESSAGE} ({error})"
    return error_response(status.HTTP_409_CONFLICT, "deck_unreadable", message)


async def _pdf_not_ready(_request: Request, error: Exception) -> JSONResponse:
    return error_response(
        status.HTTP_422_UNPROCESSABLE_CONTENT, "nothing_to_print", str(error)
    )


async def _pdf_unavailable(_request: Request, error: Exception) -> JSONResponse:
    return error_response(
        status.HTTP_503_SERVICE_UNAVAILABLE, "pdf_unavailable", str(error)
    )


async def _invalid(_request: Request, error: Exception) -> JSONResponse:
    """Say where and why, never the input itself (it may be a whole export)."""
    found = error.errors() if isinstance(error, RequestValidationError) else ()
    where = "; ".join(
        f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
        for item in found
    )
    return error_response(
        status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_request", where or str(error)
    )


async def _http(_request: Request, error: Exception) -> JSONResponse:
    """Keep the status and headers (a 405's ``Allow``); any ``detail`` is sent as text."""
    if not isinstance(error, HTTPException):
        return await _internal(_request, error)
    code = error.status_code
    return error_response(code, f"http_{code}", str(error.detail), error.headers)


async def _internal(_request: Request, error: Exception) -> JSONResponse:
    _LOGGER.error("Unhandled error in an API call", exc_info=error)
    return error_response(
        status.HTTP_500_INTERNAL_SERVER_ERROR, "internal_error", INTERNAL_MESSAGE
    )


def add_error_handlers(app: FastAPI) -> None:
    """Answer every error of ``app`` in the one shape."""
    app.add_exception_handler(DeckNotFoundError, _not_found("deck_not_found"))
    app.add_exception_handler(DraftNotFoundError, _not_found("draft_not_found"))
    app.add_exception_handler(NotReadyError, _not_ready)
    app.add_exception_handler(FormatNeededError, _format_needed)
    app.add_exception_handler(SyncError, _import_failed)
    app.add_exception_handler(ReviewPendingError, _review_pending)
    app.add_exception_handler(StaleSyncError, _deck_changed)
    app.add_exception_handler(ValueError, _refused)
    app.add_exception_handler(MatchupNotFoundError, _not_found("matchup_not_found"))
    app.add_exception_handler(RuleNotFoundError, _not_found("rule_not_found"))
    app.add_exception_handler(StaleSuggestionError, _conflict)
    app.add_exception_handler(NotSuggestedError, _conflict)
    app.add_exception_handler(LoadoutChoiceNeededError, _conflict)
    app.add_exception_handler(DeckUnreadableError, _conflict)
    app.add_exception_handler(UnknownCardError, _unreadable)
    app.add_exception_handler(NoDeckVersionError, _unreadable)
    app.add_exception_handler(ReviewIncompleteError, _conflict)
    app.add_exception_handler(PendingUnreadableError, _conflict)
    app.add_exception_handler(CardUpdateRunningError, _conflict)
    app.add_exception_handler(NoReviewError, _not_found("no_review"))
    app.add_exception_handler(NoPendingReviewError, _not_found("no_review"))
    app.add_exception_handler(IndexError, _refused)
    app.add_exception_handler(ImportFailedError, _import_failed)
    app.add_exception_handler(PdfNotReadyError, _pdf_not_ready)
    app.add_exception_handler(PdfUnavailableError, _pdf_unavailable)
    app.add_exception_handler(RequestValidationError, _invalid)
    app.add_exception_handler(HTTPException, _http)
    app.add_exception_handler(Exception, _internal)
