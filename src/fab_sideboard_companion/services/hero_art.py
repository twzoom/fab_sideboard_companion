"""Services: the heroes' art that the card data update saved.

The art is optional decoration: a hero without a file is simply not listed, and
the web app draws its initials. A hero is looked up by its exact card name in
the loaded card data, never joined to a path.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import DEFAULT_DATA_DIR, UnknownCardError
from fab_sideboard_companion.domain.hero_focus import focus_of
from fab_sideboard_companion.fetch.hero_art import ART_DIR, art_file_name
from fab_sideboard_companion.services.core import _cards

if TYPE_CHECKING:
    from pathlib import Path


@dataclass(frozen=True, slots=True)
class HeroArtView:
    """A hero that has art, and where its face is (fractions of the art)."""

    hero: str
    x: float
    y: float


def _folder() -> Path:
    return DEFAULT_DATA_DIR / ART_DIR


def hero_art_view() -> list[HeroArtView]:
    """Return the heroes of the card data that have art, by name."""
    folder = _folder()
    names = {
        card.key.name
        for card in _cards()
        if (card.is_hero or card.is_demi_hero) and not card.is_back_face
    }
    return [
        HeroArtView(name, *focus_of(name))
        for name in sorted(names)
        if (folder / art_file_name(name)).is_file()
    ]


def hero_art_file(hero: str) -> Path | None:
    """Return the art file of ``hero`` (an exact card name), or ``None``."""
    try:
        cards = _cards().by_name(hero)
    except UnknownCardError:
        return None
    if not any(
        card.key.name == hero  # exact: by_name also matches loosely
        and (card.is_hero or card.is_demi_hero)
        and not card.is_back_face
        for card in cards
    ):
        return None
    path = _folder() / art_file_name(hero)
    return path if path.is_file() else None
