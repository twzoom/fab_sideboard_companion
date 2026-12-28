"""Rule suggestions: patterns in the hero-specific rules (spec "Rule suggestions").

``suggest_rules`` looks across the deck-card lines of a deck's hero-specific
rules and returns frozen suggestion values; it stores and applies nothing
(preview: ``engine.suggestion_plan``, apply: ``changes.suggestion_apply``). Only
enabled rules of non-archived matchups are looked at. Per matchup (plan) and
card the copies brought in and cut are netted over those lines: its ``ins``
are the cards with more in than out, its ``outs`` the opposite (``plan_swaps``).
Tag lines and equipment swaps (an added line that replaces a removed one, and
that removed line) are no part of a pattern. A *shared swap*
(``domain.rules.shared_swap_line``) counts like a hero line in every plan of a
hero it lists where it is on, unless a hero rule of the plan names its card
(resolution skips it there; owner decision: suggestions read and absorb listed
heroes). Other general rules, also those listing heroes, are not read:
absorbing takes a hero off the list, which would drop a rule's other lines.
A hero with several plans counts once (owner decision): it brings a card
in when any of its plans does, with the fewest copies of those that do; it has
a tag swap only when ONE plan both cuts and adds; it cuts a card when any of
its plans does, with the fewest copies of those that do.
Four patterns (owner decisions):

* ``SharedOpponentTag``: a card is brought in against EVERY hero tagged ``T``
  that has a matchup, with at least ``MIN_TAG_HEROES`` such heroes. Proposes a
  general rule that adds the card (the smallest count) for ``T``. Not offered
  when a general rule for ``T`` already brings the card in.
* ``SharedCardTag``: every hero tagged ``T`` (at least ``MIN_TAG_HEROES``) cuts
  a card tagged ``C`` and brings in a card tagged ``A``. Proposes a rule with a
  removed tag line ``C`` and an added tag line ``A`` for ``T``, counting the
  smallest number of cut/added cards any of those heroes has. Both lines have
  the same count, also capped by the fewest ``A`` cards any of them adds. ``C``
  is never ``core``; of several ``A`` the largest count wins, then a combined tag
  (owner decision: it never holds more cards than the tags it joins with AND, so it
  could only tie), then the name.
  Not offered when a general rule for ``T`` already has those tag lines.
* ``MissingTag``: at least ``MIN_UNTAGGED_HEROES`` heroes bring a card in and no
  one opponent tag is on all of them. The tag name is left to the user. Not offered
  when one shared swap bringing the card in, of any count, already lists and reaches
  them all (owner decision).
* ``RepeatedSwap``: at least ``MIN_REPEATED_HEROES`` heroes bring in (or cut)
  the same count of a card, whatever their tags. Proposes a shared swap
  listing them: one card line with that count. Not offered when one shared
  swap of the card and side already lists every one of them, nor (brought in)
  when a ``SharedOpponentTag`` of the card has the same heroes.

The result is deterministic: sorted by kind, then tag, then card (a repeated
swap: card, then cuts before ins, then count).
"""

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.rules import (
    MAX_COUNT,
    Condition,
    Line,
    Side,
    TagTarget,
    shared_swap_line,
)
from fab_sideboard_companion.domain.tags import CORE
from fab_sideboard_companion.domain.targets import parse_target

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
    from fab_sideboard_companion.domain.rules import Rule
    from fab_sideboard_companion.domain.tags import DeckTags

MIN_TAG_HEROES = 2
"""Fewest heroes of one opponent tag for a tag pattern."""

MIN_UNTAGGED_HEROES = 3
"""Fewest heroes for the missing-tag pattern."""

MIN_REPEATED_HEROES = 3
"""Fewest heroes for the repeated-swap pattern."""


@dataclass(frozen=True)
class SharedOpponentTag:
    """``card`` is brought in against all ``heroes``, the heroes tagged ``tag``."""

    tag: str
    card: CardKey
    heroes: tuple[CardKey, ...]
    condition: Condition
    lines: tuple[Line, ...]


@dataclass(frozen=True)
class SharedCardTag:
    """Every hero tagged ``tag`` cuts a ``cut_tag`` card and adds an ``add_tag`` one."""

    tag: str
    cut_tag: str
    add_tag: str
    heroes: tuple[CardKey, ...]
    condition: Condition
    lines: tuple[Line, ...]


@dataclass(frozen=True)
class MissingTag:
    """``card`` is brought in against ``heroes``, which share no opponent tag."""

    card: CardKey
    heroes: tuple[CardKey, ...]


@dataclass(frozen=True)
class RepeatedSwap:
    """``heroes`` each bring in (``side`` add) or cut ``count`` copies of ``card``."""

    card: CardKey
    side: Side
    count: int
    heroes: tuple[CardKey, ...]
    condition: Condition
    lines: tuple[Line, ...]


type Suggestion = SharedOpponentTag | SharedCardTag | MissingTag | RepeatedSwap


@dataclass(frozen=True)
class Swaps:
    """What one matchup's hero rules net bring in and cut, per card."""

    ins: Counter[CardKey]
    outs: Counter[CardKey]


def _deck_lines(rule: Rule) -> list[Line]:
    """Return the card lines of ``rule`` that are not part of an equipment swap."""
    swapped = {line.replaces for line in rule.lines if line.replaces is not None}
    return [
        line
        for line in rule.lines
        if line.key is not None and line.replaces is None and line.key not in swapped
    ]


def read_shared_swaps(rules: Iterable[Rule], matchup: Matchup) -> list[Rule]:
    """Return the shared swaps read as ``matchup``'s swaps (see the module doc).

    Those on in the matchup that list its hero, except when an enabled hero
    rule of the matchup names the card.
    """
    rule_list = list(rules)
    named = {
        line.key
        for rule in matchup.hero_rules(rule_list)
        if matchup.is_enabled(rule)
        for line in rule.lines
        if line.key is not None
    }
    return [
        rule
        for rule in rule_list
        if rule.condition is not None
        and matchup.hero in rule.condition.heroes
        and matchup.is_enabled(rule)
        and (line := shared_swap_line(rule)) is not None
        and line.key not in named
    ]


def plan_swaps(
    rules: Iterable[Rule], matchups: Iterable[Matchup]
) -> dict[PlanKey, Swaps]:
    """Per live (not archived) hero matchup: what its enabled hero rules net move.

    Shared swaps the matchup reads (``read_shared_swaps``) count too. Class and
    tag matchups (``domain.targets``) are no part of any pattern.
    """
    rule_list = list(rules)
    found: dict[PlanKey, Swaps] = {}
    for matchup in matchups:
        if matchup.archived or parse_target(matchup.hero.name) is not None:
            continue
        lines = [
            line
            for rule in matchup.hero_rules(rule_list)
            if matchup.is_enabled(rule)
            for line in _deck_lines(rule)
        ]
        lines += [rule.lines[0] for rule in read_shared_swaps(rule_list, matchup)]
        delta: Counter[CardKey] = Counter()
        for line in lines:
            sign = 1 if line.side is Side.ADD else -1
            if line.key is not None:
                delta[line.key] += sign * line.count
        found[matchup.key] = Swaps(+delta, -delta)
    return found


def hero_plan_swaps(
    swaps: Mapping[PlanKey, Swaps],
) -> dict[CardKey, tuple[Swaps, ...]]:
    """Group ``plan_swaps`` by opponent hero."""
    found: dict[CardKey, list[Swaps]] = {}
    for key in sorted(swaps):
        found.setdefault(key.hero, []).append(swaps[key])
    return {hero: tuple(plans) for hero, plans in found.items()}


def hero_ins(plans: Iterable[Swaps]) -> Counter[CardKey]:
    """Return what a hero brings in, per card.

    The count is the fewest copies of any of its plans that bring the card.
    """
    found: dict[CardKey, int] = {}
    for plan in plans:
        for card, count in plan.ins.items():
            found[card] = min(count, found.get(card, count))
    return Counter(found)


def hero_outs(plans: Iterable[Swaps]) -> Counter[CardKey]:
    """Return what a hero cuts, per card (the fewest copies, as ``hero_ins``)."""
    found: dict[CardKey, int] = {}
    for plan in plans:
        for card, count in plan.outs.items():
            found[card] = min(count, found.get(card, count))
    return Counter(found)


def _count_tagged(
    counts: Counter[CardKey], tag: str, card_tags: Mapping[CardKey, frozenset[str]]
) -> int:
    return sum(n for key, n in counts.items() if tag in card_tags.get(key, frozenset()))


def _tags_of(
    counts: Counter[CardKey], card_tags: Mapping[CardKey, frozenset[str]]
) -> set[str]:
    return {t for key in counts for t in card_tags.get(key, frozenset())}


def _tag_pairs(
    plans: Iterable[Swaps], card_tags: Mapping[CardKey, frozenset[str]]
) -> dict[tuple[str, str], int]:
    """Return a hero's ``(cut tag, add tag)`` pairs found within one plan.

    The count is the fewest cut or added copies of any such plan. ``core`` is
    never cut.
    """
    found: dict[tuple[str, str], int] = {}
    for plan in plans:
        for cut_tag in _tags_of(plan.outs, card_tags):
            if cut_tag.casefold() == CORE:
                continue
            cuts = _count_tagged(plan.outs, cut_tag, card_tags)
            for add_tag in _tags_of(plan.ins, card_tags):
                count = min(cuts, _count_tagged(plan.ins, add_tag, card_tags))
                pair = (cut_tag, add_tag)
                found[pair] = min(count, found.get(pair, count))
    return found


def _general_adds(rules: Iterable[Rule], tag: str) -> set[CardKey]:
    """Cards a general rule for opponent tag ``tag`` already brings in."""
    added: set[CardKey] = set()
    for rule in rules:
        if rule.condition is None or tag not in rule.condition.opponent_tags:
            continue
        added.update(
            line.key
            for line in _deck_lines(rule)
            if line.side is Side.ADD and line.key is not None
        )
    return added


def _shared_opponent_tag(
    rules: list[Rule],
    tag: str,
    heroes: tuple[CardKey, ...],
    ins: Mapping[CardKey, Counter[CardKey]],
) -> list[Suggestion]:
    shared = set.intersection(*(set(ins[h]) for h in heroes))
    found: list[Suggestion] = []
    for card in sorted(shared - _general_adds(rules, tag)):
        count = min(ins[h][card] for h in heroes)
        found.append(
            SharedOpponentTag(
                tag=tag,
                card=card,
                heroes=heroes,
                condition=Condition(opponent_tags=frozenset({tag})),
                lines=(Line.card(Side.ADD, card, min(count, MAX_COUNT)),),
            )
        )
    return found


def _general_tag_swaps(rules: Iterable[Rule], tag: str) -> list[tuple[str, str, int]]:
    """Return ``(cut tag, add tag, count)`` of the general rules for ``tag``.

    A pair is a removed and an added tag line of one rule; its count is the
    smaller of the two.
    """
    found: list[tuple[str, str, int]] = []
    for rule in rules:
        if rule.condition is None or tag not in rule.condition.opponent_tags:
            continue
        tagged = [line for line in rule.lines if isinstance(line.target, TagTarget)]
        found.extend(
            (cut.target.tag, add.target.tag, min(cut.count, add.count))
            for cut in tagged
            for add in tagged
            if cut.side is Side.REMOVE and add.side is Side.ADD
            if isinstance(cut.target, TagTarget) and isinstance(add.target, TagTarget)
        )
    return found


def _shared_card_tag(
    rules: list[Rule],
    tag: str,
    heroes: tuple[CardKey, ...],
    pairs: Mapping[CardKey, Mapping[tuple[str, str], int]],
    combined: frozenset[str],
) -> list[Suggestion]:
    shared = set.intersection(*(set(pairs[h]) for h in heroes))
    counts = {pair: min(pairs[h][pair] for h in heroes) for pair in shared}
    existing = _general_tag_swaps(rules, tag)
    found: list[Suggestion] = []
    for cut_tag in sorted({cut for cut, _ in shared}):
        # The largest count wins, then a combined tag, then the add tag's name.
        count, add_tag = min(
            ((counts[pair], pair[1]) for pair in shared if pair[0] == cut_tag),
            key=lambda choice: (-choice[0], choice[1] not in combined, choice[1]),
        )
        if any(
            cut == cut_tag and add == add_tag and n >= count for cut, add, n in existing
        ):
            continue
        found.append(
            SharedCardTag(
                tag=tag,
                cut_tag=cut_tag,
                add_tag=add_tag,
                heroes=heroes,
                condition=Condition(opponent_tags=frozenset({tag})),
                lines=(
                    Line.tag(Side.REMOVE, cut_tag, min(count, MAX_COUNT)),
                    Line.tag(Side.ADD, add_tag, min(count, MAX_COUNT)),
                ),
            )
        )
    return found


def _missing_tags(
    rules: list[Rule],
    matchups: list[Matchup],
    ins: Mapping[CardKey, Counter[CardKey]],
    tags: DeckTags,
) -> list[Suggestion]:
    bringers: dict[CardKey, list[CardKey]] = {}
    for hero in sorted(ins):
        for card in ins[hero]:
            bringers.setdefault(card, []).append(hero)
    found: list[Suggestion] = []
    for card, heroes in sorted(bringers.items()):
        if len(heroes) < MIN_UNTAGGED_HEROES:
            continue
        common = frozenset.intersection(*(tags.opponent_tags(h) for h in heroes))
        if not common and not _already_shared(
            rules, matchups, (card, Side.ADD), tuple(heroes)
        ):
            found.append(MissingTag(card=card, heroes=tuple(heroes)))
    return found


def _already_shared(
    rules: list[Rule],
    matchups: list[Matchup],
    swap: tuple[CardKey, Side],
    heroes: tuple[CardKey, ...],
    count: int | None = None,
) -> bool:
    """Whether one shared swap of ``swap`` lists ``heroes`` and is read in each.

    ``count``: only a swap of that count (``None``: any).

    Read means ``read_shared_swaps`` returns it for a plan of the hero: a hero
    rule naming the card (or the swap off there) leaves it unread.
    """
    card, side = swap
    for rule in rules:
        line = shared_swap_line(rule)
        if (
            line is None
            or (line.key, line.side) != (card, side)
            or (count is not None and line.count != count)
            or rule.condition is None
            or not rule.condition.heroes >= set(heroes)
        ):
            continue
        if all(
            any(
                rule in read_shared_swaps(rules, m)
                for m in matchups
                if m.hero == hero and not m.archived
            )
            for hero in heroes
        ):
            return True
    return False


def _repeated_swaps(
    rules: list[Rule],
    matchups: list[Matchup],
    moves: Mapping[Side, Mapping[CardKey, Counter[CardKey]]],
    tagged: Iterable[Suggestion],
) -> list[Suggestion]:
    """Return the repeated swaps of ``moves`` (per side: per hero, card counts)."""
    by_tag = {(s.card, s.heroes) for s in tagged if isinstance(s, SharedOpponentTag)}
    groups: dict[tuple[CardKey, Side, int], list[CardKey]] = {}
    for side in (Side.REMOVE, Side.ADD):
        for hero in sorted(moves[side]):
            for card, count in moves[side][hero].items():
                groups.setdefault((card, side, count), []).append(hero)
    found: list[Suggestion] = []
    for (card, side, count), heroes in sorted(groups.items(), key=_group_order):
        pattern = tuple(heroes)
        if (
            len(pattern) < MIN_REPEATED_HEROES
            or _already_shared(rules, matchups, (card, side), pattern, count)
            or (side is Side.ADD and (card, pattern) in by_tag)
        ):
            continue
        found.append(
            RepeatedSwap(
                card=card,
                side=side,
                count=count,
                heroes=pattern,
                condition=Condition(heroes=frozenset(pattern)),
                lines=(Line.card(side, card, min(count, MAX_COUNT)),),
            )
        )
    return found


def _group_order(
    item: tuple[tuple[CardKey, Side, int], list[CardKey]],
) -> tuple[CardKey, bool, int]:
    (card, side, count), _ = item
    return card, side is Side.ADD, count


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
    matchups = list(matchups)
    heroes_swaps = hero_plan_swaps(plan_swaps(rule_list, matchups))
    ins = {hero: hero_ins(plans) for hero, plans in heroes_swaps.items()}
    pairs = {hero: _tag_pairs(plans, card_tags) for hero, plans in heroes_swaps.items()}
    shared_tag: list[Suggestion] = []
    shared_card: list[Suggestion] = []
    for tag in sorted(tags.opponent_tag_names):
        heroes = tuple(sorted(h for h in ins if tag in tags.opponent_tags(h)))
        if len(heroes) < MIN_TAG_HEROES:
            continue
        shared_tag += _shared_opponent_tag(rule_list, tag, heroes, ins)
        shared_card += _shared_card_tag(
            rule_list, tag, heroes, pairs, tags.combined_names
        )
    outs = {hero: hero_outs(plans) for hero, plans in heroes_swaps.items()}
    repeated = _repeated_swaps(
        rule_list, matchups, {Side.ADD: ins, Side.REMOVE: outs}, shared_tag
    )
    return (
        *shared_tag,
        *shared_card,
        *_missing_tags(rule_list, matchups, ins, tags),
        *repeated,
    )
