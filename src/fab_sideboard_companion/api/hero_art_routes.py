"""The heroes' art routes: which heroes have art, and the art itself.

Plain ``def`` routes; each ``operation_id`` is its function's name. A hero
without art is not an error for the web app: it draws the hero's initials.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict

from fab_sideboard_companion import services
from fab_sideboard_companion.api.routes import decks_router, require_ready

__all__ = ["hero_art_router"]

hero_art_router = APIRouter(
    prefix="/api",
    dependencies=[Depends(require_ready)],
    responses=decks_router.responses,
)

CACHE = "private, max-age=86400"
"""The art changes only with a card data update (and a deleted file)."""


class HeroArtOut(BaseModel):
    """A hero that has art and where its face is: fractions of the art, from the top left."""

    model_config = ConfigDict(from_attributes=True)

    hero: str
    x: float
    y: float


@hero_art_router.get(
    "/heroes/art", operation_id="hero_art", response_model=list[HeroArtOut]
)
def hero_art() -> list[HeroArtOut]:
    """Return the heroes that have art, with the point of their face."""
    return [HeroArtOut.model_validate(view) for view in services.hero_art_view()]


@hero_art_router.get(
    "/heroes/art/{hero:path}",
    operation_id="hero_art_image",
    response_class=FileResponse,
    responses={200: {"content": {"image/webp": {}}}},
)
def hero_art_image(
    hero: Annotated[str, Path(min_length=1, max_length=200)],
) -> FileResponse:
    """Return a hero's art (webp); 404 for a hero without art or an unknown name."""
    found = services.hero_art_file(hero)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no art for {hero!r}")
    return FileResponse(
        found, media_type="image/webp", headers={"Cache-Control": CACHE}
    )
