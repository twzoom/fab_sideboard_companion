"""The default loadout an import picks by itself (owner decision).

A sync or a new deck whose main equipment overflows the slots used to wait for
the user's pick. An import now picks: ``pick_default`` returns nothing when the
loadout is settled (``derive_default`` with the stored choice), else a choice
and a warning. Deck edits and card data updates still ask.

The pick prefers the items used in most of the PDF's matchups: a main copy is
used in a matchup that does not cut it (a matchup can only cut, or bring in
more from the sideboard). Ties go to the first by name, then pitch. Items are
taken one copy at a time, starting from what no conflict touches, while they
still fit (``choice_conflicts``); overlapping conflicts (two-handers against
one-handers, modular items) are settled together, never one at a time.
"""

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.loadout import (
    DerivedLoadout,
    NeedsChoice,
    choice_conflicts,
    derive_default,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.loadout import LoadoutChoice, ModularZones
    from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup


@dataclass(frozen=True, slots=True)
class DefaultPick:
    """The default loadout choice an import picked, and the warning saying so."""

    choice: dict[CardKey, int]
    warning: str


def _usage(
    main: Counter[CardKey], matchups: Sequence[FabraryMatchup]
) -> dict[tuple[CardKey, int], int]:
    """Return, per main copy ``(key, n)``, the matchups that still hold it."""
    deltas: list[Counter[CardKey]] = [Counter() for _ in matchups]
    for delta, matchup in zip(deltas, matchups, strict=True):
        for change in matchup.changes:
            delta[change.key] += change.delta
    return {
        (key, copy): sum(1 for delta in deltas if count + delta[key] >= copy)
        for key, count in main.items()
        for copy in range(1, count + 1)
    }


def _listed(keys: Iterable[CardKey]) -> str:
    return ", ".join(map(str, keys)) or "nothing"


def _warning(needs: NeedsChoice, chosen: Counter[CardKey], *, by_use: bool) -> str:
    parts = []
    for conflict in needs.options:
        candidates = Counter(conflict.candidates)
        kept = sorted((candidates & chosen).elements())
        left = sorted((candidates - chosen).elements())
        parts.append(f"{conflict.subject}: {_listed(kept)} (left out: {_listed(left)})")
    how = "preferring the equipment most matchups use" if by_use else "by name"
    return (
        f"The default loadout was picked for you, {how}: {'; '.join(parts)}."
        " Check it on the Deck tab."
    )


def pick_default(
    decklist: DeckList,
    matchups: Sequence[FabraryMatchup],
    cards: CardDatabase,
    stored: LoadoutChoice | None,
    zones: ModularZones = (),
) -> DefaultPick | None:
    """Return the default loadout an import picks, ``None`` when it needs none.

    ``stored`` is the deck's saved choice: when it settles the loadout there is
    nothing to pick, so a re-sync never replaces the user's pick. ``zones``
    are the deck's modular slots. ``None`` too
    when nothing fits (a hero who can equip none of the items): the user is
    asked as before.
    """
    main = Counter(decklist.default_loadout)
    needs = derive_default(main, cards, decklist.hero, stored, zones)
    if not isinstance(needs, NeedsChoice):
        return None
    usage = _usage(main, matchups)
    contested = {key for conflict in needs.options for key in conflict.candidates}
    fixed = Counter(needs.fixed)
    copies = sorted(
        (
            (key, copy)
            for key, count in main.items()
            if key in contested
            for copy in range(fixed[key] + 1, count + 1)
        ),
        key=lambda item: (-usage[item], item[0], item[1]),
    )
    chosen = Counter(fixed)
    for key, _ in copies:
        trial = chosen + Counter({key: 1})
        if not choice_conflicts(trial, cards, decklist.hero):
            chosen = trial
    if not chosen:
        return None
    settled = derive_default(main, cards, decklist.hero, chosen, zones)
    if not isinstance(settled, DerivedLoadout):
        return None
    return DefaultPick(dict(chosen), _warning(needs, chosen, by_use=bool(matchups)))
