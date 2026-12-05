"""Shared builders of the Preserve tests."""

from dataclasses import replace
from typing import TYPE_CHECKING

from fab_sideboard_companion.changes.breaks import find_breaks
from fab_sideboard_companion.changes.causes import analyze, undo_causes
from fab_sideboard_companion.changes.preserve import PreserveInputs, _preserved
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine.deck_resolution import (
    resolve_deck_matchup,
    sync_tags,
)
from tests.changes.causes_helpers import AURORA, DORINTHEA, F0, F1, S0, TODAY, states

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.changes.preserve import Choices, PreserveResult
    from fab_sideboard_companion.domain.rules import Rule
    from fab_sideboard_companion.engine.config import Configuration
    from fab_sideboard_companion.engine.deck_resolution import DeckInputs, MatchupResult
    from tests.changes.causes_helpers import Deltas


def setup(
    cards: CardDatabase,
    deltas: Deltas,
    *rules: Rule,
    before: Deltas | None = None,
    tags: DeckTags | None = None,
) -> PreserveInputs:
    old, new = states(cards, deltas, *rules, before=before)
    if tags is not None:
        old, new = replace(old, tags=tags), replace(new, tags=tags)
    return inputs_of(old, new, cards)


def inputs_of(old: DeckInputs, new: DeckInputs, cards: CardDatabase) -> PreserveInputs:
    analysis = analyze(old, new, cards, today=TODAY)
    report = find_breaks(old, new, analysis, cards)
    return PreserveInputs(old, new, analysis, report, cards, TODAY)


def applied(inputs: PreserveInputs, result: PreserveResult) -> MatchupResult:
    """Resolve the new state with the result's disabled and frozen rules."""
    base = sync_tags(inputs.old.tags, inputs.old.decklist, inputs.cards)
    matchup = next(m for m in inputs.new.matchups if m.key == result.plan)
    matchup = matchup.replace(
        disabled_rule_ids=matchup.disabled_rule_ids | result.disabled
    )
    state = replace(inputs.new, tags=base, rules=(*inputs.new.rules, *result.rules))
    return resolve_deck_matchup(state, matchup, inputs.cards, today=TODAY)


def target_of(
    inputs: PreserveInputs, result: PreserveResult, choices: Choices | None = None
) -> Configuration:
    """Resolve the new state with every preserved cause of the matchup undone."""
    wanted = _preserved(inputs.analysis, choices or {}, inputs.report)
    base = sync_tags(inputs.old.tags, inputs.old.decklist, inputs.cards)
    current = replace(inputs.new, tags=base)
    state = undo_causes(current, wanted[result.plan], inputs.cards)
    matchup = next(m for m in inputs.new.matchups if m.key == result.plan)
    return resolve_deck_matchup(
        state, matchup, inputs.cards, today=TODAY
    ).resolved.config


def slow_fast_tags() -> DeckTags:
    tags = DeckTags()
    for key, name in ((F0, "slow"), (F1, "slow"), (S0, "fast")):
        tags = tags.add_role_tag(key, name)
    return tags.add_opponent_tag(AURORA, "aggro").add_opponent_tag(DORINTHEA, "slow")
