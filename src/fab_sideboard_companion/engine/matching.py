"""Which rules apply to a matchup, how flags name a rule, and what is protected.

**Matching** (``applies``, ``applicable_rules``): a general rule applies to an
opponent hero when its condition matches (any listed opponent tag or any
listed class/talent, Essence counting like the hero's own supertypes); a
hero-specific rule applies to its own hero only. Disabled rules never apply.

**Labels** (``rule_label``): flags name a rule by ``Rule.name`` when set, else
by a short summary of its actions.

**Protected set** (``protected_set``): what the matchup's hero-specific rules
shield from general rules (spec "Resolution order" step 2), in two sides:

* ``cuts``: general rules may not cut these: the deck's ``core`` lock, cards
  named by hero concrete swaps and add/cuts (either side), and the cards of
  the cut tag of hero tag swaps (``ranking(cut_tag).order``). The core lock
  is a cut lock only: adding copies of a core card is never blocked.
* ``adds``: general rules may not add these: cards named by hero concrete
  swaps and add/cuts (either side) and the cards of the add tag of hero tag
  swaps.
* ``zones``, ``hands``, ``modular``: the equipment zones, the hands setup and
  the modular items that hero loadout actions name. A protected Modular item
  does not protect the zone it lands in (owner decision).
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, assert_never

from fab_sideboard_companion.domain.rules import (
    AddCut,
    ConcreteSwap,
    HandsChange,
    HeroScope,
    ModularChange,
    Rule,
    TagSwap,
    ZoneChange,
    rule_order,
)
from fab_sideboard_companion.domain.tag_stats import tag_label
from fab_sideboard_companion.domain.targets import covers, named_by, parse_target

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card, CardKey
    from fab_sideboard_companion.domain.enums import EquipZone
    from fab_sideboard_companion.domain.matchup import Matchup
    from fab_sideboard_companion.domain.rules import Action
    from fab_sideboard_companion.domain.tags import DeckTags
    from fab_sideboard_companion.domain.targets import Target


def applies(
    rule: Rule, hero: CardKey, hero_tags: frozenset[str], hero_card: Card | None
) -> bool:
    """Whether ``rule`` applies to the opponent ``hero``.

    A general rule applies when its condition matches ``hero_tags`` (the hero's
    opponent tags in the deck) or the supertypes and Essence of ``hero_card``;
    a hero-specific rule applies exactly when its scope names ``hero``. Without
    a ``hero_card`` (a hero gone from the card data) only the tags are matched.
    For a matchup target (``domain.targets``) a general rule applies only when
    its condition names the target; ``hero_tags`` and ``hero_card`` are unused.
    """
    if isinstance(rule.scope, HeroScope):
        return rule.scope.hero == hero
    condition = rule.condition
    target = parse_target(hero.name)
    if target is not None:
        return condition is not None and named_by(
            target,
            opponent_tags=condition.opponent_tags,
            classes_talents=condition.classes_talents,
        )
    return condition is not None and condition.matches(
        opponent_tags=hero_tags,
        supertypes=frozenset() if hero_card is None else hero_card.supertypes,
        essence=frozenset() if hero_card is None else hero_card.essence,
    )


def target_covers(target: Target, hero: Card, tags: DeckTags) -> bool:
    """Whether a class, talent or tag target covers the hero ``hero``."""
    return covers(
        target,
        supertypes=hero.supertypes,
        essence=hero.essence,
        opponent_tags=tags.opponent_tags(hero.key),
    )


def covering_targets(
    matchups: Iterable[Matchup], tags: DeckTags, hero: Card
) -> tuple[Target, ...]:
    """Return the targets of ``matchups`` that cover ``hero``, by title."""
    targets = (parse_target(matchup.hero.name) for matchup in matchups)
    found = {t for t in targets if t is not None and target_covers(t, hero, tags)}
    return tuple(sorted(found, key=lambda t: (t.title.casefold(), t.name)))


def applicable_rules(
    rules: Iterable[Rule], matchup: Matchup, tags: DeckTags, cards: CardDatabase
) -> tuple[list[Rule], list[Rule]]:
    """Return the enabled ``(general, hero)`` rules of ``matchup``, each in rule order.

    General rules are those whose condition matches the matchup's hero; hero
    rules are the ones scoped to it. Disabled rules and other heroes' rules are
    left out.
    """
    rules = list(rules)
    hero = matchup.hero
    hero_tags = tags.opponent_tags(hero)
    hero_card = None if parse_target(hero.name) else cards.get(hero)
    general = [
        r
        for r in rules
        if r.hero is None
        and matchup.is_enabled(r)
        and applies(r, hero, hero_tags, hero_card)
    ]
    hero_rules = [r for r in matchup.hero_rules(rules) if matchup.is_enabled(r)]
    return sorted(general, key=rule_order), sorted(hero_rules, key=rule_order)


def _counts(side: dict[CardKey, int], sign: str) -> list[str]:
    return [f"{sign}{count} {key}" for key, count in side.items()]


def _action_label(action: Action, role_names: Collection[str]) -> str:
    match action:
        case ConcreteSwap():
            parts = _counts(action.out_counts, "-") + _counts(action.in_counts, "+")
            label = ", ".join(parts)
        case TagSwap():
            cut = f"-{action.count} tagged {tag_label(action.cut_tag, role_names)}"
            if action.concentrate:
                cut += " (concentrate)"
            add = tag_label(action.add_tag, role_names)
            label = f"{cut}, +{action.count} tagged {add}"
        case AddCut():
            label = f"{action.delta:+d} {action.key}"
        case ZoneChange():
            item = "empty" if action.item is None else str(action.item)
            label = f"{action.zone.value}: {item}"
        case HandsChange():
            items = ", ".join(str(k) for k in action.items) or "empty"
            label = f"hands: {items}"
        case ModularChange():
            verb = "wear" if action.wear else "remove"
            label = f"{verb} {action.count} {action.item}"
        case _:
            assert_never(action)
    return label


def rule_label(rule: Rule, role_names: Collection[str] = ()) -> str:
    """Return how flags name ``rule``: its name, else its actions summarized.

    Summaries are deterministic (swap sides are held sorted) and joined with
    "; ", e.g. ``-2 Ball Lightning (red), +2 A Drop in the Ocean (blue)``,
    ``-2 tagged slow, +2 tagged go again`` (tags by ``tag_label`` against
    the deck's ``role_names``), ``head: empty``, ``hands: Y``,
    ``wear 1 Adaptive Plating``.
    """
    if rule.name is not None:
        return rule.name
    return "; ".join(_action_label(a, role_names) for a in rule.actions)


@dataclass(frozen=True)
class ProtectedSet:
    """What general rules must leave alone in one matchup (see the module doc)."""

    cuts: frozenset[CardKey] = frozenset()
    adds: frozenset[CardKey] = frozenset()
    zones: frozenset[EquipZone] = frozenset()
    hands: bool = False
    modular: frozenset[CardKey] = frozenset()


def protected_set(hero_rules: Iterable[Rule], tags: DeckTags) -> ProtectedSet:
    """Build the protected set from ``hero_rules`` and the ``core`` lock.

    ``hero_rules`` are the matchup's enabled hero-specific rules. Concrete
    swaps and add/cuts protect their cards against general cuts and adds; a
    tag swap protects the cards of its cut tag against general cuts and those
    of its add tag against general adds; ``core`` is protected against cuts.
    Loadout actions protect their zone, the hands, or the modular item.
    """
    cuts = set(tags.core)
    adds: set[CardKey] = set()
    zones: set[EquipZone] = set()
    hands = False
    modular: set[CardKey] = set()
    for rule in hero_rules:
        for action in rule.actions:
            match action:
                case ConcreteSwap():
                    named = action.out_counts.keys() | action.in_counts.keys()
                    cuts |= named
                    adds |= named
                case AddCut():
                    cuts.add(action.key)
                    adds.add(action.key)
                case TagSwap():
                    cuts.update(tags.ranking(action.cut_tag).order)
                    adds.update(tags.ranking(action.add_tag).order)
                case ZoneChange():
                    zones.add(action.zone)
                case HandsChange():
                    hands = True
                case ModularChange():
                    modular.add(action.item)
    return ProtectedSet(
        cuts=frozenset(cuts),
        adds=frozenset(adds),
        zones=frozenset(zones),
        hands=hands,
        modular=frozenset(modular),
    )
