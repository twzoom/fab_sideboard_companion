"""The core lock a sync's review suggests (spec "Change handling").

``suggest`` compares the old and the new state of a deck and returns, per
card, the lock the review offers: lock a card that became untouched (or is new
in the main deck), unlock a ``core`` card a matchup now boards in. Nothing is
written; ``review_apply`` writes the user's answers.

The new state is what Apply writes: the staged deck with its fixes, plus the
frozen hero rules and switched-off rules of every Ignore (``final_state``), so a
card an Ignore keeps cut is never offered as ``core``. Resolution uses the tags
as stored, the lock included (a ``core`` card is never cut).
"""

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import TYPE_CHECKING

from fab_sideboard_companion.engine.core_candidates import boarded, untouched
from fab_sideboard_companion.engine.deck_resolution import resolve_deck

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Iterable

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.changes.preserve import PreserveResult
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.matchup import Matchup
    from fab_sideboard_companion.engine.deck_resolution import (
        DeckInputs,
        MatchupResult,
    )


class CoreWhy(StrEnum):
    """Why a lock is suggested."""

    NEW = "new"
    """A card new in the main deck that no matchup touches."""
    UNTOUCHED = "untouched"
    """A card no matchup boards in or out any more."""
    BOARDED = "boarded"
    """A ``core`` card a matchup now boards in."""


@dataclass(frozen=True, slots=True)
class CoreSuggestion:
    """The lock suggested for ``key``: ``core`` is the state it starts in."""

    key: CardKey
    core: bool
    why: CoreWhy
    heroes: tuple[CardKey, ...] = ()
    """The opponents that board the card in (``BOARDED`` only)."""


def final_state(new: DeckInputs, preserved: Iterable[PreserveResult]) -> DeckInputs:
    """Return ``new`` as Apply leaves it: the Ignore rules added and switched off.

    A frozen rule is on in its own matchup only, like ``plans.add_hero_rule``.
    """
    results = list(preserved)
    have = {rule.id for rule in new.rules}
    added = [
        (result.plan.hero, rule)
        for result in results
        for rule in result.rules
        if rule.id not in have
    ]
    own = {rule.id: result.plan for result in results for rule in result.rules}
    off = {result.plan: result.disabled for result in results}

    def state(matchup: Matchup) -> Matchup:
        disabled = set(matchup.disabled_rule_ids) | off.get(matchup.key, frozenset())
        disabled |= {
            rule.id
            for hero, rule in added
            if hero == matchup.hero and own[rule.id] != matchup.key
        }
        return matchup.replace(disabled_rule_ids=frozenset(disabled))

    return replace(
        new,
        rules=(*new.rules, *(rule for _, rule in added)),
        matchups=tuple(state(m) for m in new.matchups),
    )


def _heroes(results: Iterable[MatchupResult], key: CardKey) -> tuple[CardKey, ...]:
    return tuple(
        sorted(
            r.matchup.hero
            for r in results
            if not r.matchup.archived
            and r.resolved.config.match_deck[key] > r.start.match_deck[key]
        )
    )


def suggest(
    old: DeckInputs,
    new: DeckInputs,
    preserved: Iterable[PreserveResult],
    cards: CardDatabase,
    *,
    today: dt.date,
) -> tuple[CoreSuggestion, ...]:
    """Return the lock changes the new state suggests, sorted by card.

    ``new`` and ``preserved`` are the review's new state and Ignore results;
    ``old`` is the stored deck. Nothing without matchups.

    Raises:
        LoadoutChoiceNeededError: a state's default loadout needs a choice.
        UnknownCardError: a decklist card is missing from ``cards``.

    """
    final = final_state(new, preserved)
    now = resolve_deck(final, cards, today=today)
    before = resolve_deck(old, cards, today=today)
    core = final.tags.core
    was = untouched(before, cards)
    started = {key for r in before for key in r.start.match_deck}
    found: list[CoreSuggestion] = []
    for key in sorted(untouched(now, cards) - core - was):
        why = CoreWhy.UNTOUCHED if key in started else CoreWhy.NEW
        found.append(CoreSuggestion(key, core=True, why=why))
    gone = boarded(before, cards)
    found.extend(
        CoreSuggestion(key, core=False, why=CoreWhy.BOARDED, heroes=_heroes(now, key))
        for key in sorted((core & boarded(now, cards)) - gone)
    )
    return tuple(sorted(found, key=lambda s: s.key))
