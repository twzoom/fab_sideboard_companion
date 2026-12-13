"""Which main-deck cards the matchups leave alone, which they board in.

Pure: both functions read resolved matchups (``deck_resolution.resolve_deck``)
and decide nothing. Archived matchups and matchups whose hero is gone from the
card data count for nothing. Counting rules hold because the start
configuration's match deck holds only deck cards (never the hero, tokens,
non-deck cards or the loadout), and card identity is name + pitch.

A card is *boarded* when a matchup holds more copies of it than the start
configuration. A ``core`` card is never cut, so there is no "cut" side.
"""

from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.targets import parse_target

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.engine.deck_resolution import MatchupResult


def _counted(
    results: Iterable[MatchupResult], cards: CardDatabase
) -> list[MatchupResult]:
    return [
        r
        for r in results
        if not r.matchup.archived
        and (parse_target(r.matchup.hero.name) is not None or r.matchup.hero in cards)
    ]


def touched(
    results: Iterable[MatchupResult], cards: CardDatabase
) -> frozenset[CardKey]:
    """Return the main-deck cards some counted matchup boards in or out."""
    found: set[CardKey] = set()
    for result in _counted(results, cards):
        start = result.start.match_deck
        match = result.resolved.config.match_deck
        found |= {
            key for key in start.keys() | match.keys() if start[key] != match[key]
        }
    return frozenset(found)


def untouched(
    results: Iterable[MatchupResult], cards: CardDatabase
) -> frozenset[CardKey]:
    """Return the main-deck cards no counted matchup changes; empty without matchups."""
    counted = _counted(results, cards)
    if not counted:
        return frozenset()
    start = counted[0].start.match_deck
    return frozenset(start) - touched(counted, cards)


def boarded(
    results: Iterable[MatchupResult], cards: CardDatabase
) -> frozenset[CardKey]:
    """Return the cards some counted matchup holds more copies of than the start."""
    found: set[CardKey] = set()
    for result in _counted(results, cards):
        start = result.start.match_deck
        match = result.resolved.config.match_deck
        found |= {key for key, count in match.items() if count > start[key]}
    return frozenset(found)
