"""Tag swap pickers: which cards a ``TagSwap`` cuts and which it brings in.

Both are pure functions over a ``TagRanking`` (best card first), the available
copies and a ``protected`` set of card keys that are never picked (building the
set is the resolver's job, #15). They return a ``Pick``: the picked keys in
pick order (a card repeats once per copy) and the shortfall, the number of
copies asked for that could not be found.

**Cut walk** (``pick_cuts``, from the match deck): candidates are the ranked
cards with copies left that are not protected, in ranking order. Each round
takes one copy of every candidate; rounds repeat (cycling back to the top)
until the count is met or no copies are left. With ``concentrate`` the walk
takes every copy of the first candidate, then of the next, and so on.

**Add walk** (``pick_adds``, from the sideboard deck cards as they were before
the rule's cuts, so a swap never brings back what it cut): candidates are the
ranked, unprotected cards with copies left. The walk goes in rounds like the
cut walk (one copy per card per round); a round ends when every candidate with
copies left has been picked once, and the next starts from the top. For pick
``i`` while ``i`` is below the number of cuts it takes the highest-ranked
candidate not yet picked in the round with the pitch of cut ``i`` (white is an
ordinary pitch value); if none has that pitch, the highest-ranked candidate not
yet picked in the round. Picks beyond the cuts take the highest-ranked
candidate not yet picked in the round. ``concentrate`` applies to the cut side
only.
"""

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.tags import TagRanking


@dataclass(frozen=True, slots=True)
class Pick:
    """The picked keys in pick order (with repeats) and the missing copies."""

    keys: tuple[CardKey, ...]
    shortfall: int


def _candidates(
    ranking: TagRanking,
    available: Mapping[CardKey, int],
    protected: Collection[CardKey],
) -> list[CardKey]:
    return [
        key
        for key in ranking.order
        if available.get(key, 0) > 0 and key not in protected
    ]


def pick_cuts(
    ranking: TagRanking,
    available: Mapping[CardKey, int],
    protected: Collection[CardKey],
    count: int,
    *,
    concentrate: bool = False,
) -> Pick:
    """Pick ``count`` copies to cut from ``available`` (the match deck)."""
    left = Counter(
        {k: available[k] for k in _candidates(ranking, available, protected)}
    )
    picked: list[CardKey] = []
    if concentrate:
        for key in list(left):
            picked.extend([key] * min(left[key], count - len(picked)))
    else:
        while len(picked) < count and left:
            for key in list(left):
                if len(picked) == count:
                    break
                picked.append(key)
                left[key] -= 1
                if not left[key]:
                    del left[key]
    return Pick(tuple(picked), count - len(picked))


def pick_adds(
    ranking: TagRanking,
    available: Mapping[CardKey, int],
    protected: Collection[CardKey],
    cuts: Sequence[CardKey],
    count: int,
) -> Pick:
    """Pick ``count`` copies to add from ``available`` (the sideboard deck cards).

    ``cuts`` are the keys this rule cut, in pick order; each add prefers the
    pitch of the cut at its position.
    """
    candidates = _candidates(ranking, available, protected)
    left = Counter({key: available[key] for key in candidates})
    in_round: set[CardKey] = set()
    picked: list[CardKey] = []
    while len(picked) < count:
        pool = [key for key in candidates if left[key] > 0 and key not in in_round]
        if not pool:
            if not in_round:
                break
            in_round.clear()
            continue
        choice = pool[0]
        if len(picked) < len(cuts):
            wanted = cuts[len(picked)].pitch
            choice = next((key for key in pool if key.pitch == wanted), choice)
        picked.append(choice)
        left[choice] -= 1
        in_round.add(choice)
    return Pick(tuple(picked), count - len(picked))
