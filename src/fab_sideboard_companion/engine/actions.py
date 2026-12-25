"""Deck lines: the card and tag lines of a rule that move deck cards.

A rule's deck lines apply together, every one checked before it is applied.
Removes come first, against the match deck as it was before the rule: card
lines (as many copies as are there), then tag lines in canonical order, each
picking among the copies no earlier line took (``engine/pickers.py`` has the
walk rules). Adds then come from the sideboard as it was before the rule, minus
every card the rule cut (a rule never brings back what it cut): card lines
first, then tag lines. Any missing copy raises one Error flag
(``NOT_FULLY_APPLIED``) naming what is missing (a card the rule cut itself is
named as such), and the rest still applies.
Functions return a new ``Configuration`` with the flags added; copy limits and
match-deck size are validation's job.
"""

from collections import Counter
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import FlagLevel
from fab_sideboard_companion.domain.flags import Flag
from fab_sideboard_companion.domain.rules import CardTarget, Side, TagTarget
from fab_sideboard_companion.domain.tag_stats import tag_label
from fab_sideboard_companion.engine.config import available_sideboard
from fab_sideboard_companion.engine.pickers import pick_adds, pick_cuts

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.rules import Line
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


def _cards_of(lines: Iterable[Line]) -> dict[CardKey, int]:
    return {
        line.target.key: line.count
        for line in lines
        if isinstance(line.target, CardTarget)
    }


def _tags_of(lines: Iterable[Line]) -> list[tuple[TagTarget, int]]:
    return [
        (line.target, line.count)
        for line in lines
        if isinstance(line.target, TagTarget)
    ]


def _flag(
    ctx: ActionContext,
    cards: dict[str, dict[CardKey, int]],
    tags: dict[str, int],
    cut: Counter[CardKey],
) -> Flag:
    parts = []
    if cards["out"]:
        parts.append(f"not in the match deck: {_describe(cards['out'])}")
    kept_out = {key: n for key, n in cards["in"].items() if key in cut}
    absent = {key: n for key, n in cards["in"].items() if key not in cut}
    if absent:
        parts.append(f"not in the sideboard: {_describe(absent)}")
    if kept_out:
        parts.append(f"taken out by the same rule: {_describe(kept_out)}")
    roles = ctx.tags.role_tag_names
    parts.extend(
        f"{short} short on {tag_label(tag, roles)}"
        for tag, short in sorted(tags.items())
    )
    return Flag.create(
        FlagLevel.ERROR,
        NOT_FULLY_APPLIED,
        f"{ctx.source} could not be fully applied ({'; '.join(parts)})",
        ctx.source,
        condition={
            "rule": ctx.rule_id,
            "missing_out": cards["out"],
            "missing_in": cards["in"],
            "short_tags": tags,
        },
    )


def apply_deck_lines(
    config: Configuration, lines: Iterable[Line], ctx: ActionContext
) -> Configuration:
    """Apply a rule's deck ``lines`` (see the module docstring for the order).

    Applies as many copies as are there; a shortfall on any line gives one
    ``action.not_fully_applied`` Error flag listing it, so a short rule can
    change the match-deck size by less than the lines' difference.
    """
    lines = tuple(lines)
    removes = [line for line in lines if line.side is Side.REMOVE]
    adds = [line for line in lines if line.side is Side.ADD]
    match_deck = config.match_deck
    cut, missing_out = _take(match_deck, _cards_of(removes))
    short: dict[str, int] = {}
    for target, count in _tags_of(removes):
        pick = pick_cuts(
            ctx.tags.ranking(target.tag),
            match_deck - cut,
            ctx.protected_cuts,
            count,
            concentrate=target.concentrate,
        )
        cut += Counter(pick.keys)
        if pick.shortfall:
            short[target.tag] = short.get(target.tag, 0) + pick.shortfall
    side = Counter(
        {
            key: n
            for key, n in available_sideboard(config, ctx.decklist).items()
            if key not in cut  # a rule never brings back what it cut
        }
    )
    added, missing_in = _take(side, _cards_of(adds))
    for target, count in _tags_of(adds):
        pick = pick_adds(
            ctx.tags.ranking(target.tag), side - added, ctx.protected_adds, count
        )
        added += Counter(pick.keys)
        if pick.shortfall:
            short[target.tag] = short.get(target.tag, 0) + pick.shortfall
    result = config.with_match_deck(match_deck - cut + added)
    if missing_out or missing_in or short:
        asked = {"out": missing_out, "in": missing_in}
        result = result.with_flags([_flag(ctx, asked, short, cut)])
    return result
