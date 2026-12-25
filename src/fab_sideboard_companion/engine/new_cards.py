"""Matchups to suggest for a new sideboard card.

``new_card_matches`` is pure: it reads resolved matchups and returns, per
matchup, why its rules could use the card. It changes and stores nothing.

A matchup's enabled rules that apply to it (general before hero, each in rule
order) give at most one ``Reason`` each, from the rule's first matching line:

* a deck card: an added tag line whose tag the card has (role or inferred), or
  an added card line that brings in a card sharing a role tag with it (of
  several, the first in ``CardKey`` order);
* equipment or a weapon: an added equipment or weapon line whose item shares a
  role tag with it, where the new item can take the place of what that line
  replaces; the new swap removes the same item. A line naming an item gone
  from the card data gives none.

The sideboard is ``DeckList.side_cards`` and ``side_equipment`` plus the spares
of the default loadout (arena equipment nobody wears, ``sideboard``).

``Reason.lines`` is what a new hero rule would start from. A matchup is left
out when it is archived, its hero is not in the card data, the card was
dismissed for it, its deck or loadout already holds the card, or one of its hero
rules (switched off or not) names the card.
"""

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.loadout import DerivedLoadout, derive_default
from fab_sideboard_companion.domain.rule_pairs import ItemKind, can_replace, kind_of
from fab_sideboard_companion.domain.rules import Line, Side, TagTarget
from fab_sideboard_companion.domain.targets import parse_target
from fab_sideboard_companion.engine.matching import applicable_rules

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.loadout import LoadoutChoice
    from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
    from fab_sideboard_companion.domain.rules import Rule
    from fab_sideboard_companion.domain.tags import DeckTags
    from fab_sideboard_companion.engine.deck_resolution import (
        DeckInputs,
        MatchupResult,
    )


@dataclass(frozen=True)
class Reason:
    """Why ``rule`` could use the new card.

    ``twin`` is the named card sharing the role ``tags`` with it, ``None`` for a
    tag line (``tags`` is then its tag). ``lines`` bring the new card in.
    """

    rule: Rule
    tags: tuple[str, ...]
    twin: CardKey | None
    lines: tuple[Line, ...]


@dataclass(frozen=True)
class PlanMatch:
    """A matchup suggested for the new card, with its reasons in rule order."""

    plan: PlanKey
    reasons: tuple[Reason, ...]


@dataclass(frozen=True)
class _NewCard:
    """The card being matched in one deck."""

    key: CardKey
    copies: int
    equipment: bool
    hero: CardKey
    equipment_pool: Counter[CardKey]
    """Every equipment copy of the decklist."""
    tags: DeckTags
    cards: CardDatabase

    def shared(self, other: CardKey) -> tuple[str, ...]:
        if other == self.key:
            return ()
        return tuple(sorted(self.tags.role_tags(self.key) & self.tags.role_tags(other)))

    def twin(self, others: Iterable[CardKey]) -> tuple[CardKey, tuple[str, ...]] | None:
        for other in sorted(set(others)):
            tags = self.shared(other)
            if tags:
                return other, tags
        return None


def _brought_in(count: int, new: _NewCard) -> tuple[Line, ...]:
    return (Line.card(Side.ADD, new.key, min(count, new.copies)),)


def _deck_reason(rule: Rule, line: Line, new: _NewCard) -> Reason | None:
    if line.side is not Side.ADD:
        return None
    target = line.target
    if isinstance(target, TagTarget):
        if new.key not in new.tags.ranking(target.tag).order:
            return None
        return Reason(rule, (target.tag,), None, _brought_in(line.count, new))
    if kind_of(target.key, new.cards) is not ItemKind.DECK:
        return None
    found = new.twin([target.key])
    if found is None:
        return None
    twin, tags = found
    return Reason(rule, tags, twin, _brought_in(line.count, new))


def _equipment_reason(rule: Rule, line: Line, new: _NewCard) -> Reason | None:
    key, replaced = line.key, line.replaces
    if line.side is not Side.ADD or key is None or replaced is None:
        return None
    if any(item not in new.cards for item in (new.key, key, replaced)):
        return None
    if not can_replace(new.cards.get(new.key), new.cards.get(replaced)):
        return None
    found = new.twin([key])
    if found is None:
        return None
    twin, tags = found
    count = min(line.count, new.copies)
    made = (
        Line.card(Side.REMOVE, replaced, count),
        Line.card(Side.ADD, new.key, count, replaced),
    )
    return Reason(rule, tags, twin, made)


def _rule_reason(rule: Rule, new: _NewCard) -> Reason | None:
    find = _equipment_reason if new.equipment else _deck_reason
    found = (find(rule, line, new) for line in rule.lines)
    return next((reason for reason in found if reason is not None), None)


def _names(rule: Rule, key: CardKey) -> bool:
    return any(line.key == key for line in rule.lines)


def _holds(result: MatchupResult, key: CardKey) -> bool:
    config = result.resolved.config
    return config.match_deck[key] > 0 or key in config.loadout.items


def sideboard(
    decklist: DeckList, cards: CardDatabase, choice: LoadoutChoice | None
) -> Counter[CardKey]:
    """Return the sideboard of the unchanged deck, spare equipment included.

    ``choice`` is the saved default loadout choice. Without the one it needs, no
    equipment counts as spare.
    """
    derived = derive_default(decklist.default_loadout, cards, decklist.hero, choice)
    spares = derived.spares if isinstance(derived, DerivedLoadout) else ()
    return decklist.side_cards + decklist.side_equipment + Counter(spares)


def _belongs_elsewhere(rule: Rule, matchup: Matchup, inputs: DeckInputs) -> bool:
    """Whether the hero rule is off in ``matchup`` and on in another of its plans."""
    return not matchup.is_enabled(rule) and any(
        other.is_enabled(rule)
        for other in inputs.hero_plans(matchup.hero)
        if other.key != matchup.key
    )


def new_card_matches(
    inputs: DeckInputs,
    results: Sequence[MatchupResult],
    cards: CardDatabase,
    key: CardKey,
    dismissed: Collection[PlanKey] = (),
) -> tuple[PlanMatch, ...]:
    """Return the matchups of ``results`` to suggest for ``key``, in their order.

    ``results`` are resolved from ``inputs`` (their synced tags are used).
    ``dismissed`` are the matchups the card was dismissed for. A card that is not in
    the sideboard matches nothing.
    """
    decklist = inputs.decklist
    deck_copies = decklist.side_cards[key]
    copies = sideboard(decklist, cards, inputs.loadout_choice)[key]
    if not copies:
        return ()
    pool = decklist.default_loadout + decklist.side_equipment
    matches = []
    for result in results:
        matchup = result.matchup
        hero = matchup.hero
        if (
            matchup.archived
            or (parse_target(hero.name) is None and hero not in cards)
            or matchup.key in dismissed
            or _holds(result, key)
            or any(
                _names(rule, key)
                for rule in matchup.hero_rules(inputs.rules)
                if not _belongs_elsewhere(rule, matchup, inputs)
            )
        ):
            continue
        new = _NewCard(
            key, copies, not deck_copies, decklist.hero, pool, result.tags, cards
        )
        general, own = applicable_rules(inputs.rules, matchup, result.tags, cards)
        reasons = tuple(
            reason
            for rule in (*general, *own)
            if (reason := _rule_reason(rule, new)) is not None
        )
        if reasons:
            matches.append(PlanMatch(matchup.key, reasons))
    return tuple(matches)
