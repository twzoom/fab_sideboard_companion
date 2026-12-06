"""Rules a sync breaks, their fixes, and where Preserve isn't offered.

Pure functions over the inputs of ``changes.causes.analyze`` (spec "Change
handling"). ``find_breaks`` returns a ``BreakReport``.

**Breaks.** A card a rule names has a problem in a state when it is gone from
the decklist (``CUT``), not legal or banned in the state's format
(``ILLEGAL``), or the rule asks for more copies than the decklist holds in all
zones together (``SHORT``: a move between zones never breaks a rule). Deck
actions consume copies, so their asks add up per side (cut or add); loadout
actions state a result, so their largest ask counts. Tag swaps name no card.
A rule and card are listed only when ``new`` has a problem and ``old`` had
none: a rule that was already broken is not listed, even when it gets worse.
A break needs no reviewed matchup, and never opens a review by itself.

**Fixes** (at most three, in this order): ``CUT``/``ILLEGAL``: the two best
replacements, then ``DROP``. ``SHORT``: ``CLAMP`` (ask for what is left; a
swap whose other side is one card shrinks that by the same count), ``FILL``
(keep what is left and take the rest from the best candidate), ``DROP``.

A candidate is legal, not named by the rule, and holds every copy it takes
over in its side's pool: cards brought in from the sideboard, cards cut from
the main deck (never ``core`` ones); zone and wear changes from the sideboard
equipment and the default loadout's spares, removals from the worn modular
items, hands changes from all equipment. Candidates rank by shared role tags,
then shared keyword tags, same pitch, a shared card type, then card key.

A fix is offered only if the rule's actions then apply to the new default
configuration without a shortfall of the card it clamps to or brings in (other
broken cards of the rule don't count; they have their own breaks). So a
``CLAMP`` to the decklist's copies is left out when the side that needs them
holds fewer, and only ``DROP`` may remain.

Each fix changes the broken rule for one card. Apply one fix at a time: rerun
``analyze`` and ``find_breaks`` with the new rule in both states before
applying another fix of the same rule.
"""

import re
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, assert_never

from fab_sideboard_companion.domain.enums import Choice, FixKind
from fab_sideboard_companion.domain.loadout import (
    Loadout,
    NeedsChoice,
    derive_default,
    is_zoneless_modular,
    validate,
)
from fab_sideboard_companion.domain.rules import (
    AddCut,
    ConcreteSwap,
    HandsChange,
    ModularChange,
    TagSwap,
    ZoneChange,
    rule_order,
)
from fab_sideboard_companion.domain.tags import KEYWORD, TYPE
from fab_sideboard_companion.domain.targets import parse_target
from fab_sideboard_companion.engine.actions import (
    NOT_FULLY_APPLIED,
    apply_add_cut,
    apply_concrete_swap,
    apply_tag_swap,
)
from fab_sideboard_companion.engine.config import (
    ActionContext,
    Configuration,
    default_config,
)
from fab_sideboard_companion.engine.deck_resolution import (
    LoadoutChoiceNeededError,
    sync_tags,
)
from fab_sideboard_companion.engine.loadout_actions import (
    apply_hands_change,
    apply_modular_change,
    apply_zone_change,
)
from fab_sideboard_companion.engine.matching import applicable_rules
from fab_sideboard_companion.engine.tags import inferred_tags
from fab_sideboard_companion.formats.validate import legality_flags

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.changes.causes import Cause, ReviewAnalysis
    from fab_sideboard_companion.domain.cards import Card, CardKey
    from fab_sideboard_companion.domain.loadout import DerivedLoadout
    from fab_sideboard_companion.domain.matchup import PlanKey
    from fab_sideboard_companion.domain.rules import Action, Rule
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
    """The breaks of a sync and the causes that are Follow only per matchup.

    ``breaks`` are in rule order, then by card. ``follow_only`` holds
    ``(plan, cause)``: the matchup's old result needs the cause's card (more
    copies than the new decklist holds, or one now illegal), so Preserve isn't
    offered for that cause there.
    """

    breaks: tuple[RuleBreak, ...]
    follow_only: frozenset[tuple[PlanKey, Cause]]

    def choices_for(self, cause: Cause, plan: PlanKey) -> tuple[Choice, ...]:
        """Return the choices ``cause`` offers for the matchup ``plan``.

        Ask here, not ``Cause.choices``: Follow only is per matchup and cause.
        """
        if (plan, cause) in self.follow_only:
            return (Choice.FOLLOW,)
        return cause.choices


class _Side(StrEnum):
    """How an action uses a card; each side has its own candidate pool."""

    ADD = "add"
    CUT = "cut"
    ZONE = "zone"
    HANDS = "hands"
    WEAR = "wear"
    REMOVE = "remove"


_DECK_SIDES = frozenset({_Side.ADD, _Side.CUT})


def _named(action: Action) -> list[tuple[CardKey, _Side, int]]:
    """Return the cards ``action`` names, with side and copies."""
    match action:
        case ConcreteSwap():
            return [(e.key, _Side.CUT, e.count) for e in action.outs] + [
                (e.key, _Side.ADD, e.count) for e in action.ins
            ]
        case AddCut():
            side = _Side.ADD if action.delta > 0 else _Side.CUT
            return [(action.key, side, abs(action.delta))]
        case ZoneChange():
            return [] if action.item is None else [(action.item, _Side.ZONE, 1)]
        case HandsChange():
            counts = Counter(action.items)
            return [(key, _Side.HANDS, n) for key, n in counts.items()]
        case ModularChange():
            side = _Side.WEAR if action.wear else _Side.REMOVE
            return [(action.item, side, action.count)]
        case TagSwap():
            return []
        case _:
            assert_never(action)


def _asks(rule: Rule) -> dict[CardKey, dict[_Side, int]]:
    """Return the copies ``rule`` asks of each card per side."""
    asks: dict[CardKey, dict[_Side, int]] = {}
    for action in rule.actions:
        for key, side, count in _named(action):
            sides = asks.setdefault(key, {})
            held = sides.get(side, 0)
            deck = side in _DECK_SIDES
            sides[side] = held + count if deck else max(held, count)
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
            _Side.ZONE: unused,
            _Side.HANDS: decklist.default_loadout + decklist.side_equipment,
            _Side.WEAR: unused,
            _Side.REMOVE: Counter(derived.loadout.modular),
        }
        return cls(new, cards, derived, sides)

    def candidates(
        self, rule: Rule, broken: CardKey, needs: Mapping[_Side, int]
    ) -> list[CardKey]:
        """Return the cards that can take over ``needs``, best first."""
        named = _asks(rule).keys()
        found = [
            key
            for key in self.sides[next(iter(needs))]
            if key not in named
            and all(self.sides[side][key] >= n for side, n in needs.items())
            and not legality_flags(self.cards.get(key), self.new.format)
            and self._fits(rule, broken, key, needs)
        ]
        return sorted(found, key=lambda key: self._rank(broken, key))

    def _fits(
        self, rule: Rule, broken: CardKey, key: CardKey, needs: Mapping[_Side, int]
    ) -> bool:
        """Whether ``key`` can stand where ``broken`` does in the loadout."""
        if needs.keys() <= _DECK_SIDES:
            return True
        old, card = self.cards.get(broken), self.cards.get(key)
        for action in rule.actions:
            match action:
                case ZoneChange(item=item) if item == broken:
                    if card.equip_zone != action.zone:
                        return False
                case HandsChange(items=items) if broken in items:
                    if card.hand_use != old.hand_use:
                        return False
                    hands = tuple(
                        key if k == broken else k
                        for k in items
                        if k == broken or k in self.cards
                    )
                    hero = self.new.decklist.hero
                    if validate(Loadout(hands=hands), self.cards, hero):
                        return False
                case ModularChange(item=item) if item == broken:
                    if not _is_modular(card):
                        return False
                case _:
                    pass
        return True

    def applies(self, rule: Rule, targets: Collection[CardKey]) -> bool:
        """Whether ``rule`` gets every copy of ``targets`` it asks for.

        Its actions run on the new default configuration. Named deck actions are
        cut down to ``targets``, and a hands change to the items the decklist
        holds; tag swaps run as they are.
        """
        decklist = self.new.decklist
        tags = sync_tags(self.new.tags, decklist, self.cards)
        ctx = ActionContext(
            decklist, self.cards, tags, "fix", rule.id, protected_cuts=tags.core
        )
        config = default_config(decklist, self.derived)
        pool = decklist.default_loadout + decklist.side_equipment
        for action in rule.actions:
            probe = _probe(action, targets, pool)
            if probe is None:
                continue
            unflagged = Configuration(config.match_deck, config.loadout)
            config = _applied(unflagged, probe, ctx)
            if any(key in targets for key, _, _ in _named(probe)) and any(
                flag.code == NOT_FULLY_APPLIED for flag in config.flags
            ):
                return False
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


def _probe(
    action: Action, targets: Collection[CardKey], pool: Counter[CardKey]
) -> Action | None:
    """Return what of ``action`` the check of ``targets`` runs (maybe nothing)."""
    match action:
        case ConcreteSwap():
            outs = {k: n for k, n in action.out_counts.items() if k in targets}
            ins = {k: n for k, n in action.in_counts.items() if k in targets}
            return ConcreteSwap.of(outs, ins) if outs or ins else None
        case AddCut():
            return action if action.key in targets else None
        case HandsChange():
            held = Counter(
                {
                    k: n if k in targets else min(n, pool[k])
                    for k, n in Counter(action.items).items()
                }
            )
            return HandsChange(items=tuple(held.elements()))
        case ZoneChange() | ModularChange() | TagSwap():
            return action
        case _:
            assert_never(action)


def _applied(
    config: Configuration, action: Action, ctx: ActionContext
) -> Configuration:
    match action:
        case ConcreteSwap():
            return apply_concrete_swap(config, action, ctx)
        case AddCut():
            return apply_add_cut(config, action, ctx)
        case ZoneChange():
            return apply_zone_change(config, action, ctx)
        case HandsChange():
            return apply_hands_change(config, action, ctx)
        case ModularChange():
            return apply_modular_change(config, action, ctx)
        case TagSwap():
            return apply_tag_swap(config, action, ctx)
        case _:
            assert_never(action)


def _is_modular(card: Card) -> bool:
    return card.is_equipment and is_zoneless_modular(card)


def _replaced(action: Action, old: CardKey, new: CardKey) -> Action:
    """Return ``action`` naming ``new`` wherever it names ``old``."""

    def swap(key: CardKey) -> CardKey:
        return new if key == old else key

    match action:
        case ConcreteSwap():
            return ConcreteSwap.of(
                {swap(k): n for k, n in action.out_counts.items()},
                {swap(k): n for k, n in action.in_counts.items()},
            )
        case AddCut():
            return AddCut(key=swap(action.key), delta=action.delta)
        case ZoneChange():
            item = None if action.item is None else swap(action.item)
            return ZoneChange(zone=action.zone, item=item)
        case HandsChange():
            return HandsChange(items=tuple(swap(k) for k in action.items))
        case ModularChange():
            return ModularChange(
                item=swap(action.item), wear=action.wear, count=action.count
            )
        case TagSwap():
            return action
        case _:
            assert_never(action)


@dataclass
class _Shortener:
    """Lower a rule's asks of ``key`` to ``available``, action by action.

    Deck sides share a budget, so the last actions lose copies first. The
    copies taken away go to ``filler``; without one they are dropped, and a
    swap's one-card other side shrinks with them.
    """

    key: CardKey
    available: int
    filler: CardKey | None
    left: Counter[_Side]

    def _take(self, side: _Side, count: int) -> tuple[int, int]:
        """Return the copies of ``count`` kept and taken away."""
        if side not in _DECK_SIDES:
            kept = min(count, self.available)
        else:
            kept = min(count, self.left[side])
            self.left[side] -= kept
        return kept, count - kept

    def _side(
        self, counts: dict[CardKey, int], side: _Side
    ) -> tuple[dict[CardKey, int], int]:
        """Return one swap side with ``key`` shortened, and the copies taken."""
        if self.key not in counts:
            return counts, 0
        kept, gap = self._take(side, counts[self.key])
        result = counts | {self.key: kept}
        if gap and self.filler is not None:
            result[self.filler] = gap
        return {k: n for k, n in result.items() if n}, gap

    def _swap(self, action: ConcreteSwap) -> list[Action]:
        outs, out_gap = self._side(action.out_counts, _Side.CUT)
        ins, in_gap = self._side(action.in_counts, _Side.ADD)
        if self.filler is None:
            if out_gap:
                ins = _shrunk(ins, out_gap)
            if in_gap:
                outs = _shrunk(outs, in_gap)
        return [ConcreteSwap.of(outs, ins)] if outs or ins else []

    def _counted(self, action: AddCut | ModularChange) -> list[Action]:
        ((_, side, count),) = _named(action)
        kept, gap = self._take(side, count)
        parts = [(self.key, kept)]
        if self.filler is not None:
            parts.append((self.filler, gap))
        if isinstance(action, ModularChange):
            return [
                ModularChange(item=k, wear=action.wear, count=n) for k, n in parts if n
            ]
        sign = 1 if action.delta > 0 else -1
        return [AddCut(key=k, delta=sign * n) for k, n in parts if n]

    def shorten(self, action: Action) -> list[Action]:
        """Return what replaces ``action`` (maybe nothing)."""
        if self.key not in {key for key, _, _ in _named(action)}:
            return [action]
        match action:
            case ConcreteSwap():
                return self._swap(action)
            case AddCut() | ModularChange():
                return self._counted(action)
            case HandsChange():
                items = Counter(action.items)
                kept, gap = self._take(_Side.HANDS, items[self.key])
                items[self.key] = kept
                if self.filler is not None:
                    items[self.filler] += gap
                return [HandsChange(items=tuple(items.elements()))]
            case ZoneChange() | TagSwap():
                return [action]  # one copy or no named card: never short
            case _:
                assert_never(action)


def _shrunk(side: dict[CardKey, int], gap: int) -> dict[CardKey, int]:
    """Return a one-card swap side lowered by ``gap``; others stay as they are."""
    if len(side) != 1:
        return side
    ((key, count),) = side.items()
    return {key: count - gap} if count > gap else {}


def _shortened(
    rule: Rule, key: CardKey, available: int, filler: CardKey | None
) -> Rule:
    left = Counter(dict.fromkeys(_DECK_SIDES, available))
    shortener = _Shortener(key, available, filler, left)
    actions = tuple(new for a in rule.actions for new in shortener.shorten(a))
    return rule.replace(actions=actions)


def _replacements(rule: Rule, key: CardKey, pools: _Pools) -> list[Fix]:
    fixes: list[Fix] = []
    for other in pools.candidates(rule, key, _asks(rule)[key]):
        actions = tuple(_replaced(a, key, other) for a in rule.actions)
        fixed = rule.replace(actions=actions)
        if pools.applies(fixed, {other}):
            fixes.append(Fix(FixKind.REPLACE, fixed, other))
        if len(fixes) == MAX_REPLACEMENTS:
            break
    return fixes


def _short_fixes(rule: Rule, key: CardKey, available: int, pools: _Pools) -> list[Fix]:
    fixes: list[Fix] = []
    clamped = _shortened(rule, key, available, None)
    if pools.applies(clamped, {key}):
        fixes.append(Fix(FixKind.CLAMP, clamped))
    gaps = {
        side: asked - available
        for side, asked in _asks(rule)[key].items()
        if asked > available
    }
    for other in pools.candidates(rule, key, gaps):
        filled = _shortened(rule, key, available, other)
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
        for key, sides in sorted(_asks(rule).items()):
            asked = max(sides.values())
            kind = _problem(new, key, asked, cards)
            if kind is None or _problem(old, key, asked, cards) is not None:
                continue
            pools = pools or _Pools.of(new, cards)
            available = new.decklist.total_copies(key)
            if kind is BreakKind.SHORT:
                fixes = _short_fixes(rule, key, available, pools)
            else:
                fixes = _replacements(rule, key, pools)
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
    )


def find_breaks(
    old: DeckInputs, new: DeckInputs, analysis: ReviewAnalysis, cards: CardDatabase
) -> BreakReport:
    """Return the rules the sync breaks and where Preserve isn't offered.

    ``analysis`` is ``analyze(old, new, cards, ...)``'s result.

    Raises:
        LoadoutChoiceNeededError: the new default loadout needs a choice.
        UnknownCardError: a decklist card is missing from ``cards``.

    """
    return BreakReport(
        tuple(_breaks(old, new, cards)), _follow_only(new, analysis, cards)
    )
