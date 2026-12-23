"""Set a card's copies or the worn equipment of one plan, without writing a rule.

``set_copies`` and ``set_equipment`` fix the wanted result first (the plan as it
resolves now, with the one change) and then find the lines of the plan's *own
rule*, a hero rule on in this plan only, that resolve to exactly that. Nothing is
written unless the resolved result is the wanted one.

How the lines are found (``_Edit.find``):

* The own rule runs last of the hero's rules, so its lines are the difference
  between the configuration before it and the wanted one. They protect their
  cards from general rules, which changes the configuration before it, so
  ``_Edit.settle`` repeats until the lines stay the same.
* First only the edited card's line changes (``one_card``, ``swaps_only``), so
  the rule's other lines stay as they are, tag lines too. When that can't give
  the result (a general rule with a protected card is skipped whole, so its
  other cards would move), all lines are written anew (``everything``).
* Shared hero rules that touch the edited card are switched off in the plan
  first and what they did goes into the own rule; other plans keep the rule.
* A general rule is switched off in the plan only when no line gives the result
  (owner decision): setting a card back to the default that a general rule moves
  it away from leaves nothing to write a line about.

Functions flush, never commit (conventions of ``store/repo.py``).
"""

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from fab_sideboard_companion.changes.config_lines import lines_between, same_config
from fab_sideboard_companion.domain.loadout_pairs import pair_loadouts
from fab_sideboard_companion.domain.rule_pairs import Swap, pair_problems, split_lines
from fab_sideboard_companion.domain.rules import (
    MAX_PRIORITY,
    HeroScope,
    Line,
    Rule,
    Side,
    new_rule_id,
    rule_order,
)
from fab_sideboard_companion.engine.actions import NOT_FULLY_APPLIED
from fab_sideboard_companion.engine.config import ActionContext
from fab_sideboard_companion.engine.deck_resolution import resolve_deck_matchup
from fab_sideboard_companion.engine.loadout_actions import apply_swap
from fab_sideboard_companion.store import plans, resolution

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Callable, Iterable, Iterator

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
    from fab_sideboard_companion.engine.config import Configuration
    from fab_sideboard_companion.engine.deck_resolution import (
        DeckInputs,
        MatchupResult,
    )
    from fab_sideboard_companion.engine.matchup import ResolvedMatchup
    from fab_sideboard_companion.store.models import Deck

type _Lines = tuple[Line, ...]

type _Writer = Callable[[Configuration | None], _Lines | None]
"""Returns the own rule's lines for the configuration before it, or the lines to
start from (given ``None``); ``None`` when no lines can do it."""


class PlanEditError(ValueError):
    """The edit is refused, with the reason to show; nothing was written."""


@dataclass(frozen=True, slots=True)
class EditTarget:
    """The plan to edit and what editing it reads.

    ``cards`` is the card data of the deck's ``card_db_version``; ``today`` the
    system date.
    """

    session: Session
    cards: CardDatabase
    deck: Deck
    plan: PlanKey
    today: dt.date


@dataclass(frozen=True, slots=True)
class _Found:
    """Own-rule lines that reach the goal, with the rules to switch off."""

    lines: _Lines
    off: frozenset[str]
    stacks: bool
    """Whether they raise a stacking warning the plan didn't have."""
    fails: bool
    """Whether a rule that applied in full before no longer can."""


@dataclass(frozen=True, slots=True)
class _Edit:
    """One edit: the plan as it is, its own rule and the wanted result."""

    inputs: DeckInputs
    cards: CardDatabase
    today: dt.date
    now: MatchupResult
    own: Rule | None
    touched: frozenset[CardKey]
    """The cards the edit is about."""
    goal: Configuration

    @property
    def matchup(self) -> Matchup:
        return self.now.matchup

    def others(self) -> list[Rule]:
        """Return the deck's rules without the own rule."""
        own = None if self.own is None else self.own.id
        return [rule for rule in self.inputs.rules if rule.id != own]

    def rule(self, lines: _Lines, new_id: str) -> Rule:
        """Return the own rule with ``lines``, last of the hero's rules."""
        hero_rules = self.matchup.hero_rules(self.others())
        last = max((r.priority for r in hero_rules), default=-1)
        priority = min(last + 1, MAX_PRIORITY)
        if self.own is not None:
            return self.own.replace(lines=lines, priority=priority)
        scope = HeroScope(hero=self.matchup.hero)
        return Rule(id=new_id, scope=scope, lines=lines, priority=priority)

    def resolve(
        self, rule: Rule | None, off: frozenset[str]
    ) -> tuple[MatchupResult, Configuration]:
        """Resolve with ``rule`` as own rule; also return the state before it."""
        rules = self.others() + ([] if rule is None else [rule])
        matchup = self.matchup.replace(
            disabled_rule_ids=self.matchup.disabled_rule_ids | off
        )
        state = replace(self.inputs, rules=tuple(rules))
        found = resolve_deck_matchup(state, matchup, self.cards, today=self.today)
        before = found.resolved.config
        for applied in found.resolved.applied:
            if rule is not None and applied.rule_id == rule.id:
                before = applied.before
        return found, before

    def settle(self, write: _Writer, off: frozenset[str]) -> _Found | None:
        """Repeat ``write`` until the lines stay the same; ``None``: goal missed."""
        new_id = new_rule_id()
        seen: set[_Lines] = set()
        lines = write(None)
        while lines is not None and lines not in seen:
            seen.add(lines)
            rule = self.rule(lines, new_id) if lines else None
            if rule is not None and pair_problems(rule, self.cards):
                return None
            found, before = self.resolve(rule, off)
            wanted = write(before)
            # Lines that stay the same did exactly what they say: a line that
            # can't be applied is never part of what is wanted.
            if wanted == lines and same_config(found.resolved.config, self.goal):
                return self.found(lines, off, found.resolved)
            lines = wanted
        return None

    def found(self, lines: _Lines, off: frozenset[str], new: ResolvedMatchup) -> _Found:
        """Return what reached the goal, compared with the plan as it was."""
        old = self.now.resolved
        pairs = {s.pair for s in old.stacking}
        stacks = any(s.pair not in pairs for s in new.stacking)
        fails = any(
            flag.code == NOT_FULLY_APPLIED and flag not in old.config.flags
            for flag in new.config.flags
        )
        return _Found(lines, off, stacks, fails)

    def find(self, write: _Writer) -> _Found | None:
        """Return the lines that reach the goal with the fewest rules off.

        With the same rules off: lines without a new stacking warning first,
        then no lines at all (no rule is left), then those of ``write``. Lines
        that keep another rule from applying in full are the last resort.
        """
        last_resort = None
        for off in self.switched_off():
            tries = (self.settle(w, off) for w in (write, self.everything))
            found = [f for f in tries if f is not None]
            whole = [f for f in found if not f.fails]
            if whole:
                return min(whole, key=lambda f: (f.stacks, bool(f.lines)))
            last_resort = last_resort or next(iter(found), None)
        return last_resort

    def switched_off(self) -> Iterator[frozenset[str]]:
        """Yield the rules to switch off: the shared ones, then general ones too.

        First the general rules that only run because something is off now, then
        those that share cards with the edit, then those that share cards with
        them (the own rule now has to make their changes), then all that ran.
        """
        off = self.shared_rules()
        yield off
        # Without the own rule: it may be what skips a general rule now.
        bare, _ = self.resolve(None, off)
        general = {r.id for r in self.inputs.rules if r.hero is None}
        were = {a.rule_id for a in self.now.resolved.applied}
        ran = [
            a
            for a in (*self.now.resolved.applied, *bare.resolved.applied)
            if a.rule_id in general
        ]
        cards = set(self.touched)
        more = {a.rule_id for a in ran} - were
        while True:
            if not more <= off:
                off |= more
                yield off
            hit = [a for a in ran if not cards.isdisjoint(a.cards)]
            more = {a.rule_id for a in hit}
            grown = cards.union(*(a.cards for a in hit))
            if grown == cards and more <= off:
                break
            cards = grown
        everything = off | {a.rule_id for a in ran}
        if everything != off:
            yield everything

    def shared_rules(self) -> frozenset[str]:
        """Return the hero rules, on in other plans too, that touch the cards."""
        rules = {r.id: r for r in self.matchup.hero_rules(self.inputs.rules)}
        return frozenset(
            a.rule_id
            for a in self.now.resolved.applied
            if a.rule_id in rules
            and not self.touched.isdisjoint(a.cards)
            and not _only_here(rules[a.rule_id], self.inputs, self.matchup)
        )

    def everything(self, before: Configuration | None) -> _Lines | None:
        """Write every line anew (a ``_Writer``)."""
        if before is None:
            return ()
        lines, unpaired = lines_between(self.goal, before, self.cards)
        return None if unpaired else tuple(lines)

    def one_card(self, key: CardKey, before: Configuration | None) -> _Lines:
        """Write only the line of the deck card ``key`` (a ``_Writer``)."""
        lines = () if self.own is None else self.own.lines
        kept = tuple(line for line in lines if line.key != key)
        if before is None:
            return kept
        delta = self.goal.match_deck[key] - before.match_deck[key]
        if not delta:
            return kept
        side = Side.ADD if delta > 0 else Side.REMOVE
        return (*kept, Line.card(side, key, abs(delta)))

    def swaps_only(self, before: Configuration | None) -> _Lines | None:
        """Write only the equipment swaps (a ``_Writer``)."""
        kept = () if self.own is None else split_lines(self.own, self.cards).deck
        if before is None:
            return kept
        paired = pair_loadouts(before.loadout, self.goal.loadout, self.cards)
        return None if paired.unpaired else (*kept, *paired.lines)


def _only_here(rule: Rule, inputs: DeckInputs, matchup: Matchup) -> bool:
    """Whether no other plan of the hero has the hero rule ``rule`` on."""
    return not any(
        plan.is_enabled(rule)
        for plan in inputs.hero_plans(matchup.hero)
        if plan.key != matchup.key
    )


def _own_rule(inputs: DeckInputs, matchup: Matchup) -> Rule | None:
    """Return the last rule that is on in this plan only, ``None`` without one."""
    mine = [
        rule
        for rule in matchup.hero_rules(inputs.rules)
        if matchup.is_enabled(rule) and _only_here(rule, inputs, matchup)
    ]
    return max(mine, key=rule_order, default=None)


def _deck_id(target: EditTarget) -> int:
    if target.deck.id is None:
        msg = "The deck must be saved first"
        raise ValueError(msg)
    return target.deck.id


def _resolved(target: EditTarget) -> MatchupResult:
    """Resolve the plan as stored."""
    try:
        return resolution.resolve_matchup(
            target.session,
            _deck_id(target),
            target.plan,
            target.cards,
            today=target.today,
        )
    except plans.MatchupNotFoundError as error:
        msg = f"This deck has no matchup {target.plan}"
        raise PlanEditError(msg) from error


def _edit(target: EditTarget, touched: Iterable[CardKey]) -> _Edit:
    """Return the edit of ``touched``, its goal still the plan as it is."""
    now = _resolved(target)
    inputs = resolution.load_inputs(target.session, _deck_id(target), target.cards)
    return _Edit(
        inputs=inputs,
        cards=target.cards,
        today=target.today,
        now=now,
        own=_own_rule(inputs, now.matchup),
        touched=frozenset(touched),
        goal=now.resolved.config,
    )


def _apply(target: EditTarget, edit: _Edit, write: _Writer, what: str) -> MatchupResult:
    """Find the lines, store them and return the plan as stored."""
    found = edit.find(write)
    if found is None:
        # No known input gets here; a goal the rules can't reach is never written.
        msg = f"Can't {what} here: the matchup's rules don't allow it"
        raise PlanEditError(msg)
    session, deck, own = target.session, target.deck, edit.own
    if found.off:
        off = edit.matchup.disabled_rule_ids | found.off
        plans.save_matchup(session, deck, edit.matchup.replace(disabled_rule_ids=off))
    if found.lines and own is None:
        rule = edit.rule(found.lines, new_rule_id())
        plans.add_hero_rule(session, deck, rule, target.plan)
    elif found.lines and own is not None:
        plans.add_rule_last(session, deck, own.replace(lines=found.lines))
    elif own is not None:
        plans.delete_rule(session, deck, own.id)
    return _resolved(target)


def _check_copies(edit: _Edit, key: CardKey, count: int) -> None:
    """Refuse a count the decklist or the ``core`` lock rules out."""
    main = edit.inputs.decklist.main[key]
    total = main + edit.inputs.decklist.side_cards[key]
    if not total:
        msg = f"{key} is not a deck card of this deck"
    elif count < 0:
        msg = f"{key} can't have fewer than 0 copies"
    elif count > total:
        msg = f"The deck has only {total} of {key}"
    elif key in edit.now.tags.core and count < main:
        msg = f"{key} is tagged core, so it is never cut: remove the tag first"
    else:
        return
    raise PlanEditError(msg)


def set_copies(target: EditTarget, key: CardKey, count: int) -> MatchupResult:
    """Make the plan play ``count`` copies of the deck card ``key``; flush.

    Returns:
        The plan resolved as it is stored now.

    Raises:
        PlanEditError: the deck has no such plan or card, ``count`` is out of
            range, the card is ``core`` or the plan's rules don't allow it.
        LoadoutChoiceNeededError: the default loadout needs a choice.
        ValueError: ``target.cards`` is another card data version than the deck's.

    """
    edit = _edit(target, [key])
    _check_copies(edit, key, count)
    config = edit.goal
    if config.match_deck[key] == count:
        return edit.now
    goal = config.with_match_deck({**config.match_deck, key: count})
    edit = replace(edit, goal=goal)
    return _apply(
        target, edit, lambda before: edit.one_card(key, before), f"play {count} {key}"
    )


def _swapped(
    now: MatchupResult,
    decklist: DeckList,
    cards: CardDatabase,
    worn: CardKey,
    replacement: CardKey,
) -> Configuration:
    """Return the plan's configuration with ``replacement`` in place of ``worn``."""
    config = now.resolved.config
    if worn not in config.loadout.items:
        msg = f"{worn} isn't worn in this matchup"
        raise PlanEditError(msg)
    if not (decklist.default_loadout + decklist.side_equipment)[replacement]:
        msg = f"{replacement} is not in the deck's equipment"
        raise PlanEditError(msg)
    removed = Line.card(Side.REMOVE, worn, 1)
    swap = Swap(worn, removed, (Line.card(Side.ADD, replacement, 1, worn),))
    problem = swap.problem(cards)
    if problem is not None:
        msg = f"{problem}: only an item of the same slot can"
        raise PlanEditError(msg)
    ctx = ActionContext(decklist, cards, now.tags, "The swap", "")
    swapped = apply_swap(config, swap, ctx)
    refused = [f.message for f in swapped.flags if f not in config.flags]
    if swapped.loadout == config.loadout and refused:
        raise PlanEditError("; ".join(refused))
    return swapped


def set_equipment(
    target: EditTarget, worn: CardKey, replacement: CardKey
) -> MatchupResult:
    """Make the plan wear ``replacement`` in place of one ``worn``; flush.

    Returns:
        The plan resolved as it is stored now.

    Raises:
        PlanEditError: the deck has no such plan, ``worn`` isn't worn,
            ``replacement`` isn't the deck's or doesn't fit the slot, or the
            plan's rules don't allow it.
        LoadoutChoiceNeededError: the default loadout needs a choice.
        ValueError: ``target.cards`` is another card data version than the deck's.

    """
    edit = _edit(target, [worn, replacement])
    goal = _swapped(edit.now, edit.inputs.decklist, edit.cards, worn, replacement)
    if goal.loadout == edit.goal.loadout:
        return edit.now
    edit = replace(edit, goal=goal)
    return _apply(target, edit, edit.swaps_only, f"wear {replacement}")


def equipment_options(target: EditTarget) -> dict[CardKey, tuple[CardKey, ...]]:
    """Return, for each worn item, the deck equipment ``set_equipment`` accepts for it.

    The check is the one ``set_equipment`` makes (same slot, hands, modular), so
    no offered item is refused. Nothing is written.

    Raises:
        PlanEditError: the deck has no such plan.
        LoadoutChoiceNeededError: the default loadout needs a choice.
        ValueError: ``target.cards`` is another card data version than the deck's.

    """
    edit = _edit(target, ())
    return options_of(edit.now, edit.inputs.decklist, edit.cards)


def options_of(
    now: MatchupResult, decklist: DeckList, cards: CardDatabase
) -> dict[CardKey, tuple[CardKey, ...]]:
    """Return ``equipment_options`` of the resolved plan ``now``, without the store.

    They depend on the worn loadout only, for one deck and card data.
    """
    candidates = sorted({*decklist.default_loadout, *decklist.side_equipment})
    options: dict[CardKey, tuple[CardKey, ...]] = {}
    for worn in dict.fromkeys(now.resolved.config.loadout.items):
        fits: list[CardKey] = []
        for replacement in candidates:
            if replacement == worn:
                continue
            try:
                _swapped(now, decklist, cards, worn, replacement)
            except PlanEditError:
                continue
            fits.append(replacement)
        options[worn] = tuple(fits)
    return options


__all__ = [
    "EditTarget",
    "PlanEditError",
    "equipment_options",
    "options_of",
    "set_copies",
    "set_equipment",
]
