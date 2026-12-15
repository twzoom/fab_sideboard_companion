"""The settings routes: app-wide settings, hero aliases, card data and About.

The card data and About routes need no ready library (the update is what fixes
missing card data); the settings and alias routes do. Plain ``def`` routes;
each ``operation_id`` is its function's name.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from fab_sideboard_companion import services
from fab_sideboard_companion.api.routes import decks_router, require_ready
from fab_sideboard_companion.api.settings_schemas import (
    AboutOut,
    AliasesOut,
    AliasIn,
    AliasSelectionIn,
    CappedListOut,
    CardDataOut,
    CardUpdateOut,
    FetchOutcomeOut,
    FlaggedDeckOut,
    PdfSupportOut,
    ProgressOut,
    QuietOut,
    SettingsModel,
)

__all__ = ["card_data_router", "settings_router"]

settings_router = APIRouter(
    prefix="/api",
    dependencies=[Depends(require_ready)],
    responses=decks_router.responses,
)
card_data_router = APIRouter(prefix="/api")


def _settings() -> SettingsModel:
    return SettingsModel.of(
        show_unreleased=services.show_unreleased(),
        auto_archive=services.auto_archive(),
        warning=services.pitch_warning(),
    )


@settings_router.get("/settings", operation_id="settings", response_model=SettingsModel)
def settings() -> SettingsModel:
    """Return the app-wide settings."""
    return _settings()


@settings_router.put(
    "/settings", operation_id="save_settings", response_model=SettingsModel
)
def save_settings(body: SettingsModel) -> SettingsModel:
    """Save the app-wide settings; the answer is what was saved."""
    services.set_show_unreleased(on=body.show_unreleased)
    services.set_auto_archive(on=body.auto_archive)
    services.set_pitch_warning(body.warning())
    return _settings()


@settings_router.get("/aliases", operation_id="aliases", response_model=AliasesOut)
def aliases() -> AliasesOut:
    """Return the heroes with aliases and the heroes that can get one."""
    return AliasesOut.model_validate(services.aliases_view())


@settings_router.post("/aliases", operation_id="add_alias", response_model=AliasesOut)
def add_alias(body: AliasIn) -> AliasesOut:
    """Add an alias to a hero (one it has is kept); a refused one is a 422."""
    services.add_hero_alias(body.hero, body.alias)
    return aliases()


@settings_router.delete(
    "/aliases", operation_id="remove_alias", response_model=AliasesOut
)
def remove_alias(
    hero: Annotated[str, Query(min_length=1)],
    alias: Annotated[str, Query(min_length=1)],
) -> AliasesOut:
    """Remove a hero's alias (names are in the query: they have commas)."""
    services.remove_hero_alias(hero, alias)
    return aliases()


@settings_router.put(
    "/aliases/selected", operation_id="select_alias", response_model=AliasesOut
)
def select_alias(body: AliasSelectionIn) -> AliasesOut:
    """Select a hero's alias as its display name, ``null`` unselects it (422 if unknown)."""
    services.select_hero_alias(body.hero, body.alias)
    return aliases()


def _summary() -> CardUpdateOut | None:
    view = services.pending_card_update()
    if view is None:
        return None
    return CardUpdateOut(
        heading=view.heading,
        caption=view.caption,
        new_heroes=CappedListOut.of(view.new_heroes),
        changes=CappedListOut.of(view.changes),
        lifecycle=CappedListOut.of(view.lifecycle),
        flagged=[
            FlaggedDeckOut(
                deck_id=deck.deck_id,
                name=deck.name,
                lines=CappedListOut.of(deck.lines),
            )
            for deck in view.flagged
        ],
        unflagged=view.unflagged,
        notes=list(view.notes),
    )


@card_data_router.get(
    "/card-data", operation_id="card_data", response_model=CardDataOut
)
def card_data() -> CardDataOut:
    """Return the card data version and the update summary not yet dismissed."""
    status = services.app_status()
    if status.problem is not None:
        return CardDataOut(version=status.card_data, summary=None)
    return CardDataOut(version=status.card_data, summary=_summary())


@card_data_router.post(
    "/card-data/update",
    operation_id="update_card_data",
    response_model=FetchOutcomeOut,
    responses={409: {"description": "An update is already running"}},
)
def update_card_data() -> FetchOutcomeOut:
    """Fetch the newest card data and apply it to every deck (takes minutes)."""
    return FetchOutcomeOut.of(services.update_card_data())


@card_data_router.get(
    "/card-data/progress",
    operation_id="card_data_progress",
    response_model=ProgressOut,
)
def card_data_progress() -> ProgressOut:
    """Return what the running download (card data or PDF support) reports."""
    return ProgressOut.of(services.card_data_progress())


@card_data_router.post(
    "/pdf-support/install",
    operation_id="install_pdf_support",
    response_model=PdfSupportOut,
    responses={409: {"description": "A download is already running"}},
)
def install_pdf_support() -> PdfSupportOut:
    """Download the PDF libraries (Windows; takes minutes) and say whether they load."""
    return PdfSupportOut.of(services.install_pdf_support())


@card_data_router.post(
    "/card-data/dismiss",
    operation_id="dismiss_card_update",
    status_code=204,
    dependencies=[Depends(require_ready)],
)
def dismiss_card_update() -> Response:
    """Forget the pending update summary."""
    services.dismiss_card_update()
    return Response(status_code=204)


@card_data_router.post(
    "/card-data/quiet",
    operation_id="take_quiet_update",
    response_model=QuietOut,
    dependencies=[Depends(require_ready)],
)
def take_quiet_update() -> QuietOut:
    """Remove a summary that flagged nothing and return its fading message."""
    lines = services.take_quiet_card_update()
    return QuietOut(lines=None if lines is None else list(lines))


@card_data_router.get("/about", operation_id="about", response_model=AboutOut)
def about() -> AboutOut:
    """Return the LSS notice and the icon credit (always 200)."""
    return AboutOut.model_validate(services.about_view())
