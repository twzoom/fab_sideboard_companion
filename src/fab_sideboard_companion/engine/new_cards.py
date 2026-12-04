"""Matchups to suggest for a new sideboard card (#130).

``new_card_matches`` is pure: it reads resolved matchups and returns, per
matchup, why its rules could use the card. It changes and stores nothing.

A matchup's enabled rules that apply to it (general before hero, each in rule
order) give at most one ``Reason`` each, from the rule's first matching action:

* a deck card: a tag swap whose add tag the card has (role or inferred), or a
  concrete swap or add that brings in a card sharing a role tag with it (of
  several, the first in ``CardKey`` order);
* equipment or a weapon: a zone, hands or modular action naming an item that
  shares a role tag with it, where the new item can take that item's place.

The sideboard is ``DeckList.side_cards`` and ``side_equipment`` plus the spares
of the default loadout (arena equipment nobody wears, ``sideboard``).

``Reason.action`` is what a new hero rule would start from. A matchup is left
out when it is archived, its hero is not in the card data, the card was
dismissed for it, its deck or loadout already holds the card, or one of its hero
rules (switched off or not) names the card.
"""

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, assert_never

from fab_sideboard_companion.domain.loadout import (
    DerivedLoadout,
    Loadout,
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
)
from fab_sideboard_companion.domain.targets import parse_target
from fab_sideboard_companion.engine.matching import applicable_rules

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.loadout import LoadoutChoice
    from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
    from fab_sideboard_companion.domain.rules import Action, Rule
    from fab_sideboard_companion.domain.tags import DeckTags
    from fab_sideboard_companion.engine.deck_resolution import (
        DeckInputs,
        MatchupResult,
    )


@dataclass(frozen=True)
class Reason:
    """Why ``rule`` could use the new card.

    ``twin`` is the named card sharing the role ``tags`` with it, ``None`` for a
    tag swap (``tags`` is then its add tag). ``action`` brings the new card in.
    """

    rule: Rule
    tags: tuple[str, ...]
    twin: CardKey | None
    action: Action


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


def _brought_in(count: int, new: _NewCard) -> ConcreteSwap:
    return ConcreteSwap.of(ins={new.key: min(count, new.copies)})


def _deck_reason(rule: Rule, action: Action, new: _NewCard) -> Reason | None:
    match action:
        case TagSwap():
            if new.key not in new.tags.ranking(action.add_tag).order:
                return None
            return Reason(rule, (action.add_tag,), None, _brought_in(action.count, new))
        case ConcreteSwap():
            counts = action.in_counts
        case AddCut():
            counts = {action.key: action.delta} if action.delta > 0 else {}
        case ZoneChange() | HandsChange() | ModularChange():
            return None
        case _:
            assert_never(action)
    found = new.twin(counts)
    if found is None:
        return None
    twin, tags = found
    return Reason(rule, tags, twin, _brought_in(counts[twin], new))


def _hands(action: HandsChange, twin: CardKey, new: _NewCard) -> HandsChange | None:
    """Return ``action`` with one ``twin`` replaced, else the new item alone.

    Only a setup the decklist can supply counts (the rule may name a card that
    left it, or the new item once already), and that the hero can hold.
    """
    items = list(action.items)
    items[items.index(twin)] = new.key
    for hands in (tuple(items), (new.key,)):
        # Supply first: ``validate`` raises on a card gone from the card data.
        if Counter(hands) <= new.equipment_pool and not validate(
            Loadout(hands=hands), new.cards, new.hero
        ):
            return HandsChange(items=hands)
    return None


def _equipment_reason(rule: Rule, action: Action, new: _NewCard) -> Reason | None:
    card = new.cards.get(new.key)
    match action:
        case ZoneChange():
            named = () if action.item is None else (action.item,)
            fits = card.hand_use is None and card.equip_zone is action.zone
        case HandsChange():
            named = action.items
            fits = card.hand_use is not None
        case ModularChange():
            named = (action.item,) if action.wear else ()
            fits = is_zoneless_modular(card)
        case ConcreteSwap() | AddCut() | TagSwap():
            return None
        case _:
            assert_never(action)
    found = new.twin(named) if fits else None
    if found is None:
        return None
    twin, tags = found
    made: Action | None
    if isinstance(action, HandsChange):
        made = _hands(action, twin, new)
    elif isinstance(action, ZoneChange):
        made = ZoneChange(zone=action.zone, item=new.key)
    else:
        made = ModularChange(
            item=new.key, wear=True, count=min(action.count, new.copies)
        )
    return None if made is None else Reason(rule, tags, twin, made)


def _rule_reason(rule: Rule, new: _NewCard) -> Reason | None:
    find = _equipment_reason if new.equipment else _deck_reason
    found = (find(rule, action, new) for action in rule.actions)
    return next((reason for reason in found if reason is not None), None)


def _named(action: Action) -> tuple[CardKey, ...]:
    """Return the cards ``action`` names."""
    match action:
        case ConcreteSwap():
            return (*action.out_counts, *action.in_counts)
        case AddCut():
            return (action.key,)
        case ModularChange():
            return (action.item,)
        case ZoneChange():
            return () if action.item is None else (action.item,)
        case HandsChange():
            return action.items
        case TagSwap():
            return ()
        case _:
            assert_never(action)


def _names(rule: Rule, key: CardKey) -> bool:
    return any(key in _named(action) for action in rule.actions)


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
