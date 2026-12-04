"""Tests for Preserve: target, freezing and the loop."""

from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes.breaks import find_breaks
from fab_sideboard_companion.changes.causes import (
    CauseKind,
    Choice,
    analyze,
    undo_causes,
)
from fab_sideboard_companion.changes.preserve import (
    NO_PROGRESS,
    PreserveInputs,
    PreserveResult,
    _preserved,
    preserve,
)
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import EquipZone, Format
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.rules import (
    AddCut,
    HandsChange,
    TagSwap,
    ZoneChange,
)
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine.actions import NOT_FULLY_APPLIED
from fab_sideboard_companion.engine.deck_resolution import (
    DeckInputs,
    resolve_deck_matchup,
    sync_tags,
)
from tests.changes.test_causes import (
    AURORA,
    DORINTHEA,
    F0,
    F1,
    GEAR,
    MAIN,
    S0,
    SIDE,
    SIDE_GEAR,
    TODAY,
    changed_cards,
    rule,
    states,
    swap,
)
from tests.factories import (
    LOADOUT_BLADE_A,
    LOADOUT_BLADE_B,
    LOADOUT_HEAD,
    OUTSIDER,
    SPARE_HEAD,
    cc_legal_heroes,
    clean_card_db,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.changes.causes import Cause, MatchupChange
    from fab_sideboard_companion.changes.preserve import Choices
    from fab_sideboard_companion.domain.rules import Rule
    from fab_sideboard_companion.engine.config import Configuration
    from fab_sideboard_companion.engine.deck_resolution import MatchupResult
    from tests.changes.test_causes import Deltas

MOVE_F0 = {(MAIN, F0): -1, (SIDE, F0): 1}
HEAD_SWAP = {
    (GEAR, LOADOUT_HEAD): -1,
    (SIDE_GEAR, LOADOUT_HEAD): 1,
    (GEAR, SPARE_HEAD): 1,
    (SIDE_GEAR, SPARE_HEAD): -1,
}


@pytest.fixture
def cards(card_db: CardDatabase) -> CardDatabase:
    base = cc_legal_heroes(clean_card_db(card_db), AURORA.name, DORINTHEA.name)
    return CardDatabase({card.key: card for card in base}, version=base.version)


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


def cause_of(inputs: PreserveInputs, kind: CauseKind) -> Cause:
    (found,) = [e.cause for e in inputs.analysis.causes if e.cause.kind is kind]
    return found


def by_hero(results: tuple[PreserveResult, ...]) -> dict[CardKey, PreserveResult]:
    return {r.plan.hero: r for r in results}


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


def assert_reached(
    inputs: PreserveInputs, result: PreserveResult, choices: Choices | None = None
) -> None:
    assert result.error is None
    config = applied(inputs, result).resolved.config
    target = target_of(inputs, result, choices)
    assert config.match_deck == target.match_deck
    assert config.loadout == target.loadout
    assert not [f for f in config.flags if f.code == NOT_FULLY_APPLIED]


def slow_fast_tags() -> DeckTags:
    tags = DeckTags()
    for key, name in ((F0, "slow"), (F1, "slow"), (S0, "fast")):
        tags = tags.add_role_tag(key, name)
    return tags.add_opponent_tag(AURORA, "aggro").add_opponent_tag(DORINTHEA, "slow")


def test_moved_card_without_rules_is_frozen(cards: CardDatabase) -> None:
    inputs = setup(cards, MOVE_F0)
    results = preserve(inputs, {})
    assert [r.plan.hero for r in results] == [AURORA, DORINTHEA]
    for result in results:
        assert_reached(inputs, result)
        assert result.disabled == frozenset()
        (frozen,) = result.rules
        assert frozen.hero == result.plan.hero
        assert frozen.actions == (AddCut(key=F0, delta=1),)
        assert target_of(inputs, result).match_deck[F0] == 3


def test_target_mixes_follow_and_preserve(cards: CardDatabase) -> None:
    deltas = {**MOVE_F0, (MAIN, F1): 1}
    inputs = setup(cards, deltas)
    results = preserve(inputs, {})
    assert len(results) == 2
    for result in results:
        assert_reached(inputs, result)
        # The move is undone (3 copies of F0), the added copy of F1 is kept.
        assert target_of(inputs, result).match_deck[F0] == 3
        assert target_of(inputs, result).match_deck[F1] == 4
    follow_all = {
        (e.cause, c.before.matchup.key): Choice.FOLLOW
        for e in inputs.analysis.causes
        for c in e.matchups
    }
    assert preserve(inputs, follow_all) == ()


def test_tag_rule_frozen_to_picks(cards: CardDatabase) -> None:
    tag_rule = rule(1, "aggro", TagSwap(cut_tag="slow", add_tag="fast", count=1))
    other = rule(2, "aggro", swap((F1,), (OUTSIDER,)))
    # Every copy of F0 leaves the main deck: the tag swap would cut F1 now.
    gone = {(MAIN, F0): -3, (SIDE, F0): 3, (SIDE, OUTSIDER): 1}
    inputs = setup(cards, gone, tag_rule, other, tags=slow_fast_tags())
    results = by_hero(preserve(inputs, {}))
    result = results[AURORA]
    assert_reached(inputs, result)
    assert tag_rule.id in result.disabled
    # The preserved sideboard change (no Outsider) also differs for this rule.
    assert other.id in result.disabled
    assert all(isinstance(a, AddCut) for frozen in result.rules for a in frozen.actions)
    assert target_of(inputs, result).match_deck[F0] == 2
    assert target_of(inputs, result).match_deck[S0] == 1


def test_disabled_holds_only_new_ids(cards: CardDatabase) -> None:
    tag_rule = rule(1, "aggro", TagSwap(cut_tag="slow", add_tag="fast", count=1))
    mine = rule(2, "aggro", swap((F1,), (OUTSIDER,)))
    gone = {(MAIN, F0): -3, (SIDE, F0): 3}
    old, new = states(cards, gone, tag_rule, mine, before={(SIDE, OUTSIDER): 1})
    matchups = (Matchup(hero=AURORA, disabled_rule_ids=frozenset({mine.id})),)
    tags = slow_fast_tags()
    old, new = (replace(s, matchups=matchups, tags=tags) for s in (old, new))
    inputs = inputs_of(old, new, cards)
    (result,) = preserve(inputs, {})
    assert result.disabled == frozenset({tag_rule.id})
    assert_reached(inputs, result)


def test_switching_off_alone_reaches_the_target(cards: CardDatabase) -> None:
    # "+1 Outsider" did nothing while Outsider wasn't in the deck (#133).
    adds = rule(1, "aggro", AddCut(key=OUTSIDER, delta=1))
    inputs = setup(cards, {(SIDE, OUTSIDER): 1}, adds)
    (result,) = preserve(inputs, {})
    assert_reached(inputs, result)
    assert result.disabled == frozenset({adds.id})
    assert result.rules == ()


@pytest.mark.parametrize(
    "deltas",
    [
        MOVE_F0,
        {(MAIN, F0): -2, (SIDE, F0): 2, (MAIN, F1): -1},
        {(MAIN, F0): -3, (SIDE, F0): 3},
    ],
)
def test_reaches_target(cards: CardDatabase, deltas: Deltas) -> None:
    general = rule(1, "aggro", swap((F0,), (S0,)))
    inputs = setup(cards, deltas, general)
    every = {
        (e.cause, c.before.matchup.key): Choice.PRESERVE
        for e in inputs.analysis.causes
        for c in e.matchups
        if Choice.PRESERVE in inputs.report.choices_for(e.cause, c.before.matchup.key)
    }
    results = preserve(inputs, every)
    assert results
    for result in results:
        assert_reached(inputs, result, every)


def test_loadout_cause_is_frozen_with_loadout_actions(cards: CardDatabase) -> None:
    inputs = setup(cards, HEAD_SWAP)
    loadout = cause_of(inputs, CauseKind.LOADOUT)
    choices = {
        (loadout, c.before.matchup.key): Choice.PRESERVE
        for c in inputs.analysis.reviewed
    }
    results = preserve(inputs, choices)
    assert len(results) == 2
    for result in results:
        assert_reached(inputs, result, choices)
        assert target_of(inputs, result, choices).loadout.head == LOADOUT_HEAD
        (frozen,) = result.rules
        assert frozen.actions == (ZoneChange(zone=EquipZone.HEAD, item=LOADOUT_HEAD),)


def test_no_progress_errors(cards: CardDatabase) -> None:
    # The old deck kept a copy in the sideboard; the sync moves it into main
    # and Preserve would have to cut it, which a core card never allows.
    tags = DeckTags(core=frozenset({F0})).add_opponent_tag(AURORA, "aggro")
    inputs = setup(
        cards,
        {(SIDE, F0): -1, (MAIN, F0): 1},
        before={(MAIN, F0): -1, (SIDE, F0): 1},
        tags=tags,
    )
    moved = cause_of(inputs, CauseKind.MOVED)
    choices = {
        (moved, c.before.matchup.key): Choice.PRESERVE for c in _reviewed(inputs)
    }
    results = preserve(inputs, choices)
    assert results
    for result in results:
        assert result.error is not None
        assert result.error.code == NO_PROGRESS


def _reviewed(inputs: PreserveInputs) -> tuple[MatchupChange, ...]:
    return inputs.analysis.reviewed


def test_choices(cards: CardDatabase) -> None:
    rules = (rule(1, "aggro", swap((F0,), (OUTSIDER,))),)
    inputs = setup(cards, {(SIDE, OUTSIDER): -1}, *rules, before={(SIDE, OUTSIDER): 1})
    cut = next(e.cause for e in inputs.analysis.causes if e.matchups)
    # Preserve isn't offered: the old result needs the cut card.
    assert preserve(inputs, {}) == ()
    with pytest.raises(ValueError, match="not offered"):
        preserve(inputs, {(cut, PlanKey(AURORA)): Choice.PRESERVE})
    with pytest.raises(ValueError, match="don't affect"):
        preserve(inputs, {(cut, PlanKey(DORINTHEA)): Choice.FOLLOW})


def test_new_id_makes_the_frozen_rule_ids(cards: CardDatabase) -> None:
    inputs = setup(cards, MOVE_F0)
    counter = iter(range(1, 100))

    def new_id() -> str:
        return f"00000000-0000-4000-8000-{next(counter):012d}"

    results = preserve(inputs, {}, new_id)
    ids = [r.id for result in results for r in result.rules]
    assert ids == [f"00000000-0000-4000-8000-{n:012d}" for n in (1, 2)]


def test_restricted_target_is_reached(cards: CardDatabase) -> None:
    restricted = changed_cards(cards, F0, restricted={Format.LL: True})
    old, new = states(restricted, MOVE_F0)
    new = replace(new, format=Format.LL)
    inputs = inputs_of(old, new, restricted)
    for result in preserve(inputs, {}):
        assert result.error is None
        assert target_of(inputs, result).match_deck[F0] == 3


def test_unreachable_target_stops_without_repeating_rules(
    cards: CardDatabase,
) -> None:
    tags = DeckTags(core=frozenset({F0})).add_opponent_tag(AURORA, "aggro")
    brings = rule(4, "aggro", swap((F1,), (OUTSIDER,)))
    deltas = {(SIDE, F0): -1, (MAIN, F0): 1, (MAIN, F1): -3, (SIDE, F1): 3}
    inputs = setup(
        cards, deltas, brings, before={(MAIN, F0): -1, (SIDE, F0): 1}, tags=tags
    )
    result = by_hero(preserve(inputs, {}))[AURORA]
    assert result.error is not None
    assert result.error.code == NO_PROGRESS
    assert "too many passes" not in result.error.message
    assert len(result.rules) == 1
    assert result.disabled == frozenset({brings.id})


def test_frozen_rule_can_change_other_rules_results(cards: CardDatabase) -> None:
    # The swap's result is the same in both states, until the frozen add of F0
    # protects F0 from it: the loop needs a second pass.
    cuts = rule(2, "aggro", swap((F0,), (S0,)))
    inputs = setup(cards, MOVE_F0, cuts)
    result = by_hero(preserve(inputs, {}))[AURORA]
    assert_reached(inputs, result)
    assert result.disabled == frozenset({cuts.id})
    assert [r.priority for r in result.rules] == [0, 1]


def test_hands_are_frozen(cards: CardDatabase) -> None:
    deltas = {(GEAR, LOADOUT_BLADE_B): -1, (SIDE_GEAR, LOADOUT_BLADE_B): 1}
    inputs = setup(cards, deltas)
    loadout = cause_of(inputs, CauseKind.LOADOUT)
    choices = {
        (loadout, c.before.matchup.key): Choice.PRESERVE
        for c in inputs.analysis.reviewed
    }
    for result in preserve(inputs, choices):
        assert_reached(inputs, result, choices)
        loadout_hands = target_of(inputs, result, choices).loadout.hands
        assert loadout_hands == (LOADOUT_BLADE_A, LOADOUT_BLADE_B)
        (frozen,) = result.rules
        assert frozen.actions == (
            HandsChange(items=(LOADOUT_BLADE_A, LOADOUT_BLADE_B)),
        )


def test_target_matchup_is_preserved(cards: CardDatabase) -> None:
    target = CardKey("@tag:aggro")
    old, new = states(cards, MOVE_F0)
    matchups = (Matchup(hero=target),)
    inputs = inputs_of(
        replace(old, matchups=matchups), replace(new, matchups=matchups), cards
    )
    (result,) = preserve(inputs, {})
    assert_reached(inputs, result)
    (frozen,) = result.rules
    assert frozen.hero == target
