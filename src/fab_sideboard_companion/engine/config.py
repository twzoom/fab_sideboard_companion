"""The resolved configuration of a matchup, its starting point and its sideboard.

``Configuration`` is what resolution produces and the actions in
``engine/actions.py`` change: the match deck (card-key counts), the
``Loadout`` and the ``FlagSet`` raised so far. It is an immutable value,
hashable and equal by value (M5 compares resolutions); every function here and
in the action modules returns a new one.

* ``default_config(decklist, derived)``: the starting configuration. A deck
  whose default loadout is a ``NeedsChoice`` has none until the user picks.
* ``available_sideboard(config, decklist)``: what can still be brought in.
* ``ActionContext``: the read-only inputs every action function takes.
"""

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.flags import FlagSet

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.flags import Flag
    from fab_sideboard_companion.domain.loadout import DerivedLoadout, Loadout
    from fab_sideboard_companion.domain.tags import DeckTags

type _Zone = frozenset[tuple[CardKey, int]]


def _freeze(counts: Mapping[CardKey, int]) -> _Zone:
    for key, count in counts.items():
        if count < 0:
            msg = f"match deck: {key} has count {count}, must not be negative"
            raise ValueError(msg)
    return frozenset((key, count) for key, count in counts.items() if count > 0)


@dataclass(frozen=True, slots=True, init=False)
class Configuration:
    """A matchup's match deck, loadout and flags. Treat it as an immutable value.

    The match deck is held as a frozenset of ``(CardKey, count)`` pairs (counts
    at least 1; zero counts passed in are dropped, negative ones raise
    ``ValueError``); ``match_deck`` returns a ``Counter`` copy. Equality and
    hashing use the three parts. ``dataclasses.replace`` does not work (custom
    ``__init__``): use ``with_match_deck``, ``with_loadout`` and ``with_flags``.
    """

    _match_deck: _Zone
    loadout: Loadout
    flags: FlagSet

    def __init__(
        self,
        match_deck: Mapping[CardKey, int],
        loadout: Loadout,
        flags: FlagSet | None = None,
    ) -> None:
        """Store the match deck counts, the loadout and the flags."""
        object.__setattr__(self, "_match_deck", _freeze(match_deck))
        object.__setattr__(self, "loadout", loadout)
        object.__setattr__(self, "flags", FlagSet() if flags is None else flags)

    @property
    def match_deck(self) -> Counter[CardKey]:
        """The match deck's deck cards (copy)."""
        return Counter(dict(self._match_deck))

    @property
    def match_deck_count(self) -> int:
        """The number of cards in the match deck."""
        return sum(count for _, count in self._match_deck)

    def with_match_deck(self, match_deck: Mapping[CardKey, int]) -> Configuration:
        """Return a copy with another match deck."""
        return Configuration(match_deck, self.loadout, self.flags)

    def with_loadout(self, loadout: Loadout) -> Configuration:
        """Return a copy with another loadout."""
        return Configuration(self.match_deck, loadout, self.flags)

    def with_flags(self, flags: Iterable[Flag]) -> Configuration:
        """Return a copy with ``flags`` added to the existing ones."""
        return Configuration(self.match_deck, self.loadout, self.flags | FlagSet(flags))


@dataclass(frozen=True, slots=True)
class Sideboard:
    """What is available to bring in: deck cards and equipment, as counts.

    A return value, not a hashable one: the fields are mutable ``Counter`` s.
    """

    cards: Counter[CardKey]
    equipment: Counter[CardKey]


@dataclass(frozen=True, slots=True)
class ActionContext:
    """The read-only inputs of an action function.

    ``protected_cuts`` and ``protected_adds`` are used by the tag pickers only
    (the resolver builds them). ``source`` is a short label for messages (the
    rule's name or summary); ``rule_id`` is part of every flag's condition.
    The hero is ``decklist.hero``.
    """

    decklist: DeckList
    cards: CardDatabase
    tags: DeckTags
    source: str
    rule_id: str
    protected_cuts: frozenset[CardKey] = frozenset()
    protected_adds: frozenset[CardKey] = frozenset()


def default_config(decklist: DeckList, derived: DerivedLoadout) -> Configuration:
    """Return the starting configuration: main deck, derived loadout, its flags.

    Takes the ``DerivedLoadout`` (not just the decklist): a ``NeedsChoice`` has
    no default configuration, and resolving it is the caller's job.
    """
    return Configuration(decklist.main, derived.loadout, derived.flags)


def available_sideboard(config: Configuration, decklist: DeckList) -> Sideboard:
    """Return the sideboard deck cards and equipment left for ``config``.

    Deck cards: ``main`` plus ``side_cards`` minus the match deck. Equipment:
    ``default_loadout`` plus ``side_equipment`` minus the loadout's items (so
    spare copies, choice leftovers and spare modular items are included).
    """
    cards = decklist.main + decklist.side_cards - config.match_deck
    equipment = (
        decklist.default_loadout
        + decklist.side_equipment
        - Counter(config.loadout.items)
    )
    return Sideboard(cards, equipment)
