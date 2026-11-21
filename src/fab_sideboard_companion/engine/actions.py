"""Concrete deck-card actions: ``apply_concrete_swap`` and ``apply_add_cut``.

Every action is checked before it is applied: outs come from the match deck,
ins from the sideboard as it was before the action. Each entry applies as many
copies as are there; any missing copy raises one Error flag
(``NOT_FULLY_APPLIED``) naming what is missing, and the rest still applies.
Functions return a new ``Configuration`` with the flags added; copy limits and
match-deck size are validation's job (#16).
"""

from collections import Counter
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import FlagLevel
from fab_sideboard_companion.domain.flags import Flag
from fab_sideboard_companion.engine.config import available_sideboard

if TYPE_CHECKING:
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.rules import AddCut, ConcreteSwap
    from fab_sideboard_companion.engine.config import ActionContext, Configuration

NOT_FULLY_APPLIED = "action.not_fully_applied"


def _take(
    pool: Counter[CardKey], wanted: dict[CardKey, int]
) -> tuple[Counter[CardKey], dict[CardKey, int]]:
    """Return what could be taken from ``pool`` and the shortfall per card."""
    taken: Counter[CardKey] = Counter()
    missing: dict[CardKey, int] = {}
    for key, count in sorted(wanted.items()):
        got = min(count, pool[key])
        if got:
            taken[key] = got
        if got < count:
            missing[key] = count - got
    return taken, missing


def _describe(missing: dict[CardKey, int]) -> str:
    return ", ".join(f"{count}x {key}" for key, count in sorted(missing.items()))


def _flag(
    ctx: ActionContext,
    asked: dict[str, dict[CardKey, int]],
    missing: dict[str, dict[CardKey, int]],
) -> Flag:
    parts = []
    if missing["out"]:
        parts.append(f"not in the match deck: {_describe(missing['out'])}")
    if missing["in"]:
        parts.append(f"not in the sideboard: {_describe(missing['in'])}")
    return Flag.create(
        FlagLevel.ERROR,
        NOT_FULLY_APPLIED,
        f"{ctx.source} could not be fully applied ({'; '.join(parts)})",
        ctx.source,
        condition={
            "rule": ctx.rule_id,
            "asked_out": asked["out"],
            "asked_in": asked["in"],
            "missing_out": missing["out"],
            "missing_in": missing["in"],
        },
    )


def _apply(
    config: Configuration,
    ctx: ActionContext,
    outs: dict[CardKey, int],
    ins: dict[CardKey, int],
) -> Configuration:
    match_deck = config.match_deck
    cut, missing_out = _take(match_deck, outs)
    side = available_sideboard(config, ctx.decklist).cards
    added, missing_in = _take(side, ins)
    result = config.with_match_deck(match_deck - cut + added)
    if missing_out or missing_in:
        flag = _flag(
            ctx,
            {"out": outs, "in": ins},
            {"out": missing_out, "in": missing_in},
        )
        result = result.with_flags([flag])
    return result


def apply_concrete_swap(
    config: Configuration, action: ConcreteSwap, ctx: ActionContext
) -> Configuration:
    """Cut the swap's outs from the match deck and bring its ins from the sideboard.

    Applies as many copies as are there; a shortfall on either side gives one
    ``action.not_fully_applied`` Error flag listing it.
    """
    return _apply(config, ctx, action.out_counts, action.in_counts)


def apply_add_cut(
    config: Configuration, action: AddCut, ctx: ActionContext
) -> Configuration:
    """Add (``delta > 0``) or cut (``delta < 0``) copies of one card.

    The match-deck size changes by exactly ``|delta|`` when all copies are
    available; otherwise as many as are there, with an
    ``action.not_fully_applied`` Error flag.
    """
    if action.delta > 0:
        return _apply(config, ctx, {}, {action.key: action.delta})
    return _apply(config, ctx, {action.key: -action.delta}, {})
