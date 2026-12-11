"""Which rules apply to a matchup, how flags name a rule, and what is protected.

**Matching** (``applies``, ``applicable_rules``): a general rule applies to an
opponent hero when its condition matches (the hero is listed, or any listed
opponent tag or class/talent, Essence counting like the hero's own supertypes); a
hero-specific rule applies to its own hero only. Disabled rules never apply.

**Labels** (``rule_label``): flags name a rule by ``Rule.name`` when set, else
by a short summary of its lines.

**Protected set** (``protected_set``): what the matchup's hero-specific rules
shield from general rules (spec "Resolution order" step 2), in two sides:

* ``cuts``: general rules may not cut these: the deck's ``core`` lock, deck
  cards named by hero lines (either side), and the cards of a removed tag of
  a hero tag line (``ranking(tag).order``). The core lock is a cut lock only:
  adding copies of a core card is never blocked.
* ``adds``: general rules may not add these: deck cards named by hero lines
  and the cards of an added tag.
* ``zones``, ``hands``, ``modular``: the equipment zones, the hands setup and
  the modular items that hero equipment and weapon lines name (either side of
  a pair). A protected modular item does not protect the zone it lands in
  (owner decision).
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.rule_pairs import ItemKind, item_kind
from fab_sideboard_companion.domain.rules import (
    CardTarget,
    HeroScope,
    Line,
    Rule,
    Side,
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
    from fab_sideboard_companion.domain.tags import DeckTags
    from fab_sideboard_companion.domain.targets import Target


def applies(
    rule: Rule, hero: CardKey, hero_tags: frozenset[str], hero_card: Card | None
) -> bool:
    """Whether ``rule`` applies to the opponent ``hero``.

    A general rule applies when its condition lists ``hero`` (a hero or a
    class, talent or tag target), or matches ``hero_tags`` (the hero's
    opponent tags in the deck) or the supertypes and Essence of ``hero_card``;
    a hero-specific rule applies exactly when its scope names ``hero``. Without
    a ``hero_card`` (a hero gone from the card data) only the tags are matched.
    For a matchup target (``domain.targets``) a general rule applies only when
    its condition names the target; ``hero_tags`` and ``hero_card`` are unused.
    """
    if isinstance(rule.scope, HeroScope):
        return rule.scope.hero == hero
    condition = rule.condition
    if condition is not None and hero in condition.heroes:
        return True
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
    known = parse_target(hero.name) is None and hero in cards
    hero_card = cards.get(hero) if known else None
    general = [
        r
        for r in rules
        if r.hero is None
        and matchup.is_enabled(r)
        and applies(r, hero, hero_tags, hero_card)
    ]
    hero_rules = [r for r in matchup.hero_rules(rules) if matchup.is_enabled(r)]
    return sorted(general, key=rule_order), sorted(hero_rules, key=rule_order)


def _line_label(line: Line, role_names: Collection[str]) -> str:
    sign = "+" if line.side is Side.ADD else "-"
    target = line.target
    if isinstance(target, CardTarget):
        return f"{sign}{line.count} {target.key}"
    label = f"{sign}{line.count} tagged {tag_label(target.tag, role_names)}"
    return f"{label} (concentrate)" if target.concentrate else label


def rule_label(rule: Rule, role_names: Collection[str] = ()) -> str:
    """Return how flags name ``rule``: its name, else its lines summarized.

    Summaries are deterministic (lines are held in canonical order) and joined
    with ", ", e.g. ``-2 Ball Lightning (red), +2 A Drop in the Ocean (blue)``
    or ``-2 tagged slow, +2 tagged go again`` (tags by ``tag_label`` against
    the deck's ``role_names``).
    """
    if rule.name is not None:
        return rule.name
    return ", ".join(_line_label(line, role_names) for line in rule.lines)


@dataclass(frozen=True)
class ProtectedSet:
    """What general rules must leave alone in one matchup (see the module doc)."""

    cuts: frozenset[CardKey] = frozenset()
    adds: frozenset[CardKey] = frozenset()
    zones: frozenset[EquipZone] = frozenset()
    hands: bool = False
    modular: frozenset[CardKey] = frozenset()


@dataclass
class _Protected:
    cuts: set[CardKey]
    adds: set[CardKey] = field(default_factory=set)
    zones: set[EquipZone] = field(default_factory=set)
    hands: bool = False
    modular: set[CardKey] = field(default_factory=set)

    def card(self, key: CardKey, cards: CardDatabase) -> None:
        """Protect one named card: its slot if it is loadout, else both deck sides."""
        card = cards.get(key) if key in cards else None
        kind = ItemKind.DECK if card is None else item_kind(card)
        if card is not None and kind is ItemKind.ZONE and card.equip_zone is not None:
            self.zones.add(card.equip_zone)
        elif kind is ItemKind.MODULAR:
            self.modular.add(key)
        elif kind in {ItemKind.HAND, ItemKind.WEAPON}:
            self.hands = True
        else:
            self.cuts.add(key)
            self.adds.add(key)


def protected_set(
    hero_rules: Iterable[Rule], tags: DeckTags, cards: CardDatabase
) -> ProtectedSet:
    """Build the protected set from ``hero_rules`` and the ``core`` lock.

    ``hero_rules`` are the matchup's enabled hero-specific rules. A deck card
    named by a line is protected against general cuts and adds; a removed tag
    protects its ranked cards against general cuts, an added tag against
    general adds; ``core`` is protected against cuts. A named equipment piece
    or weapon protects its zone, the hands, or the modular item (a card
    missing from ``cards`` counts as a deck card).
    """
    out = _Protected(cuts=set(tags.core))
    for rule in hero_rules:
        for line in rule.lines:
            target = line.target
            if isinstance(target, CardTarget):
                out.card(target.key, cards)
            elif line.side is Side.REMOVE:
                out.cuts.update(tags.ranking(target.tag).order)
            else:
                out.adds.update(tags.ranking(target.tag).order)
    return ProtectedSet(
        cuts=frozenset(out.cuts),
        adds=frozenset(out.adds),
        zones=frozenset(out.zones),
        hands=out.hands,
        modular=frozenset(out.modular),
    )
