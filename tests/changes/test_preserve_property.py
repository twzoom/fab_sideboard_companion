"""Property test: Ignore reaches its target or puts an error on the matchup."""

from typing import TYPE_CHECKING

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes.causes import Choice
from fab_sideboard_companion.changes.preserve import NO_PROGRESS, preserve
from tests.changes.causes_helpers import F0, F1, MAIN, S0, SIDE, rule, swap
from tests.changes.preserve_helpers import (
    applied,
    setup,
    slow_fast_tags,
    target_of,
)
from tests.factories import (
    OUTSIDER,
    cc_legal_heroes,
    clean_card_db,
    cut,
    cut_tag,
    put,
    put_tag,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.domain.rules import Rule

RULES = (
    rule(1, "aggro", cut_tag("slow"), put_tag("fast")),
    rule(2, "aggro", *swap((F0,), (S0,))),
    rule(3, "slow", cut(F1)),
    rule(4, "aggro", *swap((F1,), (OUTSIDER,))),
    rule(5, "slow", put(S0)),
)


@pytest.fixture
def cards(card_db: CardDatabase) -> CardDatabase:
    base = cc_legal_heroes(
        clean_card_db(card_db), "Aurora, Shooting Star", "Dorinthea Ironsong"
    )
    return CardDatabase({card.key: card for card in base}, version=base.version)


@pytest.mark.slow
@settings(
    max_examples=60,
    deadline=None,
    derandomize=True,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    moves=st.tuples(st.integers(0, 3), st.integers(0, 3)),
    added=st.integers(0, 2),
    chosen=st.sets(st.integers(0, len(RULES) - 1)),
    picks=st.lists(st.booleans(), min_size=8, max_size=8),
)
def test_preserve_reaches_target_or_errors(
    cards: CardDatabase,
    moves: tuple[int, int],
    added: int,
    chosen: set[int],
    picks: list[bool],
) -> None:
    deltas = {(MAIN, F0): -moves[0], (SIDE, F0): moves[0]}
    deltas |= {(MAIN, F1): -moves[1], (SIDE, F1): moves[1], (SIDE, OUTSIDER): added}
    rules: list[Rule] = [RULES[i] for i in sorted(chosen)]
    inputs = setup(
        cards, {k: v for k, v in deltas.items() if v}, *rules, tags=slow_fast_tags()
    )
    wanted: dict = {}
    flips = iter(picks * 4)
    for effect in inputs.analysis.causes:
        for change in effect.matchups:
            hero = change.before.matchup.key
            if Choice.PRESERVE in inputs.report.choices_for(effect.cause, hero):
                choice = Choice.PRESERVE if next(flips) else Choice.FOLLOW
                wanted[(effect.cause, hero)] = choice
    for result in preserve(inputs, wanted):
        if result.error is None:
            config = applied(inputs, result).resolved.config
            target = target_of(inputs, result, wanted)
            assert config.match_deck == target.match_deck
            assert config.loadout == target.loadout
        else:
            assert result.error.code == NO_PROGRESS
