"""The resolution pass: apply a matchup's rules to a starting configuration.

``resolve`` follows the spec's "Resolution order" (steps 1 to 4; step 5, the
validation, is ``engine.validate``, joined with the stacking warnings by
``resolve_matchup``). The caller supplies the default configuration; the
pass then runs the matchup's enabled general rules that match its hero by
priority (ties by id), then its enabled hero-specific rules by priority. A
rule's lines apply in two parts: its deck lines together
(``engine.actions.apply_deck_lines``), then its equipment swaps
(``engine.loadout_actions.apply_swaps``). Both check before they apply, so
nothing is undone later. The result is deterministic.

**Protection** (``engine.matching.protected_set``, built from the hero rules
and the ``core`` lock): a general rule whose deck lines remove a protected card
or add a protected card has all its deck lines skipped, with one Info
``PROTECTED_SKIP`` flag naming the rule. A general equipment swap that touches
a protected zone, the hands or a protected modular item (the removed item or
an added one) is skipped as a pair with its own flag; the rule's other parts
still run. General tag lines are not checked: their pickers leave protected
cards alone. A hero rule that removes a ``core`` card has its deck lines
skipped whole with a Warning ``CORE_CUT_SKIPPED`` flag (adding copies is
allowed, and a hero tag line never picks a core card to cut).

``resolve_traced`` also records an ``AppliedRule`` per rule at least one of whose
parts ran (its touched cards and tags), which ``engine.stacking`` turns into
stacking warnings; ``resolve_phases`` and ``resolve`` are wrappers over it.
``resolve(start, ResolveInputs(...))`` bundles the deck, card data, tags, rules
and matchup (a plain argument list would be too long for the lint rules).

Flag conditions hold the rule id and the protected items, never a line's
index, so reordering a rule's lines keeps an acknowledgment.
"""

from collections import Counter
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import FlagLevel
from fab_sideboard_companion.domain.flags import Flag
from fab_sideboard_companion.domain.rule_pairs import ItemKind, item_kind, split_lines
from fab_sideboard_companion.domain.rules import Side, TagTarget
from fab_sideboard_companion.engine.actions import apply_deck_lines
from fab_sideboard_companion.engine.config import ActionContext
from fab_sideboard_companion.engine.loadout_actions import apply_swaps, refuse
from fab_sideboard_companion.engine.matching import (
    ProtectedSet,
    applicable_rules,
    protected_set,
    rule_label,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.matchup import Matchup
    from fab_sideboard_companion.domain.rule_pairs import Swap
    from fab_sideboard_companion.domain.rules import Line, Rule
    from fab_sideboard_companion.domain.tags import DeckTags
    from fab_sideboard_companion.engine.config import Configuration

PROTECTED_SKIP = "resolve.protected_skip"
"""Info code: a general rule part was skipped because it touches a protected item."""

CORE_CUT_SKIPPED = "resolve.core_cut_skipped"
"""Warning code: a hero rule's cut of a core card was skipped."""

CORE_REASON = "core cards are never cut"

type _Item = CardKey | str
"""A protected item in a flag: a card key, a zone value or ``"hands"``."""

type _Found = tuple[list[_Item], str]
"""The protected items that skip a part of a rule, and why (none: apply it)."""


@dataclass(frozen=True, slots=True)
class _Guard:
    """What stops parts of a rule: items that skip the deck lines or a swap."""

    deck: Callable[[Iterable[Line]], _Found]
    swap: Callable[[Swap], _Found]
    skip: tuple[FlagLevel, str]


def _removed_keys(lines: Iterable[Line]) -> set[CardKey]:
    return {
        line.key for line in lines if line.side is Side.REMOVE and line.key is not None
    }


def _added_keys(lines: Iterable[Line]) -> set[CardKey]:
    return {
        line.key for line in lines if line.side is Side.ADD and line.key is not None
    }


def _general_deck_items(
    lines: Iterable[Line], protected: ProtectedSet, core: frozenset[CardKey]
) -> _Found:
    """Return the protected cards the deck ``lines`` name, and the reason."""
    lines = tuple(lines)
    cut_cards = _removed_keys(lines) & protected.cuts
    items = cut_cards | (_added_keys(lines) & protected.adds)
    # Only the core lock protects it when every item is a cut core card.
    core_only = items == cut_cards and cut_cards <= core
    why = CORE_REASON if core_only else "protected by a hero rule"
    return sorted(items, key=str), why


def _swap_items(
    swap: Swap, protected: ProtectedSet, cards: CardDatabase
) -> tuple[list[_Item], str]:
    """Return the protected zone, hands or modular items a swap touches."""
    items: set[_Item] = set()
    keys = [swap.key] + [line.key for line in swap.added if line.key is not None]
    for key in keys:
        card = cards.get(key)
        kind = item_kind(card)
        if kind is ItemKind.ZONE and card.equip_zone in protected.zones:
            items.add(card.equip_zone.value if card.equip_zone else "")
        elif kind in {ItemKind.HAND, ItemKind.WEAPON} and protected.hands:
            items.add("hands")
        elif kind is ItemKind.MODULAR and key in protected.modular:
            items.add(key)
    return sorted(items, key=str), "protected by a hero rule"


@dataclass(frozen=True, slots=True)
class AppliedRule:
    """A rule at least one of whose parts ran, and what it touched.

    ``cards``: the cards its applied lines name plus every card whose
    match-deck count or loadout presence they changed. ``tags``: the tags of
    its applied tag lines, exactly as typed. Zones and the hands
    are not touched items. ``before`` and ``after`` are the configuration
    around the rule's lines (what the rule did is their difference).
    """

    rule_id: str
    label: str
    cards: frozenset[CardKey]
    tags: frozenset[str]
    before: Configuration = field(compare=False)
    after: Configuration = field(compare=False)


@dataclass(frozen=True, slots=True)
class TracedResolution:
    """The result of ``resolve_traced``: both phases and the applied rules."""

    after_general: Configuration
    config: Configuration
    applied: tuple[AppliedRule, ...]


@dataclass(frozen=True, slots=True)
class ResolveInputs:
    """Everything ``resolve`` reads besides the starting configuration."""

    decklist: DeckList
    cards: CardDatabase
    tags: DeckTags
    rules: tuple[Rule, ...]
    matchup: Matchup

    def __post_init__(self) -> None:
        """Freeze ``rules`` so a one-shot iterator can be resolved twice."""
        object.__setattr__(self, "rules", tuple(self.rules))


def _changed_cards(before: Configuration, after: Configuration) -> frozenset[CardKey]:
    """Return the cards whose match-deck count or loadout presence differ."""
    deck = before.match_deck
    deck.subtract(after.match_deck)
    kit = Counter(before.loadout.items)
    kit.subtract(Counter(after.loadout.items))
    return frozenset(k for counts in (deck, kit) for k, n in counts.items() if n)


@dataclass(slots=True)
class _Run:
    """The state of one rule's pass."""

    config: Configuration
    ctx: ActionContext
    label: str
    skip: tuple[FlagLevel, str]
    cards: set[CardKey] = field(default_factory=set)
    tags: set[str] = field(default_factory=set)
    ran: bool = False

    def skipped(self, items: list[_Item], why: str) -> None:
        """Add the skip flag for the part that was held back."""
        level, code = self.skip
        flag = Flag.create(
            level,
            code,
            f"{self.label} skipped: {why}: {', '.join(map(str, items))}",
            self.label,
            condition={"rule": self.ctx.rule_id, "items": items},
        )
        self.config = self.config.with_flags([flag])

    def run(self, after: Configuration, lines: Iterable[Line]) -> None:
        """Record that a part ran and took the configuration to ``after``."""
        for line in lines:
            if line.key is not None:
                self.cards.add(line.key)
            if isinstance(line.target, TagTarget):
                self.tags.add(line.target.tag)
        self.cards |= _changed_cards(self.config, after)
        self.config = after
        self.ran = True


def _apply_rule(
    config: Configuration, rule: Rule, ctx: ActionContext, guard: _Guard
) -> tuple[Configuration, AppliedRule | None]:
    label = rule_label(rule, ctx.tags.role_tag_names)
    ctx = replace(ctx, source=label, rule_id=rule.id)
    parts = split_lines(rule, ctx.cards)
    state = _Run(config, ctx, label, guard.skip)
    items, why = guard.deck(parts.deck)
    if items:
        state.skipped(items, why)
    elif parts.deck:
        state.run(apply_deck_lines(state.config, parts.deck, ctx), parts.deck)
    ready: list[Swap] = []
    for swap in parts.swaps:
        items, why = guard.swap(swap)
        problem = swap.problem(ctx.cards)
        if items:
            state.skipped(items, why)
        elif problem is not None:
            state.config = refuse(state.config, ctx, swap.key, problem)
            state.ran = True
        else:
            ready.append(swap)
    if ready:
        lines = [line for swap in ready for line in (swap.removed, *swap.added)]
        state.run(apply_swaps(state.config, ready, ctx), lines)
    for line in parts.stray:
        if line.key is not None:
            reason = f"{line.key} replaces nothing the rule removes"
            state.config = refuse(state.config, ctx, line.key, reason)
            state.ran = True
    if not state.ran:
        return state.config, None
    record = AppliedRule(
        rule.id,
        label,
        frozenset(state.cards),
        frozenset(state.tags),
        config,
        state.config,
    )
    return state.config, record


def resolve_traced(start: Configuration, inputs: ResolveInputs) -> TracedResolution:
    """Resolve the matchup and record what each applied rule touched.

    ``start`` is the default configuration. Rules not enabled or not applying
    to the matchup's hero are ignored (``engine.matching.applicable_rules``).
    ``applied`` lists the rules in application order (general phase first).
    """
    tags = inputs.tags
    cards = inputs.cards
    general, hero = applicable_rules(inputs.rules, inputs.matchup, tags, cards)
    protected = protected_set(hero, tags, cards)
    base = ActionContext(inputs.decklist, cards, tags, "", "")
    general_ctx = replace(
        base, protected_cuts=protected.cuts, protected_adds=protected.adds
    )
    hero_ctx = replace(base, protected_cuts=tags.core)
    general_guard = _Guard(
        lambda lines: _general_deck_items(lines, protected, tags.core),
        lambda swap: _swap_items(swap, protected, cards),
        (FlagLevel.INFO, PROTECTED_SKIP),
    )
    hero_guard = _Guard(
        lambda lines: (sorted(_removed_keys(lines) & tags.core), CORE_REASON),
        lambda _swap: ([], CORE_REASON),
        (FlagLevel.WARNING, CORE_CUT_SKIPPED),
    )

    config = start
    applied: list[AppliedRule] = []
    for rule in general:
        config, record = _apply_rule(config, rule, general_ctx, general_guard)
        if record is not None:
            applied.append(record)
    after_general = config
    for rule in hero:
        config, record = _apply_rule(config, rule, hero_ctx, hero_guard)
        if record is not None:
            applied.append(record)
    return TracedResolution(after_general, config, tuple(applied))


def resolve_phases(
    start: Configuration, inputs: ResolveInputs
) -> tuple[Configuration, Configuration]:
    """Resolve the matchup; return the state after the general phase and the last."""
    traced = resolve_traced(start, inputs)
    return traced.after_general, traced.config


def resolve(start: Configuration, inputs: ResolveInputs) -> Configuration:
    """Return ``start`` with the matchup's rules applied (``resolve_phases``' last)."""
    return resolve_phases(start, inputs)[1]
