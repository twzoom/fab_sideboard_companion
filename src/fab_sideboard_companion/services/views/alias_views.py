"""The "Hero aliases" page's data. Pure."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.hero_names import canonical_hero

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fab_sideboard_companion.domain.hero_names import HeroAliases


@dataclass(frozen=True)
class AliasRow:
    """One hero's aliases; ``in_card_data`` is false for a hero gone from the data."""

    hero: str
    aliases: tuple[str, ...]
    selected: str | None
    in_card_data: bool


@dataclass(frozen=True)
class AliasesView:
    """The heroes with aliases and the heroes that can still get one."""

    rows: tuple[AliasRow, ...]
    options: tuple[str, ...]


def aliases_view(aliases: HeroAliases, heroes: Iterable[str]) -> AliasesView:
    """Build the page's view.

    Args:
        aliases: the stored aliases.
        heroes: the full names of every hero of the card data, in any spelling.

    Returns:
        The rows sorted by full name (each hero's aliases in the order they
        were added), and as options every hero of the card data, by canonical
        name and sorted (a hero can always get another alias).

    """
    known = {canonical_hero(name) for name in heroes}
    rows = tuple(
        AliasRow(hero, texts, aliases.selected.get(hero), hero in known)
        for hero, texts in sorted(aliases.by_hero.items())
    )
    return AliasesView(rows, tuple(sorted(known)))
