"""The "Hero nicknames" page's data (#96). Pure: no Streamlit."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.hero_names import canonical_hero

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fab_sideboard_companion.domain.hero_names import HeroNicknames


@dataclass(frozen=True)
class NicknameRow:
    """One nickname; ``in_card_data`` is false for a hero gone from the card data."""

    hero: str
    nickname: str
    in_card_data: bool


@dataclass(frozen=True)
class NicknamesView:
    """The stored nicknames and the heroes that can still get one."""

    rows: tuple[NicknameRow, ...]
    options: tuple[str, ...]


def nicknames_view(nicknames: HeroNicknames, heroes: Iterable[str]) -> NicknamesView:
    """Build the page's view.

    Args:
        nicknames: the stored nicknames.
        heroes: the full names of every hero of the card data, in any spelling.

    Returns:
        The rows sorted by full name, and as options the card data's heroes
        without a nickname, by canonical name and sorted.

    """
    known = {canonical_hero(name) for name in heroes}
    rows = tuple(
        NicknameRow(hero, nickname, hero in known)
        for hero, nickname in sorted(nicknames.by_hero.items())
    )
    return NicknamesView(rows, tuple(sorted(known - nicknames.by_hero.keys())))
