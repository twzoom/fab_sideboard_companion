"""Deck-card actions: concrete swap, add/cut and tag swap.

Every action is checked before it is applied: outs come from the match deck,
ins from the sideboard as it was before the action. Each entry applies as many
copies as are there; any missing copy raises one Error flag
(``NOT_FULLY_APPLIED``) naming what is missing, and the rest still applies.
Functions return a new ``Configuration`` with the flags added; copy limits and
match-deck size are validation's job.
"""

from collections import Counter
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import FlagLevel
from fab_sideboard_companion.domain.flags import Flag
from fab_sideboard_companion.domain.tag_stats import tag_label
from fab_sideboard_companion.engine.config import available_sideboard
from fab_sideboard_companion.engine.pickers import pick_adds, pick_cuts

if TYPE_CHECKING:
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.rules import AddCut, ConcreteSwap, TagSwap
    from fab_sideboard_companion.engine.config import ActionContext, Configuration
    from fab_sideboard_companion.engine.pickers import Pick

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
    side = available_sideboard(config, ctx.decklist)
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


def _tag_flag(ctx: ActionContext, action: TagSwap, cut: Pick, add: Pick) -> Flag:
    parts = []
    roles = ctx.tags.role_tag_names
    if cut.shortfall:
        parts.append(
            f"{cut.shortfall} short on cuts tagged {tag_label(action.cut_tag, roles)}"
        )
    if add.shortfall:
        parts.append(
            f"{add.shortfall} short on adds tagged {tag_label(action.add_tag, roles)}"
        )
    return Flag.create(
        FlagLevel.ERROR,
        NOT_FULLY_APPLIED,
        f"{ctx.source} could not be fully applied ({'; '.join(parts)})",
        ctx.source,
        condition={
            "rule": ctx.rule_id,
            "cut_tag": action.cut_tag,
            "add_tag": action.add_tag,
            "count": action.count,
            "missing_cut": cut.shortfall,
            "missing_add": add.shortfall,
        },
    )


def apply_tag_swap(
    config: Configuration, action: TagSwap, ctx: ActionContext
) -> Configuration:
    """Cut ``count`` cards tagged ``cut_tag`` and add ``count`` tagged ``add_tag``.

    Cuts walk the cut tag's ranking over the match deck, adds walk the add tag's
    ranking over the sideboard as it was before the cuts, leaving out the cards
    this rule cut, in ranking order only (``engine/pickers.py`` has the walk
    rules). Each side applies as far as it can; a shortfall on
    either gives one ``action.not_fully_applied`` Error flag, so a short tag
    swap can change the match-deck size.
    """
    match_deck = config.match_deck
    cut = pick_cuts(
        ctx.tags.ranking(action.cut_tag),
        match_deck,
        ctx.protected_cuts,
        action.count,
        concentrate=action.concentrate,
    )
    side = {
        key: n
        for key, n in available_sideboard(config, ctx.decklist).items()
        if key not in cut.keys  # a swap never brings back what it cut
    }
    add = pick_adds(
        ctx.tags.ranking(action.add_tag),
        side,
        ctx.protected_adds,
        action.count,
    )
    result = config.with_match_deck(match_deck - Counter(cut.keys) + Counter(add.keys))
    if cut.shortfall or add.shortfall:
        result = result.with_flags([_tag_flag(ctx, action, cut, add)])
    return result
