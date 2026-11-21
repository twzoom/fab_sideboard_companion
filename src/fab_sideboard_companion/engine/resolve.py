"""The resolution pass: apply a matchup's rules to a starting configuration.

``resolve`` follows the spec's "Resolution order" (steps 1 to 4; step 5, the
validation, is #16). The caller supplies the default configuration; the pass
then runs the matchup's enabled general rules that match its hero by priority
(ties by id), then its enabled hero-specific rules by priority. Each rule's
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

``resolve(start, ResolveInputs(...))`` bundles the deck, card data, tags, rules
and matchup (a plain argument list would be too long for the lint rules).

Flag conditions hold the rule id and the protected items, never an action's
index, so reordering a rule's actions keeps an acknowledgment.
"""

from dataclasses import dataclass, replace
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


def _step(action: Action) -> _Step:
    """Return the touched items and the apply call of ``action`` (one dispatch)."""
    match action:
        case ConcreteSwap():
            return _Step(
                lambda c, x: apply_concrete_swap(c, action, x),
                cuts=frozenset(action.out_counts),
                adds=frozenset(action.in_counts),
            )
        case AddCut():
            key = frozenset({action.key})
            return _Step(
                lambda c, x: apply_add_cut(c, action, x),
                cuts=key if action.delta < 0 else frozenset(),
                adds=key if action.delta > 0 else frozenset(),
            )
        case TagSwap():
            return _Step(lambda c, x: apply_tag_swap(c, action, x))
        case ZoneChange():
            return _Step(lambda c, x: apply_zone_change(c, action, x), zone=action.zone)
        case HandsChange():
            return _Step(lambda c, x: apply_hands_change(c, action, x), hands=True)
        case ModularChange():
            return _Step(
                lambda c, x: apply_modular_change(c, action, x), modular=action.item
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
    cards = (step.cuts & protected.cuts) | (step.adds & protected.adds)
    items: list[_Item] = list(cards)
    if step.zone is not None and step.zone in protected.zones:
        items.append(step.zone.value)
    if step.hands and protected.hands:
        items.append("hands")
    if step.modular is not None and step.modular in protected.modular:
        items.append(step.modular)
    # Only the core lock protects it when every item is a core card.
    core_only = all(isinstance(i, CardKey) and i in core for i in items)
    why = "core cards are never cut" if core_only else "protected by a hero rule"
    return sorted(set(items), key=str), why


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


def _apply_rule(
    config: Configuration,
    rule: Rule,
    ctx: ActionContext,
    check: _Check,
    skip: tuple[FlagLevel, str],
) -> Configuration:
    label = rule_label(rule)
    ctx = replace(ctx, source=label, rule_id=rule.id)
    level, code = skip
    for action in rule.actions:
        step = _step(action)
        items, why = check(step)
        if not items:
            config = step.run(config, ctx)
            continue
        flag = Flag.create(
            level,
            code,
            f"{label} skipped: {why}: {', '.join(map(str, items))}",
            label,
            condition={"rule": rule.id, "items": items},
        )
        config = config.with_flags([flag])
    return config


def resolve_phases(
    start: Configuration, inputs: ResolveInputs
) -> tuple[Configuration, Configuration]:
    """Resolve the matchup; return the configuration after the general phase and the final one.

    ``start`` is the default configuration. Rules not enabled or not applying
    to the matchup's hero are ignored (``engine.matching.applicable_rules``).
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
    for rule in general:
        config = _apply_rule(
            config,
            rule,
            general_ctx,
            lambda step: _protected_items(step, protected, tags.core),
            general_skip,
        )
    after_general = config
    for rule in hero:
        config = _apply_rule(
            config,
            rule,
            hero_ctx,
            lambda step: (sorted(step.cuts & tags.core), "core cards are never cut"),
            hero_skip,
        )
    return after_general, config


def resolve(start: Configuration, inputs: ResolveInputs) -> Configuration:
    """Return ``start`` with the matchup's rules applied (``resolve_phases``' last)."""
    return resolve_phases(start, inputs)[1]
