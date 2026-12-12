"""The print routes: the saved print settings, the preview and the statistics list.

The preview renders the real PDF from the settings in the request (never saved);
the download (``deck_pdf`` in ``routes.py``) uses the saved ones. The statistics
list is the deck's and saves at once, like the other Deck screen settings.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response

from fab_sideboard_companion import services
from fab_sideboard_companion.api.errors import PdfNotReadyError
from fab_sideboard_companion.api.print_schemas import (
    PdfSettingsModel,
    PrintViewOut,
    StatMoveIn,
    StatsOut,
    StatTagIn,
    print_view_out,
    stats_out,
)
from fab_sideboard_companion.api.routes import MAX_ID, decks_router, require_ready
from fab_sideboard_companion.services.views.export_views import UNREADABLE_MESSAGE

print_router = APIRouter(
    prefix="/api",
    dependencies=[Depends(require_ready)],
    responses=decks_router.responses,
)

type DeckId = Annotated[int, Path(ge=1, le=MAX_ID)]


@print_router.get(
    "/pdf-settings", operation_id="pdf_settings", response_model=PdfSettingsModel
)
def pdf_settings() -> PdfSettingsModel:
    """Return the saved print settings (the defaults until some are saved)."""
    return PdfSettingsModel.of(services.pdf_settings())


@print_router.put(
    "/pdf-settings", operation_id="save_pdf_settings", response_model=PdfSettingsModel
)
def save_pdf_settings(body: PdfSettingsModel) -> PdfSettingsModel:
    """Save the print settings; the answer is what was saved."""
    services.save_pdf_settings(body.settings())
    return PdfSettingsModel.of(services.pdf_settings())


@print_router.delete(
    "/pdf-settings", operation_id="reset_pdf_settings", response_model=PdfSettingsModel
)
def reset_pdf_settings() -> PdfSettingsModel:
    """Forget the saved print settings; return the defaults."""
    return PdfSettingsModel.of(services.reset_pdf_settings())


@print_router.get(
    "/decks/{deck_id}/print", operation_id="print_view", response_model=PrintViewOut
)
def print_view(deck_id: DeckId) -> PrintViewOut:
    """Return what prints (counts and any reason it can't) and whether PDFs can be made."""
    view = services.export_view(deck_id)
    if view is None:
        msg = UNREADABLE_MESSAGE
        raise PdfNotReadyError(msg)
    unavailable = None
    try:
        services.check_pdf_libraries()
    except services.PdfUnavailableError as error:
        unavailable = str(error)
    return print_view_out(
        view, unavailable, can_install=services.can_install_pdf_support()
    )


@print_router.post(
    "/decks/{deck_id}/pdf-preview",
    operation_id="pdf_preview",
    response_class=Response,
    responses={
        200: {
            "content": {
                "application/pdf": {"schema": {"type": "string", "format": "binary"}}
            }
        }
    },
)
def pdf_preview(deck_id: DeckId, body: PdfSettingsModel) -> Response:
    """Return the PDF made with the settings in the body; nothing is saved."""
    try:
        made = services.export_pdf(deck_id, body.settings())
    except ValueError as error:
        raise PdfNotReadyError(str(error)) from error
    return Response(
        made.pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": "inline"},
    )


@print_router.get(
    "/decks/{deck_id}/pdf-stats", operation_id="pdf_stats", response_model=StatsOut
)
def pdf_stats(deck_id: DeckId) -> StatsOut:
    """Return the deck's statistic tags, in print order, and those that can be added."""
    found = services.stats_view(deck_id)
    if found is None:
        raise PdfNotReadyError(UNREADABLE_MESSAGE)
    return stats_out(found)


@print_router.post(
    "/decks/{deck_id}/pdf-stats", operation_id="add_pdf_stat", response_model=StatsOut
)
def add_pdf_stat(deck_id: DeckId, body: StatTagIn) -> StatsOut:
    """Add a tag at the bottom of the statistic list."""
    services.add_stat_tag(deck_id, body.tag)
    return pdf_stats(deck_id)


@print_router.delete(
    "/decks/{deck_id}/pdf-stats",
    operation_id="remove_pdf_stat",
    response_model=StatsOut,
)
def remove_pdf_stat(deck_id: DeckId, tag: Annotated[str, Query()]) -> StatsOut:
    """Take a tag off the statistic list."""
    services.remove_stat_tag(deck_id, tag)
    return pdf_stats(deck_id)


@print_router.put(
    "/decks/{deck_id}/pdf-stats/order",
    operation_id="move_pdf_stat",
    response_model=StatsOut,
)
def move_pdf_stat(deck_id: DeckId, body: StatMoveIn) -> StatsOut:
    """Move a tag to a place in the statistic list."""
    services.move_stat_tag(deck_id, body.tag, body.index)
    return pdf_stats(deck_id)
