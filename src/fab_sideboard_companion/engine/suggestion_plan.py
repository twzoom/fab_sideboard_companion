"""Plan and preview a rule suggestion (spec "Rule suggestions"); no database.

``plan_suggestion`` turns a suggestion of ``engine.suggestions`` into what
accepting it would store: a new general rule (last in the general order), the
deck tags (a ``MissingTag`` gets the tag name on its heroes) and, per matchup of
a pattern hero that has the swap, the hero rules without it (``PlanRewrite``).
``preview`` resolves every matchup that is not archived as it is now and as it
would be with the suggestion accepted; ``matchup_with`` builds either choice for
one matchup. Nothing is stored (``changes.suggestion_apply`` does that).

**Covered swaps.** ``SharedOpponentTag`` and ``MissingTag`` cover the copies of
their card the matchup brings in; ``SharedCardTag`` the cuts of ``cut_tag`` cards
and the ins of ``add_tag`` cards, in a matchup that has both. All of them leave
the matchup's enabled concrete
swaps and add/cuts; an emptied action is dropped, a rule without actions
deleted. Disabled rules stay.

**Shared rules.** A rule on in one matchup only is rewritten in place. A rule
on in several (a hero's plans) keeps its id and content; each rewritten version
is a copy (``SuggestionPlan.copies``, ids derived from the new rule, the old one
and the content), on only in the matchups that accept it. The preview resolves
exactly what apply writes, so an acknowledgment lost with the old id shows as a
new warning. Pair acknowledgments are extended to the copies.

**Never rewritten** (``blocked``): a pattern matchup in which the new rule could not
redo a covered swap, because a remaining hero rule (or, for a cut, the ``core``
lock) protects a covered card. It keeps its rules and gets the new rule switched
off. A hero missing from the
card data keeps its rules and is left out.

**Keeping** a matchup as it is leaves its rules and switches off the new rule,
and with it every general rule that applies to the hero only under the new tags.

**Default keep** (``PreviewEntry.default_keep``): a pattern matchup whose
covered copies differ from the new rule's count (surplus, owner decision on #38)
is always listed and starts on keeping, and so does a plan of a pattern hero
without the swap (owner decision on #41).
"""

import uuid
from collections import Counter
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, assert_never

from fab_sideboard_companion.domain.rules import (
    GENERAL,
    MAX_COUNT,
    MAX_PRIORITY,
    AddCut,
    CardCount,
    ConcreteSwap,
    Condition,
    Rule,
    RulePair,
    TagSwap,
)
from fab_sideboard_companion.domain.tags import TURN_ORDER_TAGS, opponent_tag_name
from fab_sideboard_companion.engine.deck_resolution import (
    resolve_deck_matchup,
    sync_tags,
)
from fab_sideboard_companion.engine.matching import applies, protected_set
from fab_sideboard_companion.engine.suggestions import (
    MissingTag,
    SharedCardTag,
    SharedOpponentTag,
    Swaps,
    hero_ins,
    hero_plan_swaps,
    plan_swaps,
    suggest_rules,
)
from fab_sideboard_companion.engine.tags import inferred_tags

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Collection, Mapping

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
    from fab_sideboard_companion.domain.rules import Action
    from fab_sideboard_companion.domain.tags import DeckTags
    from fab_sideboard_companion.engine.deck_resolution import (
        DeckInputs,
        MatchupResult,
    )
    from fab_sideboard_companion.engine.suggestions import Suggestion


@dataclass(frozen=True)
class PlanRewrite:
    """What accepting does to one pattern matchup's rules."""

    plan: PlanKey
    changed: tuple[Rule, ...] = ()
    """Rules of this matchup only, without the covered swaps."""
    deleted: tuple[str, ...] = ()
    """Ids of rules of this matchup only that are left without an action."""
    moved: tuple[tuple[str, str | None], ...] = ()
    """Shared rules switched off here, each with the copy switched on instead
    (``None``: nothing of it is left)."""
    surplus: bool = False
    """The covered copies differ from the new rule's count."""
    blocked: bool = False
    """The new rule would still be skipped here: never rewritten."""


@dataclass(frozen=True)
class SuggestionPlan:
    """What accepting a suggestion stores."""

    suggestion: Suggestion
    tag_name: str | None
    """The name given to a ``MissingTag``, else ``None``."""
    rule: Rule
    """The new general rule."""
    tags: DeckTags
    """The deck tags with the new opponent tags (as stored, rankings unsynced)."""
    rewrites: tuple[PlanRewrite, ...]
    """One per matchup with the swap against a pattern hero in the card data,
    sorted."""
    copies: tuple[tuple[str, Rule], ...] = ()
    """``(original id, copy)`` of the rewritten versions of shared rules."""
    pair_acks: frozenset[RulePair] = frozenset()
    """The deck's pair acknowledgments, extended to the copies."""

    def rewrite_of(self, plan: PlanKey) -> PlanRewrite | None:
        """Return the rewrite of the matchup ``plan``, if it has one."""
        return next((r for r in self.rewrites if r.plan == plan), None)


@dataclass(frozen=True)
class PreviewEntry:
    """A matchup the suggestion would change, before and after accepting."""

    plan: PlanKey
    in_pattern: bool
    before: MatchupResult
    after: MatchupResult
    default_keep: bool


@dataclass(frozen=True)
class Preview:
    """What a plan would do to the deck's matchups."""

    plan: SuggestionPlan
    entries: tuple[PreviewEntry, ...]
    """Matchups whose deck or loadout would change or that would gain an open
    flag, and every surplus one; sorted."""
    unchanged: tuple[PlanKey, ...]
    """Pattern matchups rewritten with no such change."""
    blocked: tuple[PlanKey, ...]
    """Pattern matchups never rewritten."""


def deck_card_tags(
    inputs: DeckInputs, cards: CardDatabase
) -> dict[CardKey, frozenset[str]]:
    """Return every tag of each decklist card."""
    tags = sync_tags(inputs.tags, inputs.decklist, cards)
    return {
        key: tags.tags_for(key, inferred_tags(cards.get(key)))
        for key in inputs.decklist.card_keys
    }


def deck_suggestions(inputs: DeckInputs, cards: CardDatabase) -> tuple[Suggestion, ...]:
    """Return the deck's suggestions (``suggest_rules`` over the inputs)."""
    return suggest_rules(
        inputs.rules, inputs.matchups, inputs.tags, deck_card_tags(inputs, cards)
    )


def _covered(
    suggestion: Suggestion,
    swaps: Swaps,
    card_tags: Mapping[CardKey, frozenset[str]],
) -> tuple[Counter[CardKey], Counter[CardKey]] | None:
    """Return the matchup's covered ``(outs, ins)``, ``None`` without the swap."""
    match suggestion:
        case SharedOpponentTag() | MissingTag():
            card = suggestion.card
            if not swaps.ins[card]:
                return None
            return Counter(), Counter({card: swaps.ins[card]})
        case SharedCardTag():
            outs = Counter(
                {
                    k: n
                    for k, n in swaps.outs.items()
                    if suggestion.cut_tag in card_tags.get(k, frozenset())
                }
            )
            ins = Counter(
                {
                    k: n
                    for k, n in swaps.ins.items()
                    if suggestion.add_tag in card_tags.get(k, frozenset())
                }
            )
            return (outs, ins) if outs and ins else None
        case _:
            assert_never(suggestion)


def _new_action(
    suggestion: Suggestion, swaps: Mapping[PlanKey, Swaps]
) -> ConcreteSwap | TagSwap:
    if isinstance(suggestion, MissingTag):
        card = suggestion.card
        heroes = hero_plan_swaps(swaps)
        count = min(hero_ins(heroes[hero])[card] for hero in suggestion.heroes)
        return ConcreteSwap.of(ins={card: min(count, MAX_COUNT)})
    return suggestion.action


def _is_surplus(
    action: ConcreteSwap | TagSwap, outs: Counter[CardKey], ins: Counter[CardKey]
) -> bool:
    if isinstance(action, TagSwap):
        return outs.total() != action.count or ins.total() != action.count
    return ins != Counter(action.in_counts)


def _without(
    action: Action, outs: Collection[CardKey], ins: Collection[CardKey]
) -> Action | None:
    """Return ``action`` without the covered cards (``None``: nothing is left)."""
    if isinstance(action, AddCut):
        covered = ins if action.delta > 0 else outs
        return None if action.key in covered else action
    if not isinstance(action, ConcreteSwap):
        return action
    kept_outs: tuple[CardCount, ...] = tuple(
        e for e in action.outs if e.key not in outs
    )
    kept_ins: tuple[CardCount, ...] = tuple(e for e in action.ins if e.key not in ins)
    if (kept_outs, kept_ins) == (action.outs, action.ins):
        return action
    if not kept_outs and not kept_ins:
        return None
    return ConcreteSwap(outs=kept_outs, ins=kept_ins)


def _rewrite(
    inputs: DeckInputs,
    matchup: Matchup,
    rule: Rule,
    tags: DeckTags,
    covered: tuple[Counter[CardKey], Counter[CardKey]],
) -> PlanRewrite:
    outs, ins = covered
    changed: list[Rule] = []
    deleted: list[str] = []
    remaining: list[Rule] = []
    for old in matchup.hero_rules(inputs.rules):
        if not matchup.is_enabled(old):
            continue
        actions = tuple(
            kept for a in old.actions if (kept := _without(a, outs, ins)) is not None
        )
        if not actions:
            deleted.append(old.id)
            continue
        new = old if actions == old.actions else old.replace(actions=actions)
        if new != old:
            changed.append(new)
        remaining.append(new)
    protected = protected_set(remaining, tags)
    blocked = bool(protected.cuts & outs.keys() or protected.adds & ins.keys())
    surplus = _is_surplus(_as_new(rule.actions[0]), outs, ins)
    if blocked:
        return PlanRewrite(matchup.key, surplus=surplus, blocked=True)
    return PlanRewrite(matchup.key, tuple(changed), tuple(deleted), surplus=surplus)


def _as_new(action: Action) -> ConcreteSwap | TagSwap:
    """Narrow the new rule's one action (always a swap)."""
    if isinstance(action, ConcreteSwap | TagSwap):
        return action
    msg = f"a suggested rule holds a swap, not {action.kind}"
    raise TypeError(msg)


def _tag_name(suggestion: Suggestion, tag_name: str | None) -> str | None:
    if not isinstance(suggestion, MissingTag):
        return None
    name = opponent_tag_name(tag_name or "")
    if name in TURN_ORDER_TAGS:
        msg = f"{name!r} is a built-in tag that sets the turn order; pick another name"
        raise ValueError(msg)
    return name


def plan_suggestion(
    inputs: DeckInputs,
    suggestion: Suggestion,
    cards: CardDatabase,
    *,
    rule_id: str,
    tag_name: str | None = None,
) -> SuggestionPlan:
    """Return what accepting ``suggestion`` would store.

    ``suggestion`` must be one of ``deck_suggestions(inputs, cards)``.
    ``rule_id`` is the new rule's id; ``tag_name`` names a ``MissingTag`` (an
    existing tag's name gives its heroes the rule too).

    Raises:
        ValueError: a ``MissingTag`` without a tag name, or with a built-in one.
        UnknownCardError: a decklist card is missing from ``cards``.

    """
    name = _tag_name(suggestion, tag_name)
    tags = inputs.tags
    if name is not None:
        for hero in suggestion.heroes:
            tags = tags.add_opponent_tag(hero, name)
    swaps = plan_swaps(inputs.rules, inputs.matchups)
    action = _new_action(suggestion, swaps)
    condition = (
        Condition(opponent_tags=frozenset({name or ""}))
        if isinstance(suggestion, MissingTag)
        else suggestion.condition
    )
    last = max((r.priority for r in inputs.rules if r.hero is None), default=-1)
    rule = Rule(
        id=rule_id,
        scope=GENERAL,
        condition=condition,
        actions=(action,),
        priority=min(last + 1, MAX_PRIORITY),
    )
    card_tags = deck_card_tags(inputs, cards)
    synced = sync_tags(tags, inputs.decklist, cards)
    matchups = {m.key: m for m in inputs.matchups}
    rewrites = tuple(
        _rewrite(inputs, matchups[key], rule, synced, covered)
        for key in sorted(swaps)
        if key.hero in suggestion.heroes
        and key.hero in cards
        and (covered := _covered(suggestion, swaps[key], card_tags)) is not None
    )
    rewrites, copies = _split_shared(inputs, rule, rewrites)
    return SuggestionPlan(
        suggestion,
        name,
        rule,
        tags,
        rewrites,
        copies,
        _extended_acks(inputs.pair_acks, copies),
    )


def _copy_of(new: Rule, old: Rule) -> Rule:
    """Return ``old``, a rewritten shared rule, under its derived copy id."""
    seed = f"{new.id}|{old.replace(id=new.id).to_json()}"
    return old.replace(id=str(uuid.uuid5(uuid.UUID(old.id), seed)))


def _split_shared(
    inputs: DeckInputs, new: Rule, rewrites: tuple[PlanRewrite, ...]
) -> tuple[tuple[PlanRewrite, ...], tuple[tuple[str, Rule], ...]]:
    """Turn the rewrites of rules on in several matchups into moves to copies."""
    shared = {
        rule.id
        for rule in inputs.rules
        if rule.hero is not None
        and sum(m.is_enabled(rule) for m in inputs.hero_plans(rule.hero)) > 1
    }
    copies: dict[str, tuple[str, Rule]] = {}
    split = []
    for rewrite in rewrites:
        moved: list[tuple[str, str | None]] = []
        for rule in rewrite.changed:
            if rule.id in shared:
                copy = _copy_of(new, rule)
                copies[copy.id] = (rule.id, copy)
                moved.append((rule.id, copy.id))
        moved += [(rule_id, None) for rule_id in rewrite.deleted if rule_id in shared]
        split.append(
            replace(
                rewrite,
                changed=tuple(r for r in rewrite.changed if r.id not in shared),
                deleted=tuple(i for i in rewrite.deleted if i not in shared),
                moved=tuple(sorted(moved, key=lambda pair: pair[0])),
            )
        )
    return tuple(split), tuple(copies[key] for key in sorted(copies))


def _extended_acks(
    acks: frozenset[RulePair], copies: tuple[tuple[str, Rule], ...]
) -> frozenset[RulePair]:
    """Return ``acks`` plus the same pairs between the rules' copies."""
    versions: dict[str, list[str]] = {}
    for origin, copy in copies:
        versions.setdefault(origin, [origin]).append(copy.id)
    return acks | {
        RulePair.of(first, second)
        for pair in acks
        for first in versions.get(pair.first, [pair.first])
        for second in versions.get(pair.second, [pair.second])
    }


def _newly_matching(
    inputs: DeckInputs, plan: SuggestionPlan, matchup: Matchup, cards: CardDatabase
) -> frozenset[str]:
    """Return the general rules that apply to the hero only under the new tags."""
    hero = matchup.hero
    card = cards.get(hero) if hero in cards else None
    before = inputs.tags.opponent_tags(hero)
    after = plan.tags.opponent_tags(hero)
    return frozenset(
        r.id
        for r in inputs.rules
        if r.hero is None
        and applies(r, hero, after, card)
        and not applies(r, hero, before, card)
    )


def matchup_with(
    inputs: DeckInputs,
    plan: SuggestionPlan,
    matchup: Matchup,
    cards: CardDatabase,
    *,
    keep: bool,
) -> tuple[DeckInputs, Matchup]:
    """Return the deck inputs and ``matchup`` with the suggestion in place.

    ``keep`` keeps the matchup as it is: the new rule (and every newly matching
    one) is switched off and its hero rules stay. Otherwise the hero rules are
    rewritten (a blocked matchup is always kept). Copies of shared rules are
    off except the ones this matchup moves to.
    """
    rewrite = plan.rewrite_of(matchup.key)
    rules = (*inputs.rules, plan.rule)
    off = {copy.id for _, copy in plan.copies if copy.hero == matchup.hero}
    if keep or (rewrite is not None and rewrite.blocked):
        off |= {plan.rule.id} | _newly_matching(inputs, plan, matchup, cards)
    elif rewrite is not None:
        changed = {r.id: r for r in rewrite.changed}
        rules = tuple(
            changed.get(r.id, r) for r in rules if r.id not in rewrite.deleted
        )
        off |= {old for old, _ in rewrite.moved}
        off -= {new for _, new in rewrite.moved if new is not None}
    matchup = matchup.replace(disabled_rule_ids=matchup.disabled_rule_ids | off)
    rules = (*rules, *(copy for _, copy in plan.copies))
    return (
        replace(inputs, tags=plan.tags, rules=rules, pair_acks=plan.pair_acks),
        matchup,
    )


def _differs(before: MatchupResult, after: MatchupResult) -> bool:
    old, new = before.resolved.config, after.resolved.config
    if old.match_deck != new.match_deck or old.loadout != new.loadout:
        return True
    return bool(
        {f.fingerprint for f in after.open_flags}
        - {f.fingerprint for f in before.open_flags}
    )


def preview(
    inputs: DeckInputs, plan: SuggestionPlan, cards: CardDatabase, *, today: dt.date
) -> Preview:
    """Return what accepting ``plan`` would do to every live matchup.

    Raises:
        LoadoutChoiceNeededError: the default loadout needs a choice.
        UnknownCardError: a decklist card is missing from ``cards``.

    """
    heroes = {r.plan.hero for r in plan.rewrites}
    entries: list[PreviewEntry] = []
    unchanged: list[PlanKey] = []
    blocked: list[PlanKey] = []
    for matchup in sorted(inputs.matchups, key=lambda m: m.key):
        if matchup.archived:
            continue
        rewrite = plan.rewrite_of(matchup.key)
        if rewrite is not None and rewrite.blocked:
            blocked.append(matchup.key)
            continue
        before = resolve_deck_matchup(inputs, matchup, cards, today=today)
        new_inputs, new = matchup_with(inputs, plan, matchup, cards, keep=False)
        after = resolve_deck_matchup(new_inputs, new, cards, today=today)
        surplus = rewrite is not None and rewrite.surplus
        if surplus or _differs(before, after):
            sibling = rewrite is None and matchup.hero in heroes
            entries.append(
                PreviewEntry(
                    matchup.key,
                    rewrite is not None,
                    before,
                    after,
                    surplus or sibling,
                )
            )
        elif rewrite is not None:
            unchanged.append(matchup.key)
    return Preview(plan, tuple(entries), tuple(unchanged), tuple(blocked))
