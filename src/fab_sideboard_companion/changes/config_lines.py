"""Write the difference of two configurations as rule lines."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.loadout_pairs import pair_loadouts
from fab_sideboard_companion.domain.rules import Line, Side

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.engine.config import Configuration


def same_config(first: Configuration, second: Configuration) -> bool:
    """Whether match deck and loadout are equal (the flags don't count)."""
    return first.match_deck == second.match_deck and first.loadout == second.loadout


def lines_between(
    target: Configuration, now: Configuration, cards: CardDatabase
) -> tuple[list[Line], tuple[CardKey, ...]]:
    """Return the lines that turn ``now`` into ``target`` and what they can't cover.

    Empty lines and nothing unpaired: equal. Deck cards are plain lines;
    equipment and weapons are swaps (``pair_loadouts``).
    """
    lines: list[Line] = []
    gain = target.match_deck - now.match_deck
    loss = now.match_deck - target.match_deck
    lines.extend(Line.card(Side.REMOVE, key, n) for key, n in sorted(loss.items()))
    lines.extend(Line.card(Side.ADD, key, n) for key, n in sorted(gain.items()))
    paired = pair_loadouts(now.loadout, target.loadout, cards)
    return [*lines, *paired.lines], paired.unpaired
