"""Apply a previewed rule suggestion to a stored deck (spec "Rule suggestions").

``apply_suggestion`` takes the ``engine.suggestion_plan.Preview`` the user saw,
rebuilds it from the stored deck and writes only when both are equal: the new
tags, the general rule (last), the rewritten and deleted hero rules of the
accepted matchups (copies of shared ones right after the original) and the
switched-off rules of every matchup. An absorbed shared swap loses each
accepting hero whose plans all have it off, and is deleted when it lists no
hero (owner decision). It never deletes
a matchup and never commits (same conventions as ``store/repo.py``).
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.rules import Condition
from fab_sideboard_companion.engine.deck_resolution import sync_tags
from fab_sideboard_companion.engine.suggestion_plan import (
    deck_suggestions,
    matchup_with,
    plan_suggestion,
    preview,
)
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.resolution import load_inputs

if TYPE_CHECKING:
    import datetime as dt

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
    from fab_sideboard_companion.domain.rules import Rule, RulePair
    from fab_sideboard_companion.engine.deck_resolution import DeckInputs
    from fab_sideboard_companion.engine.suggestion_plan import (
        PlanRewrite,
        Preview,
        SuggestionPlan,
    )
    from fab_sideboard_companion.store.models import Deck


class StaleSuggestionError(ValueError):
    """The deck changed since the preview: nothing was written."""


@dataclass(frozen=True)
class Decision:
    """The preview the user saw and the listed matchups to keep as they are."""

    shown: Preview
    keep: frozenset[PlanKey] = frozenset()


def apply_suggestion(
    session: Session,
    deck_id: int,
    cards: CardDatabase,
    decision: Decision,
    *,
    today: dt.date,
) -> None:
    """Apply the previewed suggestion; flush.

    Every listed matchup outside ``decision.keep`` accepts. Pattern heroes the
    rule can't reach are kept too.

    Raises:
        StaleSuggestionError: the suggestion is gone or its preview differs from
            the one shown; nothing is written.
        ValueError: ``decision.keep`` names a matchup the preview does not list.
        DeckNotFoundError: no deck has ``deck_id``.
        LoadoutChoiceNeededError: the default loadout needs a choice.
        UnknownCardError: a decklist card is missing from ``cards``.

    """
    shown = decision.shown
    unknown = decision.keep - {entry.plan for entry in shown.entries}
    if unknown:
        msg = f"Not in the preview: {sorted(str(k) for k in unknown)}"
        raise ValueError(msg)
    inputs = load_inputs(session, deck_id, cards)
    _check_current(inputs, cards, shown, today)
    _write(
        session,
        repo.get_deck(session, deck_id),
        inputs,
        cards,
        Decision(shown, decision.keep | set(shown.blocked)),
    )


def _check_current(
    inputs: DeckInputs, cards: CardDatabase, shown: Preview, today: dt.date
) -> None:
    wanted = shown.plan
    if wanted.suggestion in deck_suggestions(inputs, cards):
        plan = plan_suggestion(
            inputs,
            wanted.suggestion,
            cards,
            rule_id=wanted.rule.id,
            tag_name=wanted.tag_name,
        )
        if preview(inputs, plan, cards, today=today) == shown:
            return
    msg = "The deck changed since this preview; look at it again."
    raise StaleSuggestionError(msg)


def _write(
    session: Session,
    deck: Deck,
    inputs: DeckInputs,
    cards: CardDatabase,
    decision: Decision,
) -> None:
    plan = decision.shown.plan
    if plan.tags != inputs.tags:
        plans.save_tags(session, deck, sync_tags(plan.tags, inputs.decklist, cards))
    plans.add_rule_last(session, deck, plan.rule)
    accepted = [
        rewrite
        for m in inputs.matchups
        if not m.archived
        and m.key not in decision.keep
        and (rewrite := plan.rewrite_of(m.key)) is not None
    ]
    for rewrite in accepted:
        for rule in rewrite.changed:
            plans.save_rule(session, deck, rule)
    wanted = {new for rewrite in accepted for _, new in rewrite.moved}
    copies = [(origin, copy) for origin, copy in plan.copies if copy.id in wanted]
    for origin, copy in copies:
        plans.add_rule_after(session, deck, origin, copy)
    states = [(m, _state(inputs, cards, decision, copies, m)) for m in inputs.matchups]
    doomed = {rule_id for rewrite in accepted for rule_id in rewrite.deleted}
    moved = {old for rewrite in accepted for old, _ in rewrite.moved}
    for rule_id in sorted(doomed | _unused(inputs, moved, states)):
        plans.delete_rule(session, deck, rule_id)
    _save_states(session, deck, inputs, plan, states)
    _unlist(session, deck, accepted)


def _state(
    inputs: DeckInputs,
    cards: CardDatabase,
    decision: Decision,
    copies: list[tuple[str, Rule]],
    matchup: Matchup,
) -> Matchup:
    """Return ``matchup`` as the decision leaves it."""
    if matchup.archived:
        # Not changed by the suggestion, but a copy must stay off in it.
        off = frozenset(c.id for _, c in copies if c.hero == matchup.hero)
        return matchup.replace(disabled_rule_ids=matchup.disabled_rule_ids | off)
    keep = matchup.key in decision.keep
    plan = decision.shown.plan
    return matchup_with(inputs, plan, matchup, cards, keep=keep)[1]


def _unused(
    inputs: DeckInputs, moved: set[str], states: list[tuple[Matchup, Matchup]]
) -> set[str]:
    """Return the shared rules moved away from that no matchup has on any more."""
    heroes = {rule.id: rule.hero for rule in inputs.rules}
    return {
        rule_id
        for rule_id in moved
        if all(
            rule_id in new.disabled_rule_ids
            for _, new in states
            if new.hero == heroes[rule_id]
        )
    }


def _save_states(
    session: Session,
    deck: Deck,
    inputs: DeckInputs,
    plan: SuggestionPlan,
    states: list[tuple[Matchup, Matchup]],
) -> None:
    """Save the extended pair acknowledgments and every changed matchup."""
    left = {rule.id for rule in plans.list_rules(session, deck)}
    for pair in sorted(plan.pair_acks - inputs.pair_acks, key=_ids):
        if {pair.first, pair.second} <= left:
            plans.acknowledge_pair(session, deck, pair)
    for matchup, new in states:
        disabled = new.disabled_rule_ids & left
        if disabled != matchup.disabled_rule_ids & left:
            plans.save_matchup(session, deck, new.replace(disabled_rule_ids=disabled))


def _unlist(session: Session, deck: Deck, accepted: list[PlanRewrite]) -> None:
    """Take accepting heroes off the absorbed shared swaps they have off everywhere."""
    absorbed = sorted({rule_id for rewrite in accepted for rule_id in rewrite.unshared})
    rules = {rule.id: rule for rule in plans.list_rules(session, deck)}
    for rule_id in absorbed:
        rule = rules.get(rule_id)
        if rule is None or rule.condition is None:
            continue
        # Loaded per rule: an earlier one may have changed or deleted (cascading
        # its disabled rows) what these plans hold.
        matchups = plans.list_matchups(session, deck)
        heroes = {r.plan.hero for r in accepted if rule_id in r.unshared}
        gone = frozenset(
            hero
            for hero in heroes
            if all(rule_id in m.disabled_rule_ids for m in matchups if m.hero == hero)
        )
        left = rule.condition.heroes - gone
        if not left:
            plans.delete_rule(session, deck, rule_id)
            continue
        plans.save_rule(session, deck, rule.replace(condition=Condition(heroes=left)))
        for matchup in matchups:
            if matchup.hero in gone:
                disabled = matchup.disabled_rule_ids - {rule_id}
                plans.save_matchup(
                    session, deck, matchup.replace(disabled_rule_ids=disabled)
                )


def _ids(pair: RulePair) -> tuple[str, str]:
    return pair.first, pair.second
