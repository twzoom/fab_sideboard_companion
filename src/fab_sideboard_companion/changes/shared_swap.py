"""Share one card's swap with chosen matchups as one general rule.

``share_swap`` stores "+N card" (or "-N card") as a *shared swap*
(``domain.rules.shared_swap_line``): a general rule with that one line whose
condition lists the chosen plans' heroes. The count is relative to the default
configuration. Owner decisions:

* A shared swap of the same line is reused; its heroes become exactly the
  chosen ones, and a rule left with no hero is deleted.
* A chosen hero's unchosen plans get the rule switched off.
* Another shared swap of the same card stops in the chosen plans: the hero
  leaves its list when all its plans are chosen, else it is switched off there.
* The chosen plans' hero lines of the card go (a general rule naming a card a
  hero rule names is skipped whole). A hero rule on in an unchosen plan too
  stays for those; the chosen ones switch it off and get a copy without the line.
* Other general rules naming the card are switched off in the chosen plans, so
  they get exactly the shared swap.

Deck cards only (no equipment); nothing is previewed. Functions flush, never
commit (conventions of ``store/repo.py``).
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.rules import (
    GENERAL,
    MAX_COUNT,
    Condition,
    Line,
    Rule,
    Side,
    extend_acks,
    new_rule_id,
    rule_order,
    shared_swap_line,
)
from fab_sideboard_companion.domain.targets import TargetKind, parse_target
from fab_sideboard_companion.engine.deck_resolution import sync_tags
from fab_sideboard_companion.engine.matching import applicable_rules, protected_set
from fab_sideboard_companion.store import plans, resolution

if TYPE_CHECKING:
    from collections.abc import Collection

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
    from fab_sideboard_companion.engine.deck_resolution import DeckInputs
    from fab_sideboard_companion.store.models import Deck


class SharedSwapError(ValueError):
    """The swap can't be shared, with the reason to show; nothing was written."""


def _line(inputs: DeckInputs, key: CardKey, change: int) -> Line:
    """Return the shared line, or refuse a change the decklist rules out."""
    main = inputs.decklist.main[key]
    side = inputs.decklist.side_cards[key]
    if not main + side:
        msg = f"{key} is not a deck card of this deck"
    elif not change or abs(change) > MAX_COUNT:
        msg = f"A shared swap moves 1 to {MAX_COUNT} copies, not {change}"
    elif change > side:
        msg = f"The deck has only {side} of {key} in the sideboard"
    elif -change > main:
        msg = f"The deck has only {main} of {key} in the main deck"
    elif change < 0 and key in inputs.tags.core:
        msg = f"{key} is tagged core, so it is never cut: remove the tag first"
    else:
        return Line.card(Side.ADD if change > 0 else Side.REMOVE, key, abs(change))
    raise SharedSwapError(msg)


@dataclass
class _Share:
    """The deck's rules and plans as sharing leaves them, before writing."""

    inputs: DeckInputs
    cards: CardDatabase
    key: CardKey
    line: Line
    """The shared line: ``key`` brought in or cut."""
    chosen: frozenset[PlanKey]
    rules: dict[str, Rule] = field(default_factory=dict)
    matchups: dict[PlanKey, Matchup] = field(default_factory=dict)
    copies: list[tuple[str, Rule]] = field(default_factory=list)
    deleted: set[str] = field(default_factory=set)
    new: Rule | None = None

    def __post_init__(self) -> None:
        self.rules = {r.id: r for r in sorted(self.inputs.rules, key=rule_order)}
        self.matchups = {m.key: m for m in self.inputs.all_matchups}

    @property
    def heroes(self) -> frozenset[CardKey]:
        return frozenset(plan.hero for plan in self.chosen)

    def plans_of(self, hero: CardKey) -> list[Matchup]:
        return [m for m in self.matchups.values() if m.hero == hero]

    def set_off(self, plan: PlanKey, rule_id: str, *, off: bool) -> None:
        matchup = self.matchups[plan]
        disabled = matchup.disabled_rule_ids
        disabled = disabled | {rule_id} if off else disabled - {rule_id}
        self.matchups[plan] = matchup.replace(disabled_rule_ids=disabled)

    def delete(self, rule_id: str) -> None:
        del self.rules[rule_id]
        self.deleted.add(rule_id)
        for plan in self.matchups:
            self.set_off(plan, rule_id, off=False)

    def check_chosen(self) -> None:
        for plan in sorted(self.chosen):
            if plan not in self.matchups:
                msg = f"This deck has no matchup {plan}"
                raise SharedSwapError(msg)
            target = parse_target(plan.hero.name)
            if target is not None and target.kind is TargetKind.NAME:
                msg = f"Pick a hero for {target.title} first: no shared swap names it"
                raise SharedSwapError(msg)

    def shared_swaps(self) -> list[Rule]:
        """Return the shared swaps of the card, in rule order."""
        return [
            r
            for r in self.rules.values()
            if r.hero is None
            and (line := shared_swap_line(r)) is not None
            and line.key == self.key
        ]

    def unlist(self, rule: Rule, heroes: frozenset[CardKey]) -> None:
        """Take ``heroes`` off the listing ``rule``; delete it when none is left."""
        for hero in heroes:
            for matchup in self.plans_of(hero):
                self.set_off(matchup.key, rule.id, off=False)
        condition = rule.condition
        left = frozenset() if condition is None else condition.heroes - heroes
        if left:
            self.rules[rule.id] = rule.replace(condition=Condition(heroes=left))
        else:
            self.delete(rule.id)

    def stop_others(self, reused: Rule | None) -> None:
        """Stop the card's other shared swaps in the chosen plans."""
        for rule in self.shared_swaps():
            if rule is reused or rule.condition is None:
                continue
            gone = set()
            for hero in sorted(rule.condition.heroes & self.heroes):
                hero_plans = self.plans_of(hero)
                if all(m.key in self.chosen for m in hero_plans):
                    gone.add(hero)
                    continue
                for matchup in hero_plans:
                    if matchup.key in self.chosen:
                        self.set_off(matchup.key, rule.id, off=True)
            if gone:
                self.unlist(rule, frozenset(gone))

    def strip_hero_lines(self) -> None:
        """Take the card's lines out of the chosen plans' hero rules."""
        touched = {
            rule.id: (rule, plan.hero)
            for plan in sorted(self.chosen)
            for rule in self.matchups[plan].hero_rules(self.rules.values())
            if self.matchups[plan].is_enabled(rule)
            and any(line.key == self.key for line in rule.lines)
        }
        for rule, hero in sorted(
            touched.values(), key=lambda pair: rule_order(pair[0])
        ):
            on = [m.key for m in self.plans_of(hero) if m.is_enabled(rule)]
            lines = tuple(line for line in rule.lines if line.key != self.key)
            if set(on) <= self.chosen:
                if lines:
                    self.rules[rule.id] = rule.replace(lines=lines)
                else:
                    self.delete(rule.id)
                continue
            mine = {plan for plan in on if plan in self.chosen}
            for plan in mine:
                self.set_off(plan, rule.id, off=True)
            if lines:
                copy = rule.replace(id=new_rule_id(), lines=lines)
                self.rules[copy.id] = copy
                self.copies.append((rule.id, copy))
                for matchup in self.plans_of(hero):
                    self.set_off(matchup.key, copy.id, off=matchup.key not in mine)

    def check_protection(self) -> None:
        """Refuse a chosen plan whose hero rules would still skip the shared swap."""
        decklist = self.inputs.decklist
        tags = sync_tags(self.inputs.tags, decklist, self.cards)
        for plan in sorted(self.chosen):
            matchup = self.matchups[plan]
            remaining = [
                r
                for r in matchup.hero_rules(self.rules.values())
                if matchup.is_enabled(r)
            ]
            protected = protected_set(remaining, tags, self.cards)
            locked = protected.adds if self.line.side is Side.ADD else protected.cuts
            if self.key in locked:
                msg = (
                    f"Against {plan}, a tag line of its own rules picks {self.key}, "
                    "so the shared swap would be skipped there"
                )
                raise SharedSwapError(msg)

    def place(self, reused: Rule | None) -> str | None:
        """Store the shared swap's heroes and switch it on and off per plan."""
        heroes = self.heroes
        if reused is not None and not heroes:
            self.delete(reused.id)
            return None
        if not heroes:
            return None
        condition = Condition(heroes=heroes)
        if reused is not None:
            rule = reused.replace(condition=condition)
        else:
            rule = Rule(
                id=new_rule_id(),
                scope=GENERAL,
                condition=condition,
                lines=(self.line,),
                priority=0,
            )
            self.new = rule
        self.rules[rule.id] = rule
        for matchup in list(self.matchups.values()):
            off = matchup.hero in heroes and matchup.key not in self.chosen
            self.set_off(matchup.key, rule.id, off=off)
        return rule.id

    def stop_naming(self, rule_id: str | None) -> None:
        """Switch off, in the chosen plans, other general rules naming the card."""
        for plan in sorted(self.chosen):
            general, _ = applicable_rules(
                self.rules.values(), self.matchups[plan], self.inputs.tags, self.cards
            )
            for rule in general:
                if rule.id != rule_id and any(
                    line.key == self.key for line in rule.lines
                ):
                    self.set_off(plan, rule.id, off=True)

    def write(self, session: Session, deck: Deck) -> None:
        """Store what changed: rules, copies, pair acks, plans, deletions."""
        before = {r.id: r for r in self.inputs.rules}
        added = {copy.id for _, copy in self.copies}
        if self.new is not None:
            added.add(self.new.id)
        for rule_id, rule in self.rules.items():
            if rule_id not in added and before.get(rule_id) != rule:
                plans.save_rule(session, deck, rule)
        if self.new is not None:
            plans.add_rule_last(session, deck, self.new)
        for origin, copy in self.copies:
            plans.add_rule_after(session, deck, origin, copy)
        pairs = ((origin, copy.id) for origin, copy in self.copies)
        acks = extend_acks(self.inputs.pair_acks, pairs) - self.inputs.pair_acks
        for pair in sorted(acks, key=lambda p: (p.first, p.second)):
            plans.acknowledge_pair(session, deck, pair)
        old = {m.key: m for m in self.inputs.all_matchups}
        for plan, matchup in self.matchups.items():
            if matchup.disabled_rule_ids != old[plan].disabled_rule_ids:
                plans.save_matchup(session, deck, matchup)
        for rule_id in sorted(self.deleted & before.keys()):
            plans.delete_rule(session, deck, rule_id)


@dataclass(frozen=True, slots=True)
class ShareTarget:
    """The deck to share a swap in: ``cards`` is its card data version."""

    session: Session
    cards: CardDatabase
    deck: Deck


def share_swap(
    target: ShareTarget, key: CardKey, change: int, chosen: Collection[PlanKey]
) -> str | None:
    """Share ``change`` copies of the deck card ``key`` with the ``chosen`` plans; flush.

    ``change`` is relative to the default configuration: positive brings
    copies in, negative cuts them. No chosen plan removes the shared swap.

    Returns:
        The shared swap's rule id; ``None`` when no rule is left.

    Raises:
        SharedSwapError: ``key`` is no deck card, ``change`` is out of range or
            cuts a ``core`` card, a chosen plan is unknown or has no hero, or a
            plan's own tag lines would keep skipping the swap.
        ValueError: the deck is not saved yet.

    """
    deck = target.deck
    if deck.id is None:
        msg = "The deck must be saved first"
        raise ValueError(msg)
    inputs = resolution.load_inputs(target.session, deck.id, target.cards)
    line = _line(inputs, key, change)
    share = _Share(inputs, target.cards, key, line, frozenset(chosen))
    share.check_chosen()
    reused = next((r for r in share.shared_swaps() if r.lines == (line,)), None)
    share.stop_others(reused)
    share.strip_hero_lines()
    share.check_protection()
    rule_id = share.place(reused)
    share.stop_naming(rule_id)
    share.write(target.session, deck)
    return rule_id


__all__ = ["ShareTarget", "SharedSwapError", "share_swap"]
