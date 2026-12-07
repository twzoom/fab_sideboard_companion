"""The resolution pass: apply a matchup's rules to a starting configuration.

``resolve`` follows the spec's "Resolution order" (steps 1 to 4; step 5, the
validation, is ``engine.validate``, joined with the stacking warnings by
``resolve_matchup``). The caller supplies the default configuration; the
pass then runs the matchup's enabled general rules that match its hero by
priority (ties by id), then its enabled hero-specific rules by priority. Each rule's
actions run in order through their action functions, which check an action
before applying it, so nothing is undone later. The result is deterministic.

**Protection** (``engine.matching.protected_set``, built from the hero rules
and the ``core`` lock): a general action that touches a protected item is
skipped whole, with one Info ``PROTECTED_SKIP`` flag naming the rule; the
rule's other actions still run. What an action touches: swap outs and negative
add/cuts (cuts), swap ins and positive add/cuts (adds), a zone change's zone,
a hands change (the hands), a modular change's item. General tag swaps are not
skipped: their pickers leave protected cards alone. A hero concrete swap or
add/cut that cuts a ``core`` card is skipped whole with a Warning
``CORE_CUT_SKIPPED`` flag (adding copies is allowed, and a hero tag swap never
picks a core card to cut).

``resolve_traced`` also records an ``AppliedRule`` per rule at least one of whose
actions ran (its touched cards and tags, in application order), which
``engine.stacking`` turns into stacking warnings; ``resolve_phases`` and
``resolve`` are wrappers over it. ``resolve(start, ResolveInputs(...))`` bundles
the deck, card data, tags, rules and matchup (a plain argument list would be too
long for the lint rules).

Flag conditions hold the rule id and the protected items, never an action's
index, so reordering a rule's actions keeps an acknowledgment.
"""

from collections import Counter
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, assert_never

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import FlagLevel
from fab_sideboard_companion.domain.flags import Flag
from fab_sideboard_companion.domain.rules import (
    AddCut,
    ConcreteSwap,
    HandsChange,
    ModularChange,
    TagSwap,
    ZoneChange,
)
from fab_sideboard_companion.engine.actions import (
    apply_add_cut,
    apply_concrete_swap,
    apply_tag_swap,
)
from fab_sideboard_companion.engine.config import ActionContext
from fab_sideboard_companion.engine.loadout_actions import (
    apply_hands_change,
    apply_modular_change,
    apply_zone_change,
)
from fab_sideboard_companion.engine.matching import (
    ProtectedSet,
    applicable_rules,
    protected_set,
    rule_label,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.enums import EquipZone
    from fab_sideboard_companion.domain.matchup import Matchup
    from fab_sideboard_companion.domain.rules import Action, Rule
    from fab_sideboard_companion.domain.tags import DeckTags
    from fab_sideboard_companion.engine.config import Configuration

PROTECTED_SKIP = "resolve.protected_skip"
"""Info code: a general action was skipped because it touches a protected item."""

CORE_CUT_SKIPPED = "resolve.core_cut_skipped"
"""Warning code: a hero concrete cut of a core card was skipped."""


@dataclass(frozen=True, slots=True)
class _Step:
    """What an action touches and how to apply it."""

    run: Callable[[Configuration, ActionContext], Configuration]
    cuts: frozenset[CardKey] = frozenset()
    adds: frozenset[CardKey] = frozenset()
    zone: EquipZone | None = None
    hands: bool = False
    modular: CardKey | None = None
    named: frozenset[CardKey] = frozenset()
    tags: frozenset[str] = frozenset()


def _step(action: Action) -> _Step:
    """Return the touched items and the apply call of ``action`` (one dispatch)."""
    match action:
        case ConcreteSwap():
            return _Step(
                lambda c, x: apply_concrete_swap(c, action, x),
                cuts=frozenset(action.out_counts),
                adds=frozenset(action.in_counts),
                named=frozenset(action.out_counts) | frozenset(action.in_counts),
            )
        case AddCut():
            key = frozenset({action.key})
            return _Step(
                lambda c, x: apply_add_cut(c, action, x),
                cuts=key if action.delta < 0 else frozenset(),
                adds=key if action.delta > 0 else frozenset(),
                named=key,
            )
        case TagSwap():
            return _Step(
                lambda c, x: apply_tag_swap(c, action, x),
                tags=frozenset({action.cut_tag, action.add_tag}),
            )
        case ZoneChange():
            return _Step(
                lambda c, x: apply_zone_change(c, action, x),
                zone=action.zone,
                named=frozenset() if action.item is None else frozenset({action.item}),
            )
        case HandsChange():
            return _Step(
                lambda c, x: apply_hands_change(c, action, x),
                hands=True,
                named=frozenset(action.items),
            )
        case ModularChange():
            return _Step(
                lambda c, x: apply_modular_change(c, action, x),
                modular=action.item,
                named=frozenset({action.item}),
            )
        case _:
            assert_never(action)


type _Item = CardKey | str
"""A protected item in a flag: a card key, a zone value or ``"hands"``."""

type _Check = Callable[[_Step], tuple[list[_Item], str]]
"""Return the items that make a step skip and why (no items: apply it)."""


def _protected_items(
    step: _Step, protected: ProtectedSet, core: frozenset[CardKey]
) -> tuple[list[_Item], str]:
    """Return what ``step`` touches that ``protected`` covers, and the reason."""
    cut_cards = step.cuts & protected.cuts
    items: list[_Item] = list(cut_cards | (step.adds & protected.adds))
    if step.zone is not None and step.zone in protected.zones:
        items.append(step.zone.value)
    if step.hands and protected.hands:
        items.append("hands")
    if step.modular is not None and step.modular in protected.modular:
        items.append(step.modular)
    # Only the core lock protects it when every item is a cut core card.
    core_only = set(items) == cut_cards and cut_cards <= core
    why = "core cards are never cut" if core_only else "protected by a hero rule"
    return sorted(set(items), key=str), why


@dataclass(frozen=True, slots=True)
class AppliedRule:
    """A rule at least one of whose actions ran, and what it touched.

    ``cards``: the cards its applied actions name plus every card whose
    match-deck count or loadout presence they changed. ``tags``: the cut and
    add tags of its applied tag swaps, exactly as typed. Zones and the hands
    are not touched items. ``before`` and ``after`` are the configuration
    around the rule's actions (what the rule did is their difference).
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


def _apply_rule(
    config: Configuration,
    rule: Rule,
    ctx: ActionContext,
    check: _Check,
    skip: tuple[FlagLevel, str],
) -> tuple[Configuration, AppliedRule | None]:
    label = rule_label(rule, ctx.tags.role_tag_names)
    ctx = replace(ctx, source=label, rule_id=rule.id)
    level, code = skip
    cards: set[CardKey] = set()
    tags: set[str] = set()
    first = config
    ran = False
    for action in rule.actions:
        step = _step(action)
        items, why = check(step)
        if not items:
            after = step.run(config, ctx)
            ran = True
            cards |= step.named | _changed_cards(config, after)
            tags |= step.tags
            config = after
            continue
        flag = Flag.create(
            level,
            code,
            f"{label} skipped: {why}: {', '.join(map(str, items))}",
            label,
            condition={"rule": rule.id, "items": items},
        )
        config = config.with_flags([flag])
    if not ran:
        return config, None
    record = AppliedRule(
        rule.id, label, frozenset(cards), frozenset(tags), first, config
    )
    return config, record


def resolve_traced(start: Configuration, inputs: ResolveInputs) -> TracedResolution:
    """Resolve the matchup and record what each applied rule touched.

    ``start`` is the default configuration. Rules not enabled or not applying
    to the matchup's hero are ignored (``engine.matching.applicable_rules``).
    ``applied`` lists the rules in application order (general phase first).
    """
    tags = inputs.tags
    general, hero = applicable_rules(inputs.rules, inputs.matchup, tags, inputs.cards)
    protected = protected_set(hero, tags)
    base = ActionContext(inputs.decklist, inputs.cards, tags, "", "")
    general_ctx = replace(
        base, protected_cuts=protected.cuts, protected_adds=protected.adds
    )
    hero_ctx = replace(base, protected_cuts=tags.core)
    general_skip = (FlagLevel.INFO, PROTECTED_SKIP)
    hero_skip = (FlagLevel.WARNING, CORE_CUT_SKIPPED)

    config = start
    applied: list[AppliedRule] = []
    for rule in general:
        config, record = _apply_rule(
            config,
            rule,
            general_ctx,
            lambda step: _protected_items(step, protected, tags.core),
            general_skip,
        )
        if record is not None:
            applied.append(record)
    after_general = config
    for rule in hero:
        config, record = _apply_rule(
            config,
            rule,
            hero_ctx,
            lambda step: (sorted(step.cuts & tags.core), "core cards are never cut"),
            hero_skip,
        )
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
