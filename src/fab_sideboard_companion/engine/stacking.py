"""Stacking warnings: two applied rules that touch the same card or tag.

``stacking_flags(applied)`` takes the ``AppliedRule`` records of
``engine.resolve.resolve_traced`` and returns one ``resolve.stacking`` Warning
per pair of rules that share a touched card or tag, in application order of the
pair's rules. The fingerprint condition is the two rule ids only
(``frozenset``), never the shared items, so editing what a rule touches keeps
an acknowledgment (owner decision 2026-11-17: a pair acknowledgment lasts until
a rule of the pair is deleted or withdrawn). Each result carries the
``RulePair`` as well, for the per-deck pair acknowledgments (#17).
"""

from dataclasses import dataclass
from itertools import combinations
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import FlagLevel
from fab_sideboard_companion.domain.flags import Flag
from fab_sideboard_companion.domain.rules import RulePair

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fab_sideboard_companion.engine.resolve import AppliedRule

STACKING = "resolve.stacking"
"""Warning code: two applied rules touch the same card or tag."""


@dataclass(frozen=True, slots=True)
class StackingFlag:
    """A stacking warning with the pair of rules it is about."""

    pair: RulePair
    flag: Flag


def stacking_flags(applied: Iterable[AppliedRule]) -> tuple[StackingFlag, ...]:
    """Return one stacking warning per pair of applied rules sharing an item.

    Shared cards and tags are named in the message, sorted. The flag's subject
    is the earlier rule's label.
    """
    flags: list[StackingFlag] = []
    for first, second in combinations(tuple(applied), 2):
        cards = first.cards & second.cards
        tags = first.tags & second.tags
        if not cards and not tags:
            continue
        shared = [str(k) for k in sorted(cards)] + [f"tag {t}" for t in sorted(tags)]
        pair = RulePair.of(first.rule_id, second.rule_id)
        flag = Flag.create(
            FlagLevel.WARNING,
            STACKING,
            f"{first.label} and {second.label} both touch {', '.join(shared)}",
            first.label,
            condition=frozenset({pair.first, pair.second}),
        )
        flags.append(StackingFlag(pair, flag))
    return tuple(flags)
