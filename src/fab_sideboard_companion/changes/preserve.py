"""Preserve: freeze what the preserved causes would have changed (spec "How Preserve works").

Pure, like ``causes`` and ``breaks``: ``preserve`` takes the inputs and result
of ``causes.analyze`` and the choices of the review, and returns per matchup
the rules to switch off and the concrete rules to add, never touching a store.

Per matchup with at least one Preserve choice:

1. The target is the matchup resolved against ``new`` with every preserved
   cause undone (followed causes stay). Every resolution here uses the stored
   tags synced to the OLD decklist, like ``analyze``.
2. Each pass resolves ``new`` with the frozen rules so far. Equal to the
   target (match deck and loadout): reached. Else every rule of the matchup
   whose result differs from its result in the target's resolution is
   switched off (a result is the match-deck and loadout change the rule made).
3. The difference between the target and the resolution without those rules
   is frozen as ONE new hero rule that runs last: add/cut actions for the
   deck, then loadout actions (modular removals, zones, hands, modular
   wear). A tag rule's picks in the target thereby become concrete.
4. The next pass starts. From the second pass on, a pass that switches off no
   new rule (or has nothing to freeze) ends with an ERROR on the matchup:
   ``reached`` is False and ``error`` holds the flag. Targets no rule can
   reach (a core card to cut, a zone-less modular item in a slot) end there.

A frozen rule that touches cards other rules touch can raise stacking
Warnings; the matchup then needs attention until they are acknowledged.
"""

from collections import Counter
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from fab_sideboard_companion.changes.causes import Choice, undo_causes
from fab_sideboard_companion.domain.enums import EquipZone, FlagLevel
from fab_sideboard_companion.domain.flags import Flag
from fab_sideboard_companion.domain.rules import (
    MAX_PRIORITY,
    AddCut,
    HandsChange,
    HeroScope,
    ModularChange,
    Rule,
    ZoneChange,
    new_rule_id,
)
from fab_sideboard_companion.engine.deck_resolution import (
    resolve_deck_matchup,
    sync_tags,
)

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Callable, Mapping

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.changes.breaks import BreakReport
    from fab_sideboard_companion.changes.causes import Cause, ReviewAnalysis
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
    from fab_sideboard_companion.domain.rules import Action
    from fab_sideboard_companion.engine.config import Configuration
    from fab_sideboard_companion.engine.deck_resolution import (
        DeckInputs,
        MatchupResult,
    )
    from fab_sideboard_companion.engine.resolve import AppliedRule

NO_PROGRESS = "preserve.no_progress"
"""Error code: Preserve could not reach its target."""

type Choices = Mapping[tuple[Cause, PlanKey], Choice]
"""The review's choices by (cause, matchup); the default fills the rest."""


@dataclass(frozen=True, slots=True)
class PreserveResult:
    """What Preserve does in one matchup.

    ``disabled`` are the rule ids newly switched off (the caller adds them to
    the matchup's own ``disabled_rule_ids``); ``rules`` the new hero rules in
    application order; ``target`` the target configuration. ``error`` is set
    exactly when ``reached`` is False: the target was not reached, and the
    rules are those of the last pass.
    """

    plan: PlanKey
    disabled: frozenset[str]
    rules: tuple[Rule, ...]
    target: Configuration
    reached: bool
    error: Flag | None


def _chosen(
    cause: Cause, plan: PlanKey, choices: Choices, report: BreakReport
) -> Choice:
    offered = report.choices_for(cause, plan)
    choice = choices.get((cause, plan))
    if choice is None:
        choice = cause.default_choice
        return choice if choice in offered else Choice.FOLLOW
    if choice not in offered:
        msg = f"{choice} is not offered for {cause.kind} against {plan}"
        raise ValueError(msg)
    return choice


def _preserved(
    analysis: ReviewAnalysis, choices: Choices, report: BreakReport
) -> dict[PlanKey, list[Cause]]:
    """Return the preserved causes per reviewed matchup (only those with some)."""
    listed = {
        (effect.cause, change.before.matchup.key)
        for effect in analysis.causes
        for change in effect.matchups
    }
    unknown = [pair for pair in choices if pair not in listed]
    if unknown:
        msg = f"choices for causes that don't affect the matchup: {unknown[0][1]}"
        raise ValueError(msg)
    found: dict[PlanKey, list[Cause]] = {}
    for effect in analysis.causes:
        for change in effect.matchups:
            plan = change.before.matchup.key
            if _chosen(effect.cause, plan, choices, report) is Choice.PRESERVE:
                found.setdefault(plan, []).append(effect.cause)
    return found


type _Result = tuple[object, ...]


def _signed(after: Counter[CardKey], before: Counter[CardKey]) -> frozenset[object]:
    delta = Counter(after)
    delta.subtract(before)
    return frozenset((key, n) for key, n in delta.items() if n)


def _result(applied: AppliedRule) -> _Result:
    """Return what a rule changed: match deck, loadout items, zones and hands."""
    before, after = applied.before, applied.after
    zones = frozenset(
        (zone, after.loadout.zone(zone))
        for zone in EquipZone
        if after.loadout.zone(zone) != before.loadout.zone(zone)
    )
    hands = after.loadout.hands if after.loadout.hands != before.loadout.hands else None
    return (
        _signed(after.match_deck, before.match_deck),
        _signed(Counter(after.loadout.items), Counter(before.loadout.items)),
        zones,
        hands,
    )


def _results(found: MatchupResult) -> dict[str, _Result]:
    return {applied.rule_id: _result(applied) for applied in found.resolved.applied}


def _same(first: Configuration, second: Configuration) -> bool:
    return first.match_deck == second.match_deck and first.loadout == second.loadout


def _frozen_actions(target: Configuration, now: Configuration) -> list[Action]:
    """Return the actions that turn ``now`` into ``target`` (empty: equal)."""
    actions: list[Action] = []
    deck = Counter(target.match_deck)
    deck.subtract(now.match_deck)
    actions.extend(AddCut(key=key, delta=n) for key, n in sorted(deck.items()) if n)
    goal, have = target.loadout, now.loadout
    modular = Counter(goal.modular)
    modular.subtract(have.modular)
    actions.extend(
        ModularChange(item=key, wear=False, count=-n)
        for key, n in sorted(modular.items())
        if n < 0
    )
    actions.extend(
        ZoneChange(zone=zone, item=goal.zone(zone))
        for zone in EquipZone
        if goal.zone(zone) != have.zone(zone)
    )
    if goal.hands != have.hands:
        actions.append(HandsChange(items=goal.hands))
    wanted = Counter(goal.modular)
    actions.extend(
        ModularChange(item=key, wear=True, count=wanted[key])
        for key, n in sorted(modular.items())
        if n > 0
    )
    return actions


def _frozen_rule(
    actions: list[Action],
    hero: CardKey,
    rules: tuple[Rule, ...],
    new_id: Callable[[], str],
) -> Rule:
    """Return the hero rule of ``actions`` that runs after ``rules``."""
    priorities = [r.priority for r in rules if r.scope == HeroScope(hero=hero)]
    priority = min(max(priorities, default=-1) + 1, MAX_PRIORITY)
    return Rule(
        id=new_id(),
        scope=HeroScope(hero=hero),
        actions=tuple(actions),
        priority=priority,
    )


@dataclass(frozen=True, slots=True)
class _Run:
    """What one matchup's loop reads."""

    new: DeckInputs
    cards: CardDatabase
    today: dt.date
    matchup: Matchup

    def resolve(
        self, rules: tuple[Rule, ...], disabled: frozenset[str]
    ) -> MatchupResult:
        matchup = self.matchup.replace(
            disabled_rule_ids=self.matchup.disabled_rule_ids | disabled
        )
        state = replace(self.new, rules=rules)
        return resolve_deck_matchup(state, matchup, self.cards, today=self.today)


def _error(plan: PlanKey, why: str) -> Flag:
    return Flag.create(
        FlagLevel.ERROR,
        NO_PROGRESS,
        f"Preserve could not keep the matchup against {plan.display(plan.hero.name)}"
        f" as it was: {why}",
        str(plan),
        condition={"hero": plan.display(plan.hero.name), "why": why},
    )


def _preserve_matchup(
    run: _Run, target: MatchupResult, new_id: Callable[[], str]
) -> PreserveResult:
    plan = run.matchup.key
    goal = target.resolved.config
    goal_results = _results(target)
    base = tuple(run.new.rules)
    frozen: list[Rule] = []
    disabled: frozenset[str] = frozenset()
    why = ""
    for number in range(1, len(base) + 3):
        rules = (*base, *frozen)
        found = run.resolve(rules, disabled)
        if _same(found.resolved.config, goal):
            return PreserveResult(
                plan=plan,
                disabled=disabled,
                rules=tuple(frozen),
                target=goal,
                reached=True,
                error=None,
            )
        mine = _results(found)
        own = {r.id for r in frozen}
        differing = frozenset(
            rule_id
            for rule_id in mine.keys() | goal_results.keys()
            if rule_id not in own
            and rule_id not in disabled
            and mine.get(rule_id) != goal_results.get(rule_id)
        )
        if number > 1 and not differing:
            why = "no rule is left to switch off"
            break
        disabled |= differing
        now = run.resolve(rules, disabled) if differing else found
        actions = _frozen_actions(goal, now.resolved.config)
        if not actions:
            why = "nothing is left to freeze"
            break
        frozen.append(_frozen_rule(actions, plan.hero, rules, new_id))
    else:
        why = "too many passes"
    return PreserveResult(
        plan=plan,
        disabled=disabled,
        rules=tuple(frozen),
        target=goal,
        reached=False,
        error=_error(plan, why),
    )


@dataclass(frozen=True, slots=True)
class PreserveInputs:
    """What ``preserve`` reads.

    The sync's two states and what ``analyze`` and ``find_breaks`` made of them
    (same ``old`` and ``new``, same ``cards``).
    """

    old: DeckInputs
    new: DeckInputs
    analysis: ReviewAnalysis
    report: BreakReport
    cards: CardDatabase
    today: dt.date


def preserve(
    inputs: PreserveInputs,
    choices: Choices,
    new_id: Callable[[], str] = new_rule_id,
) -> tuple[PreserveResult, ...]:
    """Return the Preserve result of every reviewed matchup with a preserved cause.

    ``choices`` maps (cause, matchup) to a choice; what is missing takes
    the cause's default, but Follow where Preserve isn't offered. The result
    follows the review's order; ``new_id`` makes the ids of the frozen rules.

    Raises:
        ValueError: a choice names a cause that doesn't affect that matchup,
            or Preserve where it isn't offered.
        LoadoutChoiceNeededError: a state needs a default loadout choice.
        UnknownCardError: a decklist card is missing from ``cards``.

    """
    cards, today = inputs.cards, inputs.today
    wanted = _preserved(inputs.analysis, choices, inputs.report)
    base = sync_tags(inputs.old.tags, inputs.old.decklist, cards)
    current = replace(inputs.new, tags=base)
    results: list[PreserveResult] = []
    for change in inputs.analysis.reviewed:
        matchup = change.before.matchup
        causes = wanted.get(matchup.key)
        if not causes:
            continue
        state = undo_causes(current, causes, cards)
        target = resolve_deck_matchup(state, matchup, cards, today=today)
        run = _Run(current, cards, today, matchup)
        results.append(_preserve_matchup(run, target, new_id))
    return tuple(results)


__all__ = ["NO_PROGRESS", "PreserveInputs", "PreserveResult", "preserve"]
