"""Tests for resolving a deck's matchups from in-memory inputs."""

import datetime as dt
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import (
    FlagLevel,
    Format,
    MatchupStatus,
    TurnOrder,
)
from fab_sideboard_companion.domain.flags import Flag
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.pitch_warning import PitchWarningSettings
from fab_sideboard_companion.domain.rules import GENERAL, Condition, Rule
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine.deck_resolution import (
    HERO_NOT_IN_DATA,
    DeckInputs,
    LoadoutChoiceNeededError,
    resolve_deck,
    resolve_deck_matchup,
)
from fab_sideboard_companion.engine.validate import PITCH_SHIFT
from tests.factories import (
    FILLERS,
    SIDE_FILLERS,
    SPARE_HEAD,
    cc_legal_heroes,
    clean_card_db,
    clean_decklist,
    cut,
    deck_swap,
    put,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fab_sideboard_companion.cards.database import CardDatabase

TODAY = dt.date(2026, 11, 20)
AURORA = CardKey("Aurora, Shooting Star")
GONE_HERO = CardKey("Nobody Here")
OUT, IN = FILLERS[0], SIDE_FILLERS[0]
LEFT_OUT = Flag.create(FlagLevel.ERROR, "deck.test_left_out", "A card is gone", "x")


@pytest.fixture
def cards(card_db: CardDatabase) -> CardDatabase:
    return cc_legal_heroes(clean_card_db(card_db), AURORA.name)


def deck_inputs(
    cards: CardDatabase,
    *matchups: Matchup,
    extra_loadout: Mapping[CardKey, int] | None = None,
) -> DeckInputs:
    """Return a clean CC deck whose aggro rule swaps one filler."""
    base = clean_decklist(cards)
    decklist = DeckList(
        base.hero,
        cards,
        main=dict(base.main),
        side_cards=dict(base.side_cards),
        default_loadout={**base.default_loadout, **(extra_loadout or {})},
        side_equipment=dict(base.side_equipment),
    )
    swap = Rule(
        id="00000000-0000-4000-8000-0000000000a1",
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"aggro"})),
        lines=(
            cut(OUT),
            put(IN),
        ),
        priority=0,
    )
    return DeckInputs(
        deck_id=1,
        name="In memory",
        format=Format.CC,
        decklist=decklist,
        loadout_choice=None,
        tags=DeckTags().add_opponent_tag(AURORA, "aggro"),
        rules=(swap,),
        matchups=matchups,
        pair_acks=frozenset(),
    )


def test_resolve_deck_without_session(cards: CardDatabase) -> None:
    matchup = Matchup(hero=AURORA, note="Keep")
    (result,) = resolve_deck(deck_inputs(cards, matchup), cards, today=TODAY)
    assert result.matchup == matchup
    assert result.resolved.config.match_deck[OUT] == 2
    assert result.resolved.config.match_deck[IN] == 1
    assert result.status is MatchupStatus.READY


def test_pitch_warning_from_inputs(cards: CardDatabase) -> None:
    matchup = Matchup(hero=AURORA)
    inputs = deck_inputs(cards, matchup)
    # One red filler out, one blue card in.
    blue = inputs.rules[0].replace(lines=(*deck_swap({OUT: 1}, {SIDE_FILLERS[1]: 1}),))
    inputs = replace(inputs, rules=(blue,))
    (noted,) = resolve_deck(inputs, cards, today=TODAY)
    assert PITCH_SHIFT in {f.code for f in noted.resolved.config.flags}
    assert noted.status is MatchupStatus.READY
    off = replace(inputs, pitch_warning=PitchWarningSettings(enabled=False))
    (result,) = resolve_deck(off, cards, today=TODAY)
    assert PITCH_SHIFT not in {f.code for f in result.resolved.config.flags}
    assert result.status is MatchupStatus.READY


def test_resolve_deck_matchup_unsaved_matchup(cards: CardDatabase) -> None:
    inputs = deck_inputs(cards)
    unsaved = Matchup(hero=AURORA)
    result = resolve_deck_matchup(inputs, unsaved, cards, today=TODAY)
    assert result.matchup == unsaved
    assert result.resolved.config.match_deck[IN] == 1


def test_resolve_deck_needs_loadout_choice(cards: CardDatabase) -> None:
    inputs = deck_inputs(cards, extra_loadout={SPARE_HEAD: 1})
    with pytest.raises(LoadoutChoiceNeededError, match="In memory"):
        resolve_deck(inputs, cards, today=TODAY)
    with pytest.raises(LoadoutChoiceNeededError):
        resolve_deck_matchup(inputs, Matchup(hero=AURORA), cards, today=TODAY)


def test_gone_hero_still_resolves_its_swaps(cards: CardDatabase) -> None:
    """Without its card, the hero's tags still pick rules, so it prints its swaps."""
    inputs = deck_inputs(cards, Matchup(hero=GONE_HERO))
    tags = inputs.tags.add_opponent_tag(GONE_HERO, "aggro")
    inputs = replace(inputs, tags=tags, left_out=(LEFT_OUT,))
    (result,) = resolve_deck(inputs, cards, today=TODAY)
    assert result.resolved.config.match_deck[IN] == 1
    assert result.resolved.config.match_deck[OUT] == result.start.match_deck[OUT] - 1
    codes = sorted(f.code for f in result.resolved.config.flags)
    assert codes == [LEFT_OUT.code, HERO_NOT_IN_DATA]
    assert result.status is MatchupStatus.NEEDS_ATTENTION


def test_left_out_flags_on_every_result(cards: CardDatabase) -> None:
    matchups = (Matchup(hero=AURORA), Matchup(hero=GONE_HERO))
    inputs = replace(deck_inputs(cards, *matchups), left_out=(LEFT_OUT,))
    results = resolve_deck(inputs, cards, today=TODAY)
    assert [r.matchup for r in results] == list(matchups)
    assert all(LEFT_OUT in tuple(r.resolved.config.flags) for r in results)


def test_archived_status(cards: CardDatabase) -> None:
    live = Matchup(hero=AURORA)
    kept = live.replace(archived=True)
    found = resolve_deck(deck_inputs(cards, kept), cards, today=TODAY)
    assert [r.status for r in found] == [MatchupStatus.ARCHIVED]
    (normal,) = resolve_deck(deck_inputs(cards, live), cards, today=TODAY)
    assert normal.status is not MatchupStatus.ARCHIVED
    assert found[0].resolved == normal.resolved


def test_target_matchup_resolves_without_hero_flags(cards: CardDatabase) -> None:
    target = Matchup(hero=CardKey("@tag:aggro"))
    (result,) = resolve_deck(deck_inputs(cards, target), cards, today=TODAY)
    assert result.resolved.config.match_deck[IN] == 1
    assert result.status is MatchupStatus.READY
    order = target.effective_turn_order(
        TurnOrder.SECOND, result.tags.turn_order(target.hero)
    )
    assert order is TurnOrder.SECOND
