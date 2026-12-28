"""Tests for the resolve service over the store (``store/resolution.py``)."""

import datetime as dt
from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import (
    EquipZone,
    FlagLevel,
    Format,
    MatchupStatus,
    Pitch,
    PlanKind,
    TurnOrder,
)
from fab_sideboard_companion.domain.loadout import (
    DerivedLoadout,
    assign_modular,
    derive_default,
)
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.pitch_warning import PitchWarningSettings
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    Condition,
    HeroScope,
    Rule,
    RulePair,
)
from fab_sideboard_companion.domain.tag_formula import TagFormula
from fab_sideboard_companion.domain.tags import DeckTags, TagRanking
from fab_sideboard_companion.engine import matchup as engine_matchup
from fab_sideboard_companion.engine.actions import NOT_FULLY_APPLIED
from fab_sideboard_companion.engine.config import default_config
from fab_sideboard_companion.engine.deck_resolution import (
    HERO_NOT_IN_DATA,
    LoadoutChoiceNeededError,
    MatchupResult,
    resolve_deck,
)
from fab_sideboard_companion.engine.resolve import ResolveInputs
from fab_sideboard_companion.engine.stacking import STACKING
from fab_sideboard_companion.engine.tags import inferred_tags
from fab_sideboard_companion.engine.validate import PITCH_SHIFT
from fab_sideboard_companion.store.db import (
    dispose_engines,
    get_engine,
    get_session,
    open_library,
)
from fab_sideboard_companion.store.models import decode_choice
from fab_sideboard_companion.store.plans import (
    MatchupNotFoundError,
    acknowledge_pair,
    add_rule_last,
    create_matchup,
    list_rules,
    save_matchup,
    save_rule,
    save_tags,
)
from fab_sideboard_companion.store.repo import (
    CARD_NOT_IN_DATA,
    DeckNotFoundError,
    add_version,
    create_deck,
    latest_version,
    load_latest,
    set_loadout_choice,
    set_modular_zones,
    set_pitch_warning,
)
from fab_sideboard_companion.store.resolution import (
    current_tags,
    deck_checks,
    load_inputs,
    not_started,
    resolve_all,
    resolve_matchup,
)
from tests.factories import (
    FILLERS,
    LOADOUT_BLADE_A,
    LOADOUT_BLADE_B,
    LOADOUT_CHEST,
    LOADOUT_HEAD,
    SIDE_FILLERS,
    SPARE_HEAD,
    cc_legal_heroes,
    clean_card_db,
    clean_decklist,
    cut,
    put,
    swap_lines,
    tag_swap,
)

if TYPE_CHECKING:
    from pathlib import Path

    from sqlmodel import Session

    from fab_sideboard_companion.store.models import Deck

TODAY = dt.date(2026, 11, 20)
AURORA = CardKey("Aurora, Shooting Star")
BRAVO = CardKey("Bravo, Star of the Show")
BOLFAR = CardKey("Bolfar, Bear Hands")
DORINTHEA = CardKey("Dorinthea Ironsong")
KANO = CardKey("Kano")
RED_A, RED_B = FILLERS[0], FILLERS[1]
RED_SIDE, BLUE_SIDE = SIDE_FILLERS
OUTSIDER = CardKey("Outsider", Pitch.RED)
GENERAL_1 = "00000000-0000-4000-8000-0000000000a1"
GENERAL_2 = "00000000-0000-4000-8000-0000000000a2"
HERO_RULE = "00000000-0000-4000-8000-0000000000b1"
SECOND_HERO_RULE = "00000000-0000-4000-8000-0000000000b2"
NOTE = "Keep the blades"


@pytest.fixture
def cards(card_db: CardDatabase) -> CardDatabase:
    return cc_legal_heroes(clean_card_db(card_db), AURORA.name)


def swap_rule(rule_id: str, priority: int) -> Rule:
    """Return a general rule vs aggro: one red filler for the red side filler."""
    return Rule(
        id=rule_id,
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"aggro"})),
        lines=(
            cut(RED_A),
            put(RED_SIDE),
        ),
        priority=priority,
    )


def bravo_rule() -> Rule:
    """Return a Bravo rule: a red filler for a blue one (a pitch-shift warning)."""
    return Rule(
        id=HERO_RULE,
        scope=HeroScope(hero=BRAVO),
        lines=(
            cut(RED_B),
            put(BLUE_SIDE),
        ),
        priority=0,
    )


def stored_tags() -> DeckTags:
    return (
        DeckTags()
        .add_opponent_tag(AURORA, "aggro")
        .add_role_tag(RED_A, "finisher")
        .lock(FILLERS[2])
    )


def stored_deck(session: Session, cards: CardDatabase) -> Deck:
    """Return a CC deck with tags, three rules, two matchups and a pair ack.

    Aurora (aggro) gets both general rules (stacking, acknowledged): Ready.
    Bravo gets its hero rule (a pitch shift, not acknowledged): Needs attention.
    """
    deck = create_deck(
        session,
        name="Gravy",
        deck_format=Format.CC,
        decklist=clean_decklist(cards),
        card_db_version="v1",
    )
    save_tags(session, deck, stored_tags())
    for rule in (swap_rule(GENERAL_1, 0), swap_rule(GENERAL_2, 1), bravo_rule()):
        save_rule(session, deck, rule)
    create_matchup(session, deck, Matchup(hero=AURORA, note=NOTE))
    create_matchup(session, deck, Matchup(hero=BRAVO, note=NOTE))
    acknowledge_pair(session, deck, RulePair.of(GENERAL_1, GENERAL_2))
    return deck


def deck_id(deck: Deck) -> int:
    assert deck.id is not None
    return deck.id


def direct(cards: CardDatabase, matchup: Matchup) -> MatchupResult:
    """Resolve ``matchup`` with the engine alone, from the same inputs."""
    decklist = clean_decklist(cards)
    derived = derive_default(decklist.default_loadout, cards, decklist.hero)
    assert isinstance(derived, DerivedLoadout)
    start = default_config(decklist, derived)
    tags = stored_tags().sync_rankings(
        {key: inferred_tags(cards.get(key)) for key in decklist.card_keys}
    )
    rules = (swap_rule(GENERAL_1, 0), bravo_rule(), swap_rule(GENERAL_2, 1))
    inputs = ResolveInputs(decklist, cards, tags, rules, matchup)
    resolved = engine_matchup.resolve_matchup(start, inputs, fmt=Format.CC, today=TODAY)
    pairs = {RulePair.of(GENERAL_1, GENERAL_2)}
    return MatchupResult(
        matchup,
        resolved,
        engine_matchup.open_flags(resolved, matchup, pairs),
        engine_matchup.matchup_status(resolved, matchup, pairs),
        start,
        tags,
    )


def test_resolve_all_from_db(tmp_path: Path, cards: CardDatabase) -> None:
    db_file = tmp_path / "library.db"
    open_library(db_file)
    with get_session(get_engine(db_file)) as session:
        saved_id = deck_id(stored_deck(session, cards))
        session.commit()
    dispose_engines()

    with get_session(get_engine(db_file)) as session:
        results = resolve_all(session, saved_id, cards, today=TODAY)
    dispose_engines()
    aurora, bravo = results
    assert aurora == direct(cards, Matchup(hero=AURORA, note=NOTE))
    assert bravo == direct(cards, Matchup(hero=BRAVO, note=NOTE))
    assert aurora.status is MatchupStatus.READY
    assert aurora.open_flags == ()
    assert STACKING in {f.code for f in aurora.resolved.config.flags}
    assert aurora.resolved.config.match_deck[RED_A] == 1
    assert bravo.status is MatchupStatus.READY
    assert [f.code for f in bravo.resolved.config.flags] == [PITCH_SHIFT]


def test_resolve_uses_stored_pitch_warning(
    session: Session, cards: CardDatabase
) -> None:
    first = deck_id(stored_deck(session, cards))
    second_deck = create_deck(
        session,
        name="Second",
        deck_format=Format.CC,
        decklist=clean_decklist(cards),
        card_db_version="v1",
    )
    save_tags(session, second_deck, stored_tags())
    add_rule_last(session, second_deck, bravo_rule().replace(id=SECOND_HERO_RULE))
    create_matchup(session, second_deck, Matchup(hero=BRAVO))
    ids = (first, deck_id(second_deck))
    for saved_id in ids:
        before = resolve_matchup(session, saved_id, PlanKey(BRAVO), cards, today=TODAY)
        assert [f.code for f in before.resolved.config.flags] == [PITCH_SHIFT]
    set_pitch_warning(session, PitchWarningSettings(enabled=False))
    for saved_id in ids:
        assert load_inputs(session, saved_id, cards).pitch_warning.enabled is False
        after = resolve_matchup(session, saved_id, PlanKey(BRAVO), cards, today=TODAY)
        assert tuple(after.resolved.config.flags) == ()


def test_result_carries_start_config(session: Session, cards: CardDatabase) -> None:
    saved_id = deck_id(stored_deck(session, cards))
    decklist = clean_decklist(cards)
    derived = derive_default(decklist.default_loadout, cards, decklist.hero)
    assert isinstance(derived, DerivedLoadout)
    expected = default_config(decklist, derived)
    results = resolve_all(session, saved_id, cards, today=TODAY)
    assert [r.start for r in results] == [expected, expected]
    assert (
        resolve_matchup(session, saved_id, PlanKey(AURORA), cards, today=TODAY).start
        == expected
    )


def test_result_carries_synced_tags(session: Session, cards: CardDatabase) -> None:
    saved_id = deck_id(stored_deck(session, cards))
    expected = stored_tags().sync_rankings(
        {key: inferred_tags(cards.get(key)) for key in clean_decklist(cards).card_keys}
    )
    results = resolve_all(session, saved_id, cards, today=TODAY)
    assert [r.tags for r in results] == [expected, expected]
    one = resolve_matchup(session, saved_id, PlanKey(BRAVO), cards, today=TODAY)
    assert one.tags == expected
    assert expected.rankings


def test_combined_tag_follows_the_decklist(
    session: Session, cards: CardDatabase
) -> None:
    """Only the formula is stored: cards join and leave without an edit."""
    decklist = clean_decklist(cards)
    deck = stored_deck(session, cards)
    formula = TagFormula(op="all", parts=("pitch:1", "type:action"))
    save_tags(session, deck, stored_tags().set_combined("Red actions", formula))

    def ranked(current: DeckList) -> set[CardKey]:
        tags = current_tags(session, deck, current, cards)
        return set(tags.ranking("Red actions").order)

    full = ranked(decklist)
    assert RED_B in full
    assert full == {
        key
        for key in decklist.card_keys
        if formula.matches(inferred_tags(cards.get(key)))
    }
    main = {key: n for key, n in decklist.main.items() if key != RED_B}
    without = DeckList(decklist.hero, cards, main=main)
    assert ranked(without) == {k for k in without.card_keys if k in full}
    assert RED_B not in ranked(without)
    assert ranked(decklist) == full


def test_resolve_matchup_one_hero(session: Session, cards: CardDatabase) -> None:
    saved_id = deck_id(stored_deck(session, cards))
    by_hero = {
        r.matchup.hero: r for r in resolve_all(session, saved_id, cards, today=TODAY)
    }
    for hero in (AURORA, BRAVO):
        one = resolve_matchup(session, saved_id, PlanKey(hero), cards, today=TODAY)
        assert one == by_hero[hero]


def test_resolve_matchup_unknown_hero_raises(
    session: Session, cards: CardDatabase
) -> None:
    saved_id = deck_id(stored_deck(session, cards))
    with pytest.raises(MatchupNotFoundError, match="Bolfar"):
        resolve_matchup(session, saved_id, PlanKey(BOLFAR), cards, today=TODAY)
    with pytest.raises(DeckNotFoundError):
        resolve_matchup(session, saved_id + 1, PlanKey(AURORA), cards, today=TODAY)
    with pytest.raises(DeckNotFoundError):
        resolve_all(session, saved_id + 1, cards, today=TODAY)


def test_non_white_hero_raises(session: Session, cards: CardDatabase) -> None:
    saved_id = deck_id(stored_deck(session, cards))
    red_bravo = CardKey(BRAVO.name, Pitch.RED)
    with pytest.raises(ValueError, match="pitchless"):
        resolve_matchup(session, saved_id, PlanKey(red_bravo), cards, today=TODAY)


def test_disabled_rule_not_applied_from_db(
    session: Session, cards: CardDatabase
) -> None:
    deck = stored_deck(session, cards)
    disabled = Matchup(hero=AURORA, note=NOTE, disabled_rule_ids=frozenset({GENERAL_1}))
    save_matchup(session, deck, disabled)
    result = resolve_matchup(
        session, deck_id(deck), PlanKey(AURORA), cards, today=TODAY
    )
    assert result.matchup == disabled
    assert result.resolved.config.match_deck[RED_A] == 2
    assert STACKING not in {f.code for f in result.resolved.config.flags}
    assert result == direct(cards, disabled)


def test_pair_ack_quiets_stacking_from_db(
    session: Session, cards: CardDatabase
) -> None:
    deck = create_deck(
        session,
        name="Gravy",
        deck_format=Format.CC,
        decklist=clean_decklist(cards),
        card_db_version="v1",
    )
    save_tags(session, deck, stored_tags())
    save_rule(session, deck, swap_rule(GENERAL_1, 0))
    save_rule(session, deck, swap_rule(GENERAL_2, 1))
    create_matchup(session, deck, Matchup(hero=AURORA, note=NOTE))
    before = resolve_matchup(
        session, deck_id(deck), PlanKey(AURORA), cards, today=TODAY
    )
    assert [f.code for f in before.open_flags] == [STACKING]
    assert before.status is MatchupStatus.NEEDS_ATTENTION
    acknowledge_pair(session, deck, RulePair.of(GENERAL_2, GENERAL_1))
    after = resolve_matchup(session, deck_id(deck), PlanKey(AURORA), cards, today=TODAY)
    assert after.open_flags == ()
    assert after.status is MatchupStatus.READY


def red_keys(decklist: DeckList) -> set[CardKey]:
    return {k for k in decklist.card_keys if k.pitch is Pitch.RED}


def test_stale_rankings_synced_before_resolving(
    session: Session, cards: CardDatabase
) -> None:
    decklist = clean_decklist(cards)
    deck = create_deck(
        session,
        name="Gravy",
        deck_format=Format.CC,
        decklist=decklist,
        card_db_version="v1",
    )
    # OUTSIDER is not in the decklist; every red card but RED_B is missing.
    stale = TagRanking("pitch:1", (RED_B, OUTSIDER))
    save_tags(session, deck, DeckTags(rankings=frozenset({stale})))
    synced = current_tags(session, deck, decklist, cards).ranking("pitch:1")
    assert synced.order[0] == RED_B
    assert OUTSIDER not in synced
    assert set(synced.order) == red_keys(decklist)
    assert synced.order[1:] == tuple(sorted(red_keys(decklist) - {RED_B}))

    # Resolving uses the synced ranking: the tag swap cuts its top card.
    save_rule(session, deck, top_red_cut())
    create_matchup(session, deck, Matchup(hero=AURORA))
    tags = DeckTags(rankings=frozenset({stale})).add_opponent_tag(AURORA, "aggro")
    save_tags(session, deck, tags)
    (result,) = resolve_all(session, deck_id(deck), cards, today=TODAY)
    assert result.resolved.config.match_deck[RED_B] == 2

    # RED_B leaves (no tag save): it is dropped from the ranking, the cut
    # takes the next card.
    main = dict(decklist.main)
    del main[RED_B]
    without = DeckList(
        decklist.hero,
        cards,
        main=main,
        side_cards=dict(decklist.side_cards),
        default_loadout=dict(decklist.default_loadout),
        side_equipment=dict(decklist.side_equipment),
    )
    add_version(session, deck, without)
    latest = latest_version(session, deck, cards)
    gone = current_tags(session, deck, latest, cards).ranking("pitch:1")
    assert RED_B not in gone
    assert gone.order == synced.order[1:]
    (result,) = resolve_all(session, deck_id(deck), cards, today=TODAY)
    assert result.resolved.config.match_deck[gone.order[0]] == 2

    # Known limit: RED_B returns with no tag save in between; it keeps its
    # stored top slot instead of joining at the bottom.
    add_version(session, deck, decklist)
    latest = latest_version(session, deck, cards)
    back = current_tags(session, deck, latest, cards).ranking("pitch:1")
    assert back.order[0] == RED_B
    assert back == synced
    (result,) = resolve_all(session, deck_id(deck), cards, today=TODAY)
    assert result.resolved.config.match_deck[RED_B] == 2


def top_red_cut() -> Rule:
    """Return a general rule vs aggro: cut the top red card, add a blue one."""
    return Rule(
        id=GENERAL_1,
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"aggro"})),
        lines=(*tag_swap("pitch:1", "pitch:3", 1),),
        priority=0,
    )


def test_needs_loadout_choice_raises(session: Session, cards: CardDatabase) -> None:
    base = clean_decklist(cards)
    two_heads = DeckList(
        base.hero,
        cards,
        main=dict(base.main),
        side_cards=dict(base.side_cards),
        default_loadout={**base.default_loadout, SPARE_HEAD: 1},
    )
    loadout = derive_default(two_heads.default_loadout, cards, two_heads.hero)
    assert not isinstance(loadout, DerivedLoadout)
    assert LOADOUT_HEAD in two_heads.default_loadout
    deck = create_deck(
        session,
        name="Two heads",
        deck_format=Format.CC,
        decklist=two_heads,
        card_db_version="v1",
    )
    create_matchup(session, deck, Matchup(hero=AURORA))
    with pytest.raises(LoadoutChoiceNeededError, match="Two heads"):
        resolve_all(session, deck_id(deck), cards, today=TODAY)
    with pytest.raises(LoadoutChoiceNeededError):
        resolve_matchup(session, deck_id(deck), PlanKey(AURORA), cards, today=TODAY)


def test_missing_matchup_raises_before_loading(
    session: Session, cards: CardDatabase
) -> None:
    base = clean_decklist(cards)
    two_heads = DeckList(
        base.hero,
        cards,
        main=dict(base.main),
        side_cards=dict(base.side_cards),
        default_loadout={**base.default_loadout, SPARE_HEAD: 1},
    )
    deck = create_deck(
        session,
        name="Two heads",
        deck_format=Format.CC,
        decklist=two_heads,
        card_db_version="v1",
    )
    with pytest.raises(MatchupNotFoundError):
        resolve_matchup(session, deck_id(deck), PlanKey(AURORA), cards, today=TODAY)


def test_load_inputs_then_resolve_changed_rules(
    session: Session, cards: CardDatabase
) -> None:
    deck = stored_deck(session, cards)
    saved_id = deck_id(deck)
    stored_rules = list_rules(session, deck)
    before = resolve_all(session, saved_id, cards, today=TODAY)
    inputs = load_inputs(session, saved_id, cards)
    assert resolve_deck(inputs, cards, today=TODAY) == before

    changed = Rule(
        id=GENERAL_2,
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"aggro"})),
        lines=(cut(RED_A, 2),),
        priority=1,
    )
    rules = tuple(changed if r.id == GENERAL_2 else r for r in inputs.rules)
    aurora, _ = resolve_deck(replace(inputs, rules=rules), cards, today=TODAY)

    assert before[0].resolved.config.match_deck[RED_A] == 1
    assert aurora.resolved.config.match_deck[RED_A] == 0
    assert resolve_all(session, saved_id, cards, today=TODAY) == before
    assert list_rules(session, deck) == stored_rules


def test_load_inputs_other_card_version(session: Session, cards: CardDatabase) -> None:
    saved_id = deck_id(stored_deck(session, cards))
    other = CardDatabase({card.key: card for card in cards}, version="v2")
    inputs = load_inputs(session, saved_id, other)
    assert len(resolve_deck(inputs, other, today=TODAY)) == 2
    with pytest.raises(ValueError, match="v1, not v2"):
        resolve_all(session, saved_id, other, today=TODAY)


def test_card_data_version_mismatch_raises(
    session: Session, cards: CardDatabase
) -> None:
    saved_id = deck_id(stored_deck(session, cards))
    by_key = {card.key: card for card in cards}
    other = CardDatabase(by_key, version="v2")
    with pytest.raises(ValueError, match="v1, not v2"):
        resolve_all(session, saved_id, other, today=TODAY)
    with pytest.raises(ValueError, match="v1, not v2"):
        resolve_matchup(session, saved_id, PlanKey(AURORA), other, today=TODAY)
    with pytest.raises(ValueError, match="v1, not v2"):
        not_started(session, saved_id, other)
    same = CardDatabase(by_key, version="v1")
    assert len(resolve_all(session, saved_id, same, today=TODAY)) == 2


def test_nothing_written(session: Session, cards: CardDatabase) -> None:
    saved_id = deck_id(stored_deck(session, cards))
    session.commit()
    resolve_all(session, saved_id, cards, today=TODAY)
    resolve_matchup(session, saved_id, PlanKey(BRAVO), cards, today=TODAY)
    not_started(session, saved_id, cards)
    assert not session.new
    assert not session.dirty
    assert not session.deleted


def test_not_started_excludes_existing(session: Session, cards: CardDatabase) -> None:
    deck = create_deck(
        session,
        name="Gravy",
        deck_format=Format.CC,
        decklist=clean_decklist(cards),
        card_db_version="v1",
    )
    legal = [card.key for card in cards.heroes(Format.CC)]
    assert BRAVO in legal
    assert KANO not in legal
    assert [c.key for c in not_started(session, deck_id(deck), cards)] == legal

    create_matchup(session, deck, Matchup(hero=BRAVO))
    create_matchup(session, deck, Matchup(hero=KANO))  # not legal: no effect
    expected = [key for key in legal if key != BRAVO]
    assert [c.key for c in not_started(session, deck_id(deck), cards)] == expected

    other = create_deck(
        session,
        name="Other",
        deck_format=Format.CC,
        decklist=clean_decklist(cards),
        card_db_version="v1",
    )
    create_matchup(session, other, Matchup(hero=DORINTHEA))
    assert [c.key for c in not_started(session, deck_id(deck), cards)] == expected
    assert [c.key for c in not_started(session, deck_id(other), cards)] == [
        key for key in legal if key != DORINTHEA
    ]


@pytest.mark.parametrize("cut_tag", ["finisher", "no-card-has-this"])
def test_new_general_tag_rule_resolves(
    session: Session, cards: CardDatabase, cut_tag: str
) -> None:
    deck = create_deck(
        session,
        name="Gravy",
        deck_format=Format.CC,
        decklist=clean_decklist(cards),
        card_db_version="v1",
    )
    save_tags(session, deck, stored_tags())
    create_matchup(session, deck, Matchup(hero=AURORA, note=NOTE))
    rule = Rule(
        id=GENERAL_1,
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"aggro"})),
        lines=(*tag_swap(cut_tag, "pitch:3", 1),),
        priority=0,
    )
    add_rule_last(session, deck, rule)
    (result,) = resolve_all(session, deck_id(deck), cards, today=TODAY)
    config = result.resolved.config
    if cut_tag == "finisher":
        assert config.match_deck[RED_A] == 2
        assert config.match_deck[BLUE_SIDE] == 1
        assert not config.flags.errors
    else:
        assert config.match_deck[RED_A] == 3
        assert {f.code for f in config.flags.errors} == {NOT_FULLY_APPLIED}


def fewer(cards: CardDatabase, *keys: CardKey) -> CardDatabase:
    """Return ``cards`` without ``keys``, still version "v1"."""
    return CardDatabase(
        {card.key: card for card in cards if card.key not in keys}, version="v1"
    )


def test_left_out_card_is_an_error_on_every_matchup(
    session: Session, cards: CardDatabase
) -> None:
    saved_id = deck_id(stored_deck(session, cards))
    gone = fewer(cards, FILLERS[5])
    results = resolve_all(session, saved_id, gone, today=TODAY)
    assert len(results) == 2
    for result in results:
        assert CARD_NOT_IN_DATA in {f.code for f in result.open_flags}
        assert result.status is MatchupStatus.NEEDS_ATTENTION
    one = resolve_matchup(session, saved_id, PlanKey(AURORA), gone, today=TODAY)
    assert one == results[0]
    back = resolve_all(session, saved_id, cards, today=TODAY)
    assert back[0].status is MatchupStatus.READY


def test_matchup_without_the_left_out_card_still_resolves(
    session: Session, cards: CardDatabase
) -> None:
    saved_id = deck_id(stored_deck(session, cards))
    gone = fewer(cards, FILLERS[5])
    aurora, bravo = resolve_all(session, saved_id, gone, today=TODAY)
    assert aurora.resolved.config.match_deck[RED_SIDE] == 2
    assert aurora.resolved.config.match_deck[RED_A] == 1
    assert bravo.resolved.config.match_deck[BLUE_SIDE] == 1
    assert FILLERS[5] not in aurora.resolved.config.match_deck


def test_deck_checks_include_left_out_cards(
    session: Session, cards: CardDatabase
) -> None:
    deck = stored_deck(session, cards)
    gone = fewer(cards, FILLERS[5])
    stored = load_latest(session, deck, gone)
    flags = deck_checks(stored, gone, Format.CC, None, TODAY)
    (left,) = [f for f in flags if f.code == CARD_NOT_IN_DATA]
    assert left.subject == str(FILLERS[5])
    whole = load_latest(session, deck, cards)
    codes = {f.code for f in deck_checks(whole, cards, Format.CC, None, TODAY)}
    assert CARD_NOT_IN_DATA not in codes


@pytest.mark.parametrize(
    "choice",
    [
        # The rest of the choice still fits: it is used.
        {SPARE_HEAD: 1, LOADOUT_CHEST: 1},
        # Nothing is left of it: the main equipment overflows, so it is asked.
        {SPARE_HEAD: 1},
    ],
)
def test_loadout_choice_with_a_left_out_card(
    session: Session, cards: CardDatabase, choice: dict[CardKey, int]
) -> None:
    base = clean_decklist(cards)
    other_head = CardKey("Other Head")
    extra = cards.get(SPARE_HEAD).model_copy(update={"key": other_head})
    bigger = CardDatabase(
        {**{c.key: c for c in cards}, other_head: extra}, version="v1"
    )
    three_heads = DeckList(
        base.hero,
        bigger,
        main=dict(base.main),
        side_cards=dict(base.side_cards),
        default_loadout={**base.default_loadout, SPARE_HEAD: 1, other_head: 1},
    )
    deck = create_deck(
        session,
        name="Heads",
        deck_format=Format.CC,
        decklist=three_heads,
        card_db_version="v1",
    )
    set_loadout_choice(session, deck, choice)
    create_matchup(session, deck, Matchup(hero=AURORA))
    gone = fewer(bigger, SPARE_HEAD)
    stored = load_latest(session, deck, gone)
    kept = stored.loadout_choice(Counter(choice))
    if LOADOUT_CHEST in choice:
        assert kept == Counter({LOADOUT_CHEST: 1})
        (result,) = resolve_all(session, deck_id(deck), gone, today=TODAY)
        assert result.start.loadout.items == (LOADOUT_CHEST,)
    else:
        assert kept is None
        with pytest.raises(LoadoutChoiceNeededError):
            resolve_all(session, deck_id(deck), gone, today=TODAY)
    assert decode_choice(deck.default_loadout_choice) == Counter(choice)


@pytest.mark.parametrize("hero_rule", [False, True])
def test_rule_naming_a_left_out_card_resolves(
    session: Session, cards: CardDatabase, *, hero_rule: bool
) -> None:
    deck = create_deck(
        session,
        name="Gravy",
        deck_format=Format.CC,
        decklist=clean_decklist(cards),
        card_db_version="v1",
    )
    save_tags(session, deck, stored_tags())
    lines = (
        cut(RED_A),
        put(RED_SIDE),
        *swap_lines(LOADOUT_HEAD, SPARE_HEAD),
        *swap_lines(LOADOUT_BLADE_B, LOADOUT_BLADE_A),
    )
    rule = Rule(
        id=GENERAL_1,
        scope=HeroScope(hero=AURORA) if hero_rule else GENERAL,
        condition=None if hero_rule else Condition(opponent_tags=frozenset({"aggro"})),
        lines=lines,
        priority=0,
    )
    save_rule(session, deck, rule)
    create_matchup(session, deck, Matchup(hero=AURORA, note=NOTE))
    gone = fewer(cards, RED_A, SPARE_HEAD, LOADOUT_BLADE_A)
    (result,) = resolve_all(session, deck_id(deck), gone, today=TODAY)
    codes = [f.code for f in result.resolved.config.flags]
    assert NOT_FULLY_APPLIED in codes
    assert codes.count(CARD_NOT_IN_DATA) == 3
    assert result.status is MatchupStatus.NEEDS_ATTENTION


def test_matchup_of_a_hero_gone_from_the_card_data(
    session: Session, cards: CardDatabase
) -> None:
    saved_id = deck_id(stored_deck(session, cards))
    gone = fewer(cards, BRAVO, FILLERS[5])
    aurora, bravo = resolve_all(session, saved_id, gone, today=TODAY)
    assert aurora.resolved.config.match_deck[RED_A] == 1
    flags = tuple(bravo.resolved.config.flags)
    # Resolved like any matchup (it prints its swaps), with both Errors.
    assert {CARD_NOT_IN_DATA, HERO_NOT_IN_DATA} <= {f.code for f in flags}
    hero_flag = next(f for f in flags if f.code == HERO_NOT_IN_DATA)
    assert hero_flag.message == f"{BRAVO.name} is not in the card data v1"
    assert hero_flag.level is FlagLevel.ERROR
    assert bravo.status is MatchupStatus.NEEDS_ATTENTION
    assert (
        resolve_matchup(session, saved_id, PlanKey(BRAVO), gone, today=TODAY) == bravo
    )


def test_one_builtin_plan_reads_plain_choice(
    session: Session, cards: CardDatabase
) -> None:
    deck = stored_deck(session, cards)
    save_matchup(session, deck, Matchup(hero=AURORA, turn_order=TurnOrder.SECOND))
    create_matchup(session, deck, Matchup(hero=AURORA, kind=PlanKind.FIRST))
    first = PlanKey(AURORA, PlanKind.FIRST)
    one = resolve_matchup(session, deck_id(deck), first, cards, today=TODAY)
    assert one.plain_turn_order is TurnOrder.SECOND
    (listed,) = (
        r
        for r in resolve_all(session, deck_id(deck), cards, today=TODAY)
        if r.matchup.key == first
    )
    assert listed == one


def test_stored_modular_zone_used(session: Session, card_db: CardDatabase) -> None:
    """Resolving and the deck checks place a modular item where it was saved."""
    plating = CardKey("Adaptive Plating")
    decklist = DeckList(DORINTHEA, card_db, default_loadout={plating: 1})
    deck = create_deck(
        session,
        name="Plating",
        deck_format=Format.CC,
        decklist=decklist,
        card_db_version="v1",
    )
    create_matchup(session, deck, Matchup(hero=BRAVO))
    set_modular_zones(session, deck, ((EquipZone.LEGS, plating),))
    inputs = load_inputs(session, deck_id(deck), card_db)
    (result,) = resolve_deck(inputs, card_db, today=TODAY)
    assert assign_modular(result.resolved.config.loadout).placed == (
        (plating, EquipZone.LEGS),
    )
    stored = load_latest(session, deck, card_db)
    flags = deck_checks(stored, card_db, Format.CC, None, TODAY)
    assert not any(f.subject == "legs" for f in flags)
