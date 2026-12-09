"""Rules a sync breaks, their fixes, and where Ignore isn't offered.

Pure functions over the inputs of ``changes.causes.analyze`` (spec "Change
handling"). ``find_breaks`` returns a ``BreakReport``.

**Breaks.** A card a rule names has a problem in a state when it is gone from
the decklist (``CUT``), not legal or banned in the state's format
(``ILLEGAL``), or the rule asks for more copies than the decklist holds in all
zones together (``SHORT``: a move between zones never breaks a rule). A card is
on one side of a rule once, so its ask is its line's count. Tag lines name no
card. A rule and card are listed only when ``new`` has a problem and ``old``
had none: a rule that was already broken is not listed, even when it gets
worse. A break needs no reviewed matchup, and never opens a review by itself.

**Fixes** (at most three, in this order): ``CUT``/``ILLEGAL``: the two best
replacements, then ``DROP`` (the rule goes). ``SHORT``: ``CLAMP`` (ask for what
is left; a rule of one card per side shrinks the other side by the same count,
and an equipment swap keeps its counts balanced), ``FILL`` (keep what is left
and take the rest from the best candidate; not offered for a removed equipment
item), ``DROP``.

A candidate is legal, not named by the rule, and holds every copy it takes
over in its side's pool: cards brought in from the sideboard, cards cut from
the main deck (never ``core`` ones); items brought in from the sideboard
equipment and the default loadout's spares, items removed from the worn
loadout. A replacement for an equipment or weapon must still be able to take
the place of the item it is paired with (``domain.rule_pairs.can_replace``);
the lines that name the replaced card then name the candidate. Candidates rank
by shared role tags, then shared keyword tags, same pitch, a shared card type,
then card key.

A fix is offered only if the rule's lines then apply to the new default
configuration without a shortfall of the card it clamps to or brings in (other
broken cards of the rule don't count; they have their own breaks). So a
``CLAMP`` to the decklist's copies is left out when the side that needs them
holds fewer, and only ``DROP`` may remain.

Each fix changes the broken rule for one card. Apply one fix at a time: rerun
``analyze`` and ``find_breaks`` with the new rule in both states before
applying another fix of the same rule.

**Apply only.** A matchup whose old result differs from its new one in a way
Ignore can't write down (an equipment difference with no swap, see
``domain.loadout_pairs``) offers only Apply for every cause of the change.
"""

import re
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import Choice, FixKind
from fab_sideboard_companion.domain.loadout import NeedsChoice, derive_default
from fab_sideboard_companion.domain.loadout_pairs import pair_loadouts
from fab_sideboard_companion.domain.rule_pairs import (
    ItemKind,
    can_replace,
    kind_of,
    pair_problems,
    split_lines,
)
from fab_sideboard_companion.domain.rules import Line, Side, rule_order
from fab_sideboard_companion.domain.tags import KEYWORD, TYPE
from fab_sideboard_companion.domain.targets import parse_target
from fab_sideboard_companion.engine.actions import NOT_FULLY_APPLIED, apply_deck_lines
from fab_sideboard_companion.engine.config import (
    ActionContext,
    Configuration,
    default_config,
)
from fab_sideboard_companion.engine.deck_resolution import (
    LoadoutChoiceNeededError,
    sync_tags,
)
from fab_sideboard_companion.engine.loadout_actions import apply_swap
from fab_sideboard_companion.engine.matching import applicable_rules
from fab_sideboard_companion.engine.tags import inferred_tags
from fab_sideboard_companion.formats.validate import legality_flags

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Mapping

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.changes.causes import (
        Cause,
        MatchupChange,
        ReviewAnalysis,
    )
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.loadout import DerivedLoadout
    from fab_sideboard_companion.domain.matchup import PlanKey
    from fab_sideboard_companion.domain.rules import Rule
    from fab_sideboard_companion.engine.deck_resolution import DeckInputs

MAX_REPLACEMENTS = 2
"""Replacements offered for a cut or illegal card (``DROP`` fills the third)."""

_NUMBER = re.compile(r"-(\d+|x)$")
"""The number of a numbered keyword tag (``kw:ward-1``)."""


class BreakKind(StrEnum):
    """Why a rule can no longer use a card."""

    CUT = "cut"
    ILLEGAL = "illegal"
    SHORT = "short"


@dataclass(frozen=True, slots=True)
class Fix:
    """One offered fix.

    ``rule`` is the whole new rule (same id), ``None`` for ``DROP``; ``card``
    is the candidate of ``REPLACE`` and ``FILL``.
    """

    kind: FixKind
    rule: Rule | None
    card: CardKey | None = None


@dataclass(frozen=True, slots=True)
class RuleBreak:
    """A card that ``rule`` can no longer use since the sync.

    ``asked`` is the copies the rule asks for, ``available`` the copies the new
    decklist holds. ``plans`` are the matchups the rule applies to and is
    enabled in, in the inputs' order (maybe none).
    """

    rule: Rule
    card: CardKey
    kind: BreakKind
    asked: int
    available: int
    plans: tuple[PlanKey, ...]
    fixes: tuple[Fix, ...]


@dataclass(frozen=True, slots=True)
class BreakReport:
    """The breaks of a sync and the causes that are Apply only per matchup.

    ``breaks`` are in rule order, then by card. ``follow_only`` holds
    ``(plan, cause)``: the matchup's old result needs the cause's card (more
    copies than the new decklist holds, or one now illegal), so Ignore isn't
    offered for that cause there.
    """

    breaks: tuple[RuleBreak, ...]
    follow_only: frozenset[tuple[PlanKey, Cause]]

    def choices_for(self, cause: Cause, plan: PlanKey) -> tuple[Choice, ...]:
        """Return the choices ``cause`` offers for the matchup ``plan``.

        Ask here, not ``Cause.choices``: Apply only is per matchup and cause.
        """
        if (plan, cause) in self.follow_only:
            return (Choice.FOLLOW,)
        return cause.choices


class _Side(StrEnum):
    """How a line uses a card; each side has its own candidate pool."""

    ADD = "add"
    CUT = "cut"
    WEAR = "wear"
    UNWEAR = "unwear"


_DECK_SIDES = frozenset({_Side.ADD, _Side.CUT})


def _side_of(line: Line, cards: CardDatabase) -> _Side | None:
    """Return the side of a card line (``None`` for a tag line)."""
    key = line.key
    if key is None:
        return None
    loadout = kind_of(key, cards) is not ItemKind.DECK
    if line.side is Side.ADD:
        return _Side.WEAR if loadout else _Side.ADD
    return _Side.UNWEAR if loadout else _Side.CUT


def _asks(rule: Rule, cards: CardDatabase) -> dict[CardKey, tuple[_Side, int]]:
    """Return the side and copies ``rule`` asks of each card it names."""
    asks: dict[CardKey, tuple[_Side, int]] = {}
    for line in rule.lines:
        side = _side_of(line, cards)
        if line.key is not None and side is not None:
            asks[line.key] = (side, line.count)
    return asks


def _problem(
    state: DeckInputs, key: CardKey, asked: int, cards: CardDatabase
) -> BreakKind | None:
    available = state.decklist.total_copies(key)
    if not available:
        return BreakKind.CUT
    if legality_flags(cards.get(key), state.format):
        return BreakKind.ILLEGAL
    return BreakKind.SHORT if asked > available else None


def _replaced(rule: Rule, old: CardKey, new: CardKey) -> tuple[Line, ...]:
    """Return ``rule``'s lines naming ``new`` wherever they name ``old``."""
    lines: list[Line] = []
    for line in rule.lines:
        key = line.key
        if key is None:
            lines.append(line)
            continue
        replaces = new if line.replaces == old else line.replaces
        lines.append(
            Line.card(line.side, new if key == old else key, line.count, replaces)
        )
    return tuple(lines)


@dataclass(frozen=True, slots=True)
class _Pools:
    """What the fixes of one sync choose candidates from."""

    new: DeckInputs
    cards: CardDatabase
    derived: DerivedLoadout
    sides: Mapping[_Side, Counter[CardKey]]

    @classmethod
    def of(cls, new: DeckInputs, cards: CardDatabase) -> _Pools:
        decklist = new.decklist
        derived = derive_default(
            decklist.default_loadout, cards, decklist.hero, new.loadout_choice
        )
        if isinstance(derived, NeedsChoice):
            msg = f"Deck {new.deck_id} needs a default loadout choice"
            raise LoadoutChoiceNeededError(msg)
        unused = decklist.side_equipment + Counter(derived.spares)
        main = Counter(
            {k: n for k, n in decklist.main.items() if k not in new.tags.core}
        )
        sides = {
            _Side.ADD: decklist.side_cards,
            _Side.CUT: main,
            _Side.WEAR: unused,
            _Side.UNWEAR: Counter(derived.loadout.items),
        }
        return cls(new, cards, derived, sides)

    def candidates(
        self, rule: Rule, broken: CardKey, side: _Side, count: int
    ) -> list[CardKey]:
        """Return the cards that can take over ``count`` copies, best first."""
        named = {line.key for line in rule.lines}
        pool = self.sides[side]
        found = [
            key
            for key in pool
            if key not in named
            and pool[key] >= count
            and not legality_flags(self.cards.get(key), self.new.format)
            and self._fits(rule, broken, key, side)
        ]
        return sorted(found, key=lambda key: self._rank(broken, key))

    def _fits(self, rule: Rule, broken: CardKey, key: CardKey, side: _Side) -> bool:
        """Whether ``key`` can stand where ``broken`` does in a swap."""
        if side in _DECK_SIDES:
            return True
        card = self.cards.get(key)
        for line in rule.lines:
            if side is _Side.WEAR and line.key == broken:
                partner = line.replaces
            elif side is _Side.UNWEAR and line.replaces == broken:
                partner = line.key
            else:
                continue
            if partner is None or partner not in self.cards:
                return False
            other = self.cards.get(partner)
            if not (
                can_replace(card, other)
                if side is _Side.WEAR
                else can_replace(other, card)
            ):
                return False
        return True

    def applies(self, rule: Rule, targets: Collection[CardKey]) -> bool:
        """Whether ``rule`` gets every copy of ``targets`` it asks for.

        Its lines run on the new default configuration. Of the deck lines only
        the card lines of ``targets`` run, and only the equipment swaps that
        name one; tag lines are left out. A rule whose equipment lines no longer
        pair up never applies, so no fix is offered that could store one.
        """
        if pair_problems(rule, self.cards):
            return False
        decklist = self.new.decklist
        tags = sync_tags(self.new.tags, decklist, self.cards)
        ctx = ActionContext(
            decklist, self.cards, tags, "fix", rule.id, protected_cuts=tags.core
        )
        config = default_config(decklist, self.derived)
        parts = split_lines(rule, self.cards)
        deck = [line for line in parts.deck if line.key in targets]
        if deck:
            config = _run(config, lambda c: apply_deck_lines(c, deck, ctx))
            if _failed(config):
                return False
            config = Configuration(config.match_deck, config.loadout)
        for swap in parts.swaps:
            keys = {swap.key, *(line.key for line in swap.added)}
            if not keys & set(targets):
                continue
            if swap.problem(self.cards) is not None:
                return False
            config = _run(config, lambda c, s=swap: apply_swap(c, s, ctx))
            if _failed(config):
                return False
            config = Configuration(config.match_deck, config.loadout)
        return True

    def _rank(
        self, broken: CardKey, key: CardKey
    ) -> tuple[int, int, bool, bool, CardKey]:
        roles = self.new.tags.role_tags(broken) & self.new.tags.role_tags(key)
        shared = inferred_tags(self.cards.get(broken)) & inferred_tags(
            self.cards.get(key)
        )
        keywords = {  # a numbered keyword and its bare form count once
            _NUMBER.sub("", tag) for tag in shared if tag.startswith(f"{KEYWORD}:")
        }
        same_type = any(tag.startswith(f"{TYPE}:") for tag in shared)
        return (
            -len(roles),
            -len(keywords),
            key.pitch != broken.pitch,
            not same_type,
            key,
        )


def _run(
    config: Configuration, apply: Callable[[Configuration], Configuration]
) -> Configuration:
    return apply(Configuration(config.match_deck, config.loadout))


def _failed(config: Configuration) -> bool:
    return any(flag.code == NOT_FULLY_APPLIED for flag in config.flags)


def _balanced(lines: Iterable[Line]) -> tuple[Line, ...]:
    """Return ``lines`` with every swap's removed count matching its adds.

    Adds shrink, last first, to fit the count of the line they replace; a
    removed line then takes the sum of what is left (so it shrinks when its
    adds were short), and a swap left with nothing added goes.
    """
    lines = list(lines)
    swapped = {line.replaces for line in lines if line.replaces is not None}
    room = {line.key: line.count for line in lines if line.key in swapped}
    placed: Counter[CardKey] = Counter()
    result: list[Line] = []
    for line in lines:
        target = line.replaces
        if target is None:
            if line.key not in swapped:
                result.append(line)
            continue
        kept = min(line.count, room[target])
        room[target] -= kept
        placed[target] += kept
        if kept and line.key is not None:
            result.append(Line.card(Side.ADD, line.key, kept, target))
    result.extend(Line.card(Side.REMOVE, key, n) for key, n in placed.items() if n)
    return tuple(result)


def _one_to_one(lines: list[Line], cards: CardDatabase) -> bool:
    """Whether the deck lines are one removed and one added card, nothing else."""
    deck = [
        line
        for line in lines
        if line.key is None or _side_of(line, cards) in _DECK_SIDES
    ]
    sides = sorted(line.side for line in deck if line.key is not None)
    return all(line.key is not None for line in deck) and sides == [
        Side.ADD,
        Side.REMOVE,
    ]


def _is_other_deck_card(line: Line, key: CardKey, cards: CardDatabase) -> bool:
    """Whether ``line`` is a deck card line of a card other than ``key``."""
    return (
        line.key is not None
        and line.key != key
        and _side_of(line, cards) in _DECK_SIDES
    )


def _shortened(
    rule: Rule,
    key: CardKey,
    available: int,
    filler: CardKey | None,
    cards: CardDatabase,
) -> tuple[Line, ...]:
    """Return ``rule``'s lines with ``key`` lowered to ``available``.

    The copies taken away go to ``filler``, a line of its own on the same side
    (replacing the same item); without one they are dropped, and in a rule of one
    removed and one added deck card the other side shrinks with them. An
    equipment swap is then balanced again.
    """
    lines: list[Line] = []
    gap = 0
    for line in rule.lines:
        if line.key != key or line.count <= available:
            lines.append(line)
            continue
        gap = line.count - available
        lines.append(Line.card(line.side, key, available, line.replaces))
        if filler is not None:
            lines.append(Line.card(line.side, filler, gap, line.replaces))
    if filler is None and gap and _one_to_one(lines, cards):
        # Only the other deck card shrinks; tag lines and equipment swaps stay.
        shrunk: list[Line] = []
        for line in lines:
            if line.key is None or not _is_other_deck_card(line, key, cards):
                shrunk.append(line)
            elif line.count > gap:
                shrunk.append(Line.card(line.side, line.key, line.count - gap))
        lines = shrunk
    return _balanced(lines)


def _replacements(
    rule: Rule, key: CardKey, side: _Side, count: int, pools: _Pools
) -> list[Fix]:
    fixes: list[Fix] = []
    for other in pools.candidates(rule, key, side, count):
        fixed = rule.replace(lines=_replaced(rule, key, other))
        if pools.applies(fixed, {other}):
            fixes.append(Fix(FixKind.REPLACE, fixed, other))
        if len(fixes) == MAX_REPLACEMENTS:
            break
    return fixes


def _short_fixes(
    rule: Rule, key: CardKey, side: _Side, available: int, pools: _Pools
) -> list[Fix]:
    fixes: list[Fix] = []
    clamped = rule.replace(lines=_shortened(rule, key, available, None, pools.cards))
    if pools.applies(clamped, {key}):
        fixes.append(Fix(FixKind.CLAMP, clamped))
    if side is _Side.UNWEAR:
        return fixes
    asked = _asks(rule, pools.cards)[key][1]
    for other in pools.candidates(rule, key, side, asked - available):
        filled = rule.replace(
            lines=_shortened(rule, key, available, other, pools.cards)
        )
        if pools.applies(filled, {key, other}):
            fixes.append(Fix(FixKind.FILL, filled, other))
            break
    return fixes


def _plans(rule: Rule, new: DeckInputs, cards: CardDatabase) -> tuple[PlanKey, ...]:
    found = []
    for matchup in new.matchups:
        if parse_target(matchup.hero.name) is None and matchup.hero not in cards:
            continue
        general, specific = applicable_rules(new.rules, matchup, new.tags, cards)
        if rule in general or rule in specific:
            found.append(matchup.key)
    return tuple(found)


def _breaks(old: DeckInputs, new: DeckInputs, cards: CardDatabase) -> list[RuleBreak]:
    pools: _Pools | None = None
    found: list[RuleBreak] = []
    for rule in sorted(new.rules, key=rule_order):
        for key, (side, asked) in sorted(_asks(rule, cards).items()):
            kind = _problem(new, key, asked, cards)
            if kind is None or _problem(old, key, asked, cards) is not None:
                continue
            pools = pools or _Pools.of(new, cards)
            available = new.decklist.total_copies(key)
            if kind is BreakKind.SHORT:
                fixes = _short_fixes(rule, key, side, available, pools)
            else:
                fixes = _replacements(rule, key, side, asked, pools)
            fixes.append(Fix(FixKind.DROP, None))
            plans = _plans(rule, new, cards)
            found.append(
                RuleBreak(rule, key, kind, asked, available, plans, tuple(fixes))
            )
    return found


def _missing(
    needed: Counter[CardKey], new: DeckInputs, cards: CardDatabase
) -> set[CardKey]:
    """Return the cards of ``needed`` that the new decklist can't give."""
    return {
        key
        for key, count in needed.items()
        if count > new.decklist.total_copies(key)
        or legality_flags(cards.get(key), new.format)
    }


def _follow_only(
    new: DeckInputs, analysis: ReviewAnalysis, cards: CardDatabase
) -> frozenset[tuple[PlanKey, Cause]]:
    missing: dict[PlanKey, set[CardKey]] = {}
    for change in analysis.reviewed:
        config = change.before.resolved.config
        needed = config.match_deck + Counter(config.loadout.items)
        missing[change.before.matchup.key] = _missing(needed, new, cards)
    return frozenset(
        (change.before.matchup.key, effect.cause)
        for effect in analysis.causes
        for change in effect.matchups
        if any(
            delta.key in missing[change.before.matchup.key]
            for delta in effect.cause.deltas
        )
        or _unwritable(change, cards)
    )


def _unwritable(change: MatchupChange, cards: CardDatabase) -> bool:
    """Whether the matchup's loadout difference can't be written as swaps."""
    before = change.before.resolved.config.loadout
    after = change.after.resolved.config.loadout
    return bool(pair_loadouts(before, after, cards).unpaired)


def find_breaks(
    old: DeckInputs, new: DeckInputs, analysis: ReviewAnalysis, cards: CardDatabase
) -> BreakReport:
    """Return the rules the sync breaks and where Ignore isn't offered.

    ``analysis`` is ``analyze(old, new, cards, ...)``'s result.

    Raises:
        LoadoutChoiceNeededError: the new default loadout needs a choice.
        UnknownCardError: a decklist card is missing from ``cards``.

    """
    return BreakReport(
        tuple(_breaks(old, new, cards)), _follow_only(new, analysis, cards)
    )
