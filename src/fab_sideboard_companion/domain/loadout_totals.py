"""Totals of arcane barrier and spellvoid over an equipped loadout.

``loadout_total`` adds a card's numbered keywords (``spellvoid-2``) and resolves
its X where the loadout decides it. A few cards need an entry in a small table,
keyed by (exact card name, keyword slug), mostly with the phrase of the card text
it is based on (the slow tests in ``tests/domain/test_loadout_totals.py`` check
the phrases against the downloaded card data and fail on a new card that needs an
entry):

* ``RESOLVED_X``: an X the loadout decides.
* ``UNRESOLVED_X``: a known X the loadout does not decide; it stays an X.
* ``GRANTED``: the card gives the keyword to something else, so it adds nothing.
* ``CONDITIONAL``: the card has the keyword only under a condition. It counts in
  full, as if the condition holds (owner 2026-11-26).
"""

from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from fab_sideboard_companion.domain.cards import Card


@dataclass(frozen=True, slots=True)
class Amount:
    """A total: a number plus ``unresolved_x`` times an unknown X."""

    number: int
    unresolved_x: int = 0

    def text(self) -> str:
        """Return the printed total: ``3``, ``2+X``, ``X`` or ``2X``."""
        if not self.unresolved_x:
            return str(self.number)
        x = "X" if self.unresolved_x == 1 else f"{self.unresolved_x}X"
        return f"{self.number}+{x}" if self.number else x


@dataclass(frozen=True, slots=True)
class ResolvedX:
    """How a card's X follows from the equipped cards (``value``)."""

    phrase: str
    value: Callable[[Sequence[Card]], int]


def _arcanite_equipment(items: Sequence[Card]) -> int:
    return sum(card.is_equipment and "Arcanite" in card.key.name for card in items)


RESOLVED_X: Mapping[tuple[str, str], ResolvedX] = MappingProxyType(
    {
        ("Arcanite Fortress", "spellvoid"): ResolvedX(
            "where X is the number of equipment you control with Arcanite in their "
            "name",
            _arcanite_equipment,
        ),
    }
)
"""Cards whose X the equipped loadout decides."""

UNRESOLVED_X: frozenset[tuple[str, str]] = frozenset(
    {("Mask of the Swarming Claw", "spellvoid")}  # X: the number of chain links
)
"""Known X cards that a loadout can't resolve."""

GRANTED: Mapping[tuple[str, str], str] = MappingProxyType(
    {
        ("Amethyst Tiara", "spellvoid"): (
            "Runechants you control get **Spellvoid 1** this turn"
        ),
    }
)
"""Cards that give the keyword to something else, with the phrase saying so."""

CONDITIONAL: Mapping[tuple[str, str], str] = MappingProxyType(
    {
        ("Arcanite Skullcap", "arcane-barrier"): (
            "If you have less {h} than your opponent, this gets +1{d} and "
            "**Arcane Barrier 3**"
        ),
        ("Skera Strapping", "spellvoid"): (
            "If you've pitched a card with 6 or more {p} this turn, this gets "
            "**spellvoid 3**"
        ),
        ("Volcanic Vice", "spellvoid"): (
            "If you've created a Seismic Surge this turn, this gets **spellvoid 3**"
        ),
    }
)
"""Cards with the keyword under a condition; their number counts in full."""


def loadout_total(keyword: str, items: Sequence[Card]) -> Amount:
    """Return the total of ``keyword`` over ``items``, the equipped cards.

    ``keyword`` is a slug without a number (``"arcane-barrier"``); ``items`` holds
    every equipped card, with repeats. The keyword without a number adds nothing.
    """
    number = unresolved = 0
    for card in items:
        entry = (card.key.name, keyword)
        if entry in GRANTED:
            continue
        for slug in card.keywords:
            stem, _, value = slug.rpartition("-")
            if stem != keyword:
                continue
            if value != "x":
                number += int(value)
            elif entry in RESOLVED_X:
                number += RESOLVED_X[entry].value(items)
            else:
                unresolved += 1
    return Amount(number, unresolved)
