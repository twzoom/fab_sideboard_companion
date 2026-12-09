"""Tag line pickers: which cards a removed tag line cuts and an added one brings in.

Both are pure functions over a ``TagRanking`` (best card first), the available
copies and a ``protected`` set of card keys that are never picked (building the
set is the resolver's job). They return a ``Pick``: the picked keys in
pick order (a card repeats once per copy) and the shortfall, the number of
copies asked for that could not be found.

**Cut walk** (``pick_cuts``, from the match deck): candidates are the ranked
cards with copies left that are not protected, in ranking order. Each round
takes one copy of every candidate; rounds repeat (cycling back to the top)
until the count is met or no copies are left. With ``concentrate`` the walk
takes every copy of the first candidate, then of the next, and so on.

**Add walk** (``pick_adds``, from the sideboard deck cards as they were before
the rule's cuts, so a swap never brings back what it cut): exactly the cut walk
without ``concentrate``, following the ranking order only. Pitch plays no part:
the same name at two pitches is two ranked cards (identity is name + pitch).
``concentrate`` applies to the cut side only.
"""

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.tags import TagRanking


@dataclass(frozen=True, slots=True)
class Pick:
    """The picked keys in pick order (with repeats) and the missing copies."""

    keys: tuple[CardKey, ...]
    shortfall: int


def _rounds(left: Counter[CardKey], count: int) -> list[CardKey]:
    """Walk ``left`` in order, one copy per card per round, cycling to the top."""
    picked: list[CardKey] = []
    while len(picked) < count and left:
        for key in list(left):
            if len(picked) == count:
                break
            picked.append(key)
            left[key] -= 1
            if not left[key]:
                del left[key]
    return picked


def _counter(
    ranking: TagRanking,
    available: Mapping[CardKey, int],
    protected: Collection[CardKey],
) -> Counter[CardKey]:
    """Return the copies of each ranked, unprotected card, in ranking order."""
    return Counter(
        {
            key: available[key]
            for key in ranking.order
            if available.get(key, 0) > 0 and key not in protected
        }
    )


def pick_cuts(
    ranking: TagRanking,
    available: Mapping[CardKey, int],
    protected: Collection[CardKey],
    count: int,
    *,
    concentrate: bool = False,
) -> Pick:
    """Pick ``count`` copies to cut from ``available`` (the match deck)."""
    left = _counter(ranking, available, protected)
    picked: list[CardKey] = []
    if concentrate:
        for key in list(left):
            picked.extend([key] * min(left[key], count - len(picked)))
    else:
        picked = _rounds(left, count)
    return Pick(tuple(picked), count - len(picked))


def pick_adds(
    ranking: TagRanking,
    available: Mapping[CardKey, int],
    protected: Collection[CardKey],
    count: int,
) -> Pick:
    """Pick ``count`` copies to add from ``available`` (the sideboard deck cards).

    The cut walk without ``concentrate``; pitch plays no part.
    """
    picked = _rounds(_counter(ranking, available, protected), count)
    return Pick(tuple(picked), count - len(picked))
