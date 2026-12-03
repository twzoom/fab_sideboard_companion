"""Rule suggestions: patterns in the hero-specific swaps (spec "Rule suggestions").

``suggest_rules`` looks across a deck's hero-specific concrete swaps and
add/cuts and returns frozen suggestion values; it stores and applies nothing
(preview: ``engine.suggestion_plan``, apply: ``changes.suggestion_apply``). Only
enabled rules of non-archived matchups are looked at. Per hero and card the
copies brought in and cut are netted over those actions: its ``ins`` are the
cards with more in than out, its ``outs`` the opposite (``hero_swaps``).
Three patterns (owner decisions, issues #37 and #38):

* ``SharedOpponentTag``: a card is brought in against EVERY hero tagged ``T``
  that has a matchup, with at least ``MIN_TAG_HEROES`` such heroes. Proposes a
  general concrete swap (the smallest count) for ``T``. Not offered when a
  general rule for ``T`` already brings the card in.
* ``SharedCardTag``: every hero tagged ``T`` (at least ``MIN_TAG_HEROES``) cuts
  a card tagged ``C`` and brings in a card tagged ``A``. Proposes a tag swap
  ``C`` -> ``A`` for ``T``, counting the smallest number of cut/added cards any
  of those heroes has. ``TagSwap`` has one count for both sides, so the count
  is also capped by the fewest ``A`` cards any of them adds. ``C`` is never
  ``core``; of several ``A`` the largest count wins (then the name). Not
  offered when a general rule for ``T`` already has that tag swap.
* ``MissingTag``: at least ``MIN_UNTAGGED_HEROES`` heroes bring a card in and no
  one opponent tag is on all of them. The tag name is left to the user.

The result is deterministic: sorted by kind, then tag, then card.
"""

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.rules import (
    MAX_COUNT,
    AddCut,
    ConcreteSwap,
    Condition,
    HeroScope,
    TagSwap,
)
from fab_sideboard_companion.domain.tags import CORE

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.matchup import Matchup
    from fab_sideboard_companion.domain.rules import Rule
    from fab_sideboard_companion.domain.tags import DeckTags

MIN_TAG_HEROES = 2
"""Fewest heroes of one opponent tag for a tag pattern."""

MIN_UNTAGGED_HEROES = 3
"""Fewest heroes for the missing-tag pattern."""


@dataclass(frozen=True)
class SharedOpponentTag:
    """``card`` is brought in against all ``heroes``, the heroes tagged ``tag``."""

    tag: str
    card: CardKey
    heroes: tuple[CardKey, ...]
    condition: Condition
    action: ConcreteSwap


@dataclass(frozen=True)
class SharedCardTag:
    """Every hero tagged ``tag`` cuts a ``cut_tag`` card and adds an ``add_tag`` one."""

    tag: str
    cut_tag: str
    add_tag: str
    heroes: tuple[CardKey, ...]
    condition: Condition
    action: TagSwap


@dataclass(frozen=True)
class MissingTag:
    """``card`` is brought in against ``heroes``, which share no opponent tag."""

    card: CardKey
    heroes: tuple[CardKey, ...]


type Suggestion = SharedOpponentTag | SharedCardTag | MissingTag


@dataclass(frozen=True)
class Swaps:
    """What one hero's rules net bring in and cut, per card."""

    ins: Counter[CardKey]
    outs: Counter[CardKey]


def hero_swaps(
    rules: Iterable[Rule], matchups: Iterable[Matchup]
) -> dict[CardKey, Swaps]:
    """Per hero of a live (not archived) matchup: what its enabled rules net move."""
    found = list(matchups)
    deltas: dict[CardKey, Counter[CardKey]] = {
        m.hero: Counter() for m in found if not m.archived
    }
    disabled = {m.hero: m.disabled_rule_ids for m in found}
    for rule in rules:
        if not isinstance(rule.scope, HeroScope):
            continue
        hero = rule.scope.hero
        if hero not in deltas or rule.id in disabled[hero]:
            continue
        for action in rule.actions:
            if isinstance(action, ConcreteSwap):
                deltas[hero].update(action.in_counts)
                deltas[hero].subtract(action.out_counts)
            elif isinstance(action, AddCut):
                deltas[hero][action.key] += action.delta
    return {hero: Swaps(+delta, -delta) for hero, delta in deltas.items()}


def _count_tagged(
    counts: Counter[CardKey], tag: str, card_tags: Mapping[CardKey, frozenset[str]]
) -> int:
    return sum(n for key, n in counts.items() if tag in card_tags.get(key, frozenset()))


def _tags_of(
    counts: Counter[CardKey], card_tags: Mapping[CardKey, frozenset[str]]
) -> set[str]:
    return {t for key in counts for t in card_tags.get(key, frozenset())}


def _general_adds(rules: Iterable[Rule], tag: str) -> set[CardKey]:
    """Cards a general rule for opponent tag ``tag`` already brings in."""
    added: set[CardKey] = set()
    for rule in rules:
        if rule.condition is None or tag not in rule.condition.opponent_tags:
            continue
        for action in rule.actions:
            if isinstance(action, ConcreteSwap):
                added.update(action.in_counts)
    return added


def _shared_opponent_tag(
    rules: list[Rule],
    tag: str,
    heroes: tuple[CardKey, ...],
    swaps: Mapping[CardKey, Swaps],
) -> list[Suggestion]:
    shared = set.intersection(*(set(swaps[h].ins) for h in heroes))
    found: list[Suggestion] = []
    for card in sorted(shared - _general_adds(rules, tag)):
        count = min(swaps[h].ins[card] for h in heroes)
        found.append(
            SharedOpponentTag(
                tag=tag,
                card=card,
                heroes=heroes,
                condition=Condition(opponent_tags=frozenset({tag})),
                action=ConcreteSwap.of(ins={card: min(count, MAX_COUNT)}),
            )
        )
    return found


def _general_tag_swaps(rules: Iterable[Rule], tag: str) -> list[TagSwap]:
    """Tag swaps of the general rules for opponent tag ``tag``."""
    return [
        action
        for rule in rules
        if rule.condition is not None and tag in rule.condition.opponent_tags
        for action in rule.actions
        if isinstance(action, TagSwap)
    ]


def _shared_card_tag(
    rules: list[Rule],
    tag: str,
    heroes: tuple[CardKey, ...],
    swaps: Mapping[CardKey, Swaps],
    card_tags: Mapping[CardKey, frozenset[str]],
) -> list[Suggestion]:
    cut_tags = set.intersection(*(_tags_of(swaps[h].outs, card_tags) for h in heroes))
    add_tags = set.intersection(*(_tags_of(swaps[h].ins, card_tags) for h in heroes))
    existing = _general_tag_swaps(rules, tag)
    found: list[Suggestion] = []
    for cut_tag in sorted(t for t in cut_tags if t.casefold() != CORE):
        cuts = min(_count_tagged(swaps[h].outs, cut_tag, card_tags) for h in heroes)
        best: tuple[int, str] | None = None
        for add_tag in sorted(add_tags):
            count = min(
                cuts, *(_count_tagged(swaps[h].ins, add_tag, card_tags) for h in heroes)
            )
            if best is None or count > best[0]:
                best = (count, add_tag)
        if best is not None:
            count, add_tag = best
            if any(
                s.cut_tag == cut_tag and s.add_tag == add_tag and s.count >= count
                for s in existing
            ):
                continue
            found.append(
                SharedCardTag(
                    tag=tag,
                    cut_tag=cut_tag,
                    add_tag=add_tag,
                    heroes=heroes,
                    condition=Condition(opponent_tags=frozenset({tag})),
                    action=TagSwap(
                        cut_tag=cut_tag, add_tag=add_tag, count=min(count, MAX_COUNT)
                    ),
                )
            )
    return found


def _missing_tags(swaps: Mapping[CardKey, Swaps], tags: DeckTags) -> list[Suggestion]:
    bringers: dict[CardKey, list[CardKey]] = {}
    for hero in sorted(swaps):
        for card in swaps[hero].ins:
            bringers.setdefault(card, []).append(hero)
    found: list[Suggestion] = []
    for card, heroes in sorted(bringers.items()):
        if len(heroes) < MIN_UNTAGGED_HEROES:
            continue
        common = frozenset.intersection(*(tags.opponent_tags(h) for h in heroes))
        if not common:
            found.append(MissingTag(card=card, heroes=tuple(heroes)))
    return found


def suggest_rules(
    rules: Iterable[Rule],
    matchups: Iterable[Matchup],
    tags: DeckTags,
    card_tags: Mapping[CardKey, frozenset[str]],
) -> tuple[Suggestion, ...]:
    """Return the suggestions for a deck, in a fixed order.

    ``card_tags`` maps cards to all their tags (``DeckTags.tags_for``); a card
    missing from it has none. Never raises on an empty deck.
    """
    rule_list = list(rules)
    matchup_list = list(matchups)
    swaps = hero_swaps(rule_list, matchup_list)
    shared_tag: list[Suggestion] = []
    shared_card: list[Suggestion] = []
    for tag in sorted(tags.opponent_tag_names):
        heroes = tuple(sorted(h for h in swaps if tag in tags.opponent_tags(h)))
        if len(heroes) < MIN_TAG_HEROES:
            continue
        shared_tag += _shared_opponent_tag(rule_list, tag, heroes, swaps)
        shared_card += _shared_card_tag(rule_list, tag, heroes, swaps, card_tags)
    return (*shared_tag, *shared_card, *_missing_tags(swaps, tags))
