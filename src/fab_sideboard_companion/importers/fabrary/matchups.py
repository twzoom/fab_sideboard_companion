"""Fabrary matchups to heroes: which matchup names name one hero (``docs/fabrary.md``).

Fabrary's matchup names are free text ("Betsy", "Aggro", "Cindra First").
A name maps to a hero when it is the hero's full name, else the moniker of
exactly one of the given heroes (the format's legal heroes); every other
name is asked (owner decision). Names are compared with
``cards.names.loose_name``. Questions and answers are keyed by the
matchup's index in the PDF; names are only labels.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.names import loose_name

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fab_sideboard_companion.domain.cards import Card, CardKey


@dataclass(frozen=True, slots=True)
class HeroMapping:
    """Matchup names split into mapped and asked ones, by input index.

    ``mapped`` holds ``(index, hero key)`` pairs, ``unmapped`` the indexes of
    the names the user has to pick heroes for (or skip); both in input order.
    """

    mapped: tuple[tuple[int, CardKey], ...] = ()
    unmapped: tuple[int, ...] = ()


def moniker(hero_name: str) -> str:
    """Return a hero's moniker: the name before the first comma, else the whole name.

    The first source of ``cards.mapping.hero_monikers`` ("Scurv, Stowaway" has
    "Scurv"; "Dorinthea Ironsong" is used whole).
    """
    return hero_name.split(",", 1)[0]


def map_matchup_names(names: Sequence[str], heroes: Sequence[Card]) -> HeroMapping:
    """Map matchup names to heroes: full name first, else a unique moniker.

    A moniker that two of ``heroes`` share maps nothing. Names that reach the
    same hero (two matchups on one hero, or the same name twice) are all
    unmapped, so the user decides between them.
    """
    by_name = {loose_name(hero.key.name): hero.key for hero in heroes}
    by_moniker: defaultdict[str, set[CardKey]] = defaultdict(set)
    for hero in heroes:
        by_moniker[loose_name(moniker(hero.key.name))].add(hero.key)
    found: list[CardKey | None] = []
    for name in names:
        loose = loose_name(name)
        key = by_name.get(loose)
        if key is None and len(by_moniker.get(loose, ())) == 1:
            (key,) = by_moniker[loose]
        found.append(key)
    reached = Counter(key for key in found if key is not None)
    mapped = tuple(
        (index, key)
        for index, key in enumerate(found)
        if key is not None and reached[key] == 1
    )
    taken = {index for index, _ in mapped}
    unmapped = tuple(index for index in range(len(names)) if index not in taken)
    return HeroMapping(mapped=mapped, unmapped=unmapped)
