"""Tests for the pure matchup views (``ui/matchup_views.py``)."""

import datetime as dt
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import (
    EquipZone,
    FlagLevel,
    Format,
    MatchupStatus,
    Pitch,
    TurnOrder,
)
from fab_sideboard_companion.domain.flags import Flag
from fab_sideboard_companion.domain.hero_names import HeroNamer, HeroNicknames
from fab_sideboard_companion.domain.loadout import (
    DerivedLoadout,
    Loadout,
    derive_default,
)
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    ConcreteSwap,
    Condition,
    HeroScope,
    Rule,
    RulePair,
    ZoneChange,
)
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine import matchup as engine_matchup
from fab_sideboard_companion.engine.config import Configuration, default_config
from fab_sideboard_companion.engine.deck_resolution import MatchupResult
from fab_sideboard_companion.engine.matching import rule_label
from fab_sideboard_companion.engine.matchup import ResolvedMatchup
from fab_sideboard_companion.engine.resolve import ResolveInputs
from fab_sideboard_companion.engine.stacking import STACKING, StackingFlag
from fab_sideboard_companion.engine.validate import MATCH_DECK_OVER
from fab_sideboard_companion.ui import matchup_views as mv
from tests.factories import (
    FILLERS,
    LOADOUT_HEAD,
    SIDE_FILLERS,
    SPARE_HEAD,
    cc_legal_heroes,
    clean_card_db,
    clean_decklist,
    make_card,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card

HERO = CardKey("Aurora, Shooting Star")
RULE_ID = "00000000-0000-4000-8000-0000000000b1"
RULE_A = "00000000-0000-4000-8000-0000000000a1"
RULE_B = "00000000-0000-4000-8000-0000000000a2"
TODAY = dt.date(2026, 11, 20)
RED_A, RED_B = FILLERS[:2]
RED_SIDE, BLUE_SIDE = SIDE_FILLERS
NOTE = "Keep the blades"


@pytest.fixture
def cards(card_db: CardDatabase) -> CardDatabase:
    return cc_legal_heroes(clean_card_db(card_db), HERO.name)


def hero_rule(*actions: ConcreteSwap | ZoneChange) -> Rule:
    return Rule(id=RULE_ID, scope=HeroScope(hero=HERO), actions=actions, priority=0)


def resolve(cards: CardDatabase, matchup: Matchup, *rules: Rule) -> MatchupResult:
    """Resolve ``matchup`` on the clean deck with the engine alone."""
    decklist = clean_decklist(cards)
    derived = derive_default(decklist.default_loadout, cards, decklist.hero)
    assert isinstance(derived, DerivedLoadout)
    start = default_config(decklist, derived)
    inputs = ResolveInputs(decklist, cards, DeckTags(), rules, matchup)
    resolved = engine_matchup.resolve_matchup(start, inputs, fmt=Format.CC, today=TODAY)
    return MatchupResult(
        matchup,
        resolved,
        engine_matchup.open_flags(resolved, matchup, frozenset()),
        engine_matchup.matchup_status(resolved, matchup, frozenset()),
        start,
        DeckTags(),
    )


def synthetic(
    matchup: Matchup,
    flags: tuple[Flag, ...] = (),
    stacking: tuple[StackingFlag, ...] = (),
    pairs: frozenset[RulePair] = frozenset(),
) -> MatchupResult:
    """Build a result around hand-made flags (the engine is not involved)."""
    start = Configuration({}, Loadout())
    config = start.with_flags([*flags, *(found.flag for found in stacking)])
    resolved = ResolvedMatchup(config, stacking)
    return MatchupResult(
        matchup,
        resolved,
        engine_matchup.open_flags(resolved, matchup, pairs),
        engine_matchup.matchup_status(resolved, matchup, pairs),
        start,
        DeckTags(),
    )


def flag(level: FlagLevel, code: str, text: str) -> Flag:
    return Flag.create(level, code, text, "x", condition=text)


def test_list_row_changes_and_default_turn_order(cards: CardDatabase) -> None:
    rule = hero_rule(
        ConcreteSwap.of({RED_A: 3}, {RED_SIDE: 2}),
        ZoneChange(zone=EquipZone.HEAD, item=SPARE_HEAD),
    )
    result = resolve(cards, Matchup(hero=HERO, note=f"{NOTE}\nThen race."), rule)
    row = mv.list_row(result, TurnOrder.SECOND, "Aurora")
    assert row.changes == "-3 +2 · head"
    assert row.turn_order == "Second (default)"
    assert row.deck_size == result.resolved.config.match_deck_count
    assert (row.plan.hero.name, row.note) == ("Aurora, Shooting Star", f"{NOTE} …")

    plain = resolve(cards, Matchup(hero=HERO, turn_order=TurnOrder.FIRST))
    row = mv.list_row(plain, TurnOrder.SECOND, "Aurora")
    assert (row.changes, row.turn_order, row.note) == ("-", "First", "-")


def test_list_row_label(cards: CardDatabase) -> None:
    result = resolve(cards, Matchup(hero=HERO))
    row = mv.list_row(result, TurnOrder.FIRST, "Sparky")
    assert (row.plan.hero.name, row.label) == (HERO.name, "Sparky")


@pytest.mark.parametrize(
    ("note", "preview"),
    [
        ("", "-"),
        (" \n\t ", "-"),
        ("Race them.", "Race them."),
        ("Race them.\nBlock late.", "Race them. …"),
        ("Race them.\r\n\r\nBlock late.", "Race them. …"),
        ("  \n\nRace them.", "Race them."),
        ("Race them.\n  \n", "Race them."),
        ("a" * 80, "a" * 80),
        ("word " * 20, ("word " * 16).strip() + " …"),
        ("a" * 80 + " tail", "a" * 80 + " …"),
        ("a" * 90, "a" * 80 + " …"),
    ],
)
def test_note_preview(note: str, preview: str) -> None:
    assert mv.note_preview(note) == preview


@pytest.mark.parametrize("note", ["", " \n "])
def test_status_reasons_ignore_a_blank_note(cards: CardDatabase, note: str) -> None:
    ready = resolve(cards, Matchup(hero=HERO, note=note))
    assert mv.status_reasons(ready) == ()
    shift = hero_rule(ConcreteSwap.of({RED_B: 1}, {BLUE_SIDE: 1}))
    warned = resolve(cards, Matchup(hero=HERO, note=note), shift)
    assert mv.status_reasons(warned) == ("1 unacknowledged warning",)


def test_status_reasons(cards: CardDatabase) -> None:
    ready = resolve(cards, Matchup(hero=HERO, note=NOTE))
    assert ready.status is MatchupStatus.READY
    assert mv.status_reasons(ready) == ()
    # Three cards out and none in: the match deck is too small (an error).
    bad = resolve(cards, Matchup(hero=HERO), hero_rule(ConcreteSwap.of({RED_A: 3})))
    assert mv.status_reasons(bad) == ("1 error",)
    shift = hero_rule(ConcreteSwap.of({RED_B: 1}, {BLUE_SIDE: 1}))
    warned = resolve(cards, Matchup(hero=HERO, note=NOTE), shift)
    assert mv.status_reasons(warned) == ("1 unacknowledged warning",)


def test_result_view_out_in_and_changed_zone(cards: CardDatabase) -> None:
    rule = hero_rule(
        ConcreteSwap.of({RED_A: 2, RED_B: 1}, {RED_SIDE: 2, BLUE_SIDE: 1}),
        ZoneChange(zone=EquipZone.HEAD, item=SPARE_HEAD),
    )
    result = resolve(cards, Matchup(hero=HERO), rule)
    view = mv.result_view(result, cards, TurnOrder.FIRST)
    assert view.outs == ((2, RED_A), (1, RED_B))
    assert view.ins == ((2, RED_SIDE), (1, BLUE_SIDE))
    assert view.match_deck_count == 60
    assert view.turn_order == "First (default)"
    changed = [row for row in view.loadout if row.changed]
    assert [row.line.group for row in changed] == ["Head"]
    assert changed[0].line.key == SPARE_HEAD
    assert changed[0].replaced == LOADOUT_HEAD


def test_result_view_no_changes(cards: CardDatabase) -> None:
    view = mv.result_view(resolve(cards, Matchup(hero=HERO)), cards)
    assert view.outs == view.ins == ()
    assert not any(row.changed for row in view.loadout)
    assert view.turn_order == "Deck default"


def test_result_view_full_deck_groups(cards: CardDatabase) -> None:
    view = mv.result_view(resolve(cards, Matchup(hero=HERO)), cards)
    assert [zone.label for zone in view.full_deck] == ["Red", "Yellow", "Blue"]
    assert [zone.total for zone in view.full_deck] == [24, 18, 18]
    assert view.full_deck[0].lines[0].key == RED_A
    assert all(line.key.pitch is Pitch.RED for line in view.full_deck[0].lines)


def test_flag_kinds() -> None:
    error = flag(FlagLevel.ERROR, "e", "an error")
    plain = flag(FlagLevel.WARNING, "w", "a warning")
    over = flag(FlagLevel.WARNING, MATCH_DECK_OVER, "over 60")
    info = flag(FlagLevel.INFO, "i", "an info")
    pair = RulePair.of(RULE_A, RULE_B)
    stack = StackingFlag(pair, flag(FlagLevel.WARNING, STACKING, "stacking"))
    result = synthetic(Matchup(hero=HERO), (error, plain, over, info), (stack,))
    views = mv.flag_views(result, frozenset())
    kinds = {v.message: (v.kind, v.pair) for v in views.open}
    assert kinds == {
        "an error": (mv.KIND_ERROR, None),
        "a warning": (mv.KIND_WARNING, None),
        "over 60": (mv.KIND_FAT_DECK, None),
        "stacking": (mv.KIND_STACKING, pair),
    }
    assert [(v.kind, v.message) for v in views.infos] == [(mv.KIND_INFO, "an info")]
    assert views.acknowledged == ()


def test_acknowledged_lists_fingerprint_and_pair_acks() -> None:
    plain = flag(FlagLevel.WARNING, "w", "a warning")
    pair = RulePair.of(RULE_A, RULE_B)
    stack = StackingFlag(pair, flag(FlagLevel.WARNING, STACKING, "stacking"))
    matchup = Matchup(
        hero=HERO, acknowledged_fingerprints=frozenset({plain.fingerprint})
    )
    result = synthetic(matchup, (plain,), (stack,), frozenset({pair}))
    views = mv.flag_views(result, frozenset({pair}))
    assert views.open == ()
    assert [(v.kind, v.fingerprint, v.pair) for v in views.acknowledged] == [
        (mv.KIND_WARNING, plain.fingerprint, None),
        (mv.KIND_STACKING, stack.flag.fingerprint, pair),
    ]


def test_fat_deck_flag_not_in_acknowledged() -> None:
    over = flag(FlagLevel.WARNING, MATCH_DECK_OVER, "over 60")
    result = synthetic(Matchup(hero=HERO, fat_deck=True), (over,))
    views = mv.flag_views(result, frozenset())
    assert views.open == ()
    assert views.acknowledged == ()


def test_stacking_fingerprint_ack_stays_open() -> None:
    pair = RulePair.of(RULE_A, RULE_B)
    stack = StackingFlag(pair, flag(FlagLevel.WARNING, STACKING, "stacking"))
    matchup = Matchup(
        hero=HERO, acknowledged_fingerprints=frozenset({stack.flag.fingerprint})
    )
    result = synthetic(matchup, (), (stack,))
    views = mv.flag_views(result, frozenset())
    assert [(v.kind, v.pair) for v in views.open] == [(mv.KIND_STACKING, pair)]
    assert views.acknowledged == ()


def test_turn_choice_round_trip() -> None:
    for order in (None, *TurnOrder):
        assert mv.turn_order_from_choice(mv.turn_choice(order)) is order
    assert [mv.turn_choice(o) for o in (None, TurnOrder.FIRST)] == ["default", "first"]


def general_rule(
    rule_id: str, priority: int, tag: str, name: str | None = None
) -> Rule:
    return Rule(
        id=rule_id,
        name=name,
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({tag})),
        actions=(ConcreteSwap.of({RED_A: 1}, {RED_SIDE: 1}),),
        priority=priority,
    )


def test_rule_rows_hero_rules_in_order(cards: CardDatabase) -> None:
    later = Rule(
        id=RULE_A,
        name="Second",
        scope=HeroScope(hero=HERO),
        actions=(ZoneChange(zone=EquipZone.HEAD, item=SPARE_HEAD),),
        priority=5,
    )
    first = hero_rule(ConcreteSwap.of({RED_A: 1}, {RED_SIDE: 1}))
    other = Rule(
        id=RULE_B,
        scope=HeroScope(hero=CardKey("Bravo, Star of the Show")),
        actions=(ZoneChange(zone=EquipZone.HEAD, item=SPARE_HEAD),),
        priority=0,
    )
    view = mv.rule_rows(
        Matchup(hero=HERO), [later, other, first], DeckTags(), cards.get(HERO)
    )
    assert [r.rule_id for r in view.hero_rules] == [RULE_ID, RULE_A]
    assert view.hero_rules[0].caption is None
    assert view.hero_rules[1].title == "Second"
    assert view.hero_rules[1].caption == rule_label(later.replace(name=None))
    assert all(r.number is None and r.condition == "" for r in view.hero_rules)
    assert view.general == ()
    assert view.general_total == 0


def test_rule_rows_general_matching_only_with_deck_numbers(
    cards: CardDatabase,
) -> None:
    rules = [
        general_rule(RULE_A, 0, "aggro"),
        general_rule(RULE_B, 1, "slow", name="Slow plan"),
        general_rule(RULE_ID, 2, "aggro"),
    ]
    tags = DeckTags().add_opponent_tag(HERO, "aggro")
    view = mv.rule_rows(Matchup(hero=HERO), rules, tags, cards.get(HERO))
    assert [(r.rule_id, r.number) for r in view.general] == [(RULE_A, 1), (RULE_ID, 3)]
    assert view.general_total == 3
    assert view.general[0].condition == "vs. aggro"
    named = mv.rule_rows(
        Matchup(hero=HERO),
        rules,
        DeckTags().add_opponent_tag(HERO, "slow"),
        cards.get(HERO),
    )
    assert named.general[0].title == "Slow plan"
    assert named.general[0].caption == rule_label(rules[1].replace(name=None))


def test_rule_rows_disabled_flags(cards: CardDatabase) -> None:
    mine = hero_rule(ConcreteSwap.of({RED_A: 1}, {RED_SIDE: 1}))
    general = general_rule(RULE_A, 0, "aggro")
    tags = DeckTags().add_opponent_tag(HERO, "aggro")
    matchup = Matchup(hero=HERO, disabled_rule_ids=frozenset({RULE_ID}))
    view = mv.rule_rows(matchup, [mine, general], tags, cards.get(HERO))
    assert [r.enabled for r in view.hero_rules] == [False]
    assert [r.enabled for r in view.general] == [True]


def test_filter_heroes_case_insensitive() -> None:
    entries = [
        mv.HeroEntry(name, name)
        for name in (
            "Bravo, Star of the Show",
            "Kayo, Armed and Dangerous",
            "Bolfar",
        )
    ]
    assert mv.filter_heroes(entries, "BRAVO") == (entries[0],)
    assert mv.filter_heroes(entries, " bo ") == (entries[2],)
    assert mv.filter_heroes(entries, "") == tuple(entries)
    assert mv.filter_heroes(entries, "zzz") == ()


def test_filter_finds_full_name_and_label() -> None:
    mario = mv.HeroEntry("Arakni, Marionette", "Mario Bros")
    kano = mv.HeroEntry("Kano", "Kano")
    entries = (mario, kano)
    assert mv.filter_heroes(entries, " BROS ") == (mario,)
    assert mv.filter_heroes(entries, "marionette") == (mario,)
    assert mv.filter_heroes(entries, "arakni, m") == (mario,)


def _hero(name: str, release_date: dt.date | None) -> Card:
    return make_card(
        name, Pitch.WHITE, types=frozenset({"hero"}), release_date=release_date
    )


def _namer(heroes: list[Card], nicknames: dict[str, str] | None = None) -> HeroNamer:
    return HeroNamer(heroes, HeroNicknames(nicknames or {}), TODAY)


def test_split_by_release() -> None:
    later = TODAY + dt.timedelta(days=30)
    soon = TODAY + dt.timedelta(days=5)
    heroes = [
        _hero("Zed", TODAY - dt.timedelta(days=100)),
        _hero("Undated B", None),
        _hero("Later", later),
        _hero("Soon B", soon),
        _hero("Abe", TODAY - dt.timedelta(days=1)),
        _hero("Undated A", None),
        _hero("Soon A", soon),
    ]
    released, unreleased = mv.split_by_release(heroes, TODAY, _namer(heroes))
    assert released == (mv.HeroEntry("Abe", "Abe"), mv.HeroEntry("Zed", "Zed"))
    assert unreleased == (
        mv.UnreleasedHero("Soon A", "Soon A", soon),
        mv.UnreleasedHero("Soon B", "Soon B", soon),
        mv.UnreleasedHero("Later", "Later", later),
        mv.UnreleasedHero("Undated A", "Undated A", None),
        mv.UnreleasedHero("Undated B", "Undated B", None),
    )


def test_split_by_release_labels_and_order() -> None:
    soon = TODAY + dt.timedelta(days=5)
    later = TODAY + dt.timedelta(days=30)
    heroes = [
        _hero("Abe, First", TODAY),
        _hero("Kay, Two", TODAY),
        _hero("Zed, Last", TODAY),
        _hero("Kay, One", TODAY),
        _hero("Bea, Soon", soon),
        _hero("Cal, Soon", soon),
        _hero("Ada, Later", later),
    ]
    namer = _namer(heroes, {"Abe, First": "Yoyo", "Bea, Soon": "dune"})
    released, unreleased = mv.split_by_release(heroes, TODAY, namer)
    assert released == (
        mv.HeroEntry("Kay, One", "Kay, One"),
        mv.HeroEntry("Kay, Two", "Kay, Two"),
        mv.HeroEntry("Abe, First", "Yoyo"),
        mv.HeroEntry("Zed, Last", "Zed"),
    )
    assert unreleased == (
        mv.UnreleasedHero("Cal, Soon", "Cal", soon),
        mv.UnreleasedHero("Bea, Soon", "dune", soon),
        mv.UnreleasedHero("Ada, Later", "Ada", later),
    )


def test_split_by_release_on_release_day() -> None:
    tomorrow = TODAY + dt.timedelta(days=1)
    heroes = [_hero("Today", TODAY), _hero("Tomorrow", tomorrow)]
    released, unreleased = mv.split_by_release(heroes, TODAY, _namer(heroes))
    assert released == (mv.HeroEntry("Today", "Today"),)
    assert unreleased == (mv.UnreleasedHero("Tomorrow", "Tomorrow", tomorrow),)


def test_unreleased_date_text() -> None:
    dated = mv.UnreleasedHero("Dated", "Dated", dt.date(2027, 1, 1))
    assert dated.date_text == "Releases 2027-01-01"
    undated = mv.UnreleasedHero("Undated", "Undated", None)
    assert undated.date_text == "Release date unknown"


def test_no_preference_wording() -> None:
    none, first = TurnOrder.NO_PREFERENCE, TurnOrder.FIRST
    assert mv.turn_text(none, first) == "No preference"
    assert mv.turn_text(None, none) == "No preference (default)"
    assert mv.turn_text(None, first) == "First (default)"
    assert mv.automatic_label(none, None) == "Automatic: No preference (deck default)"
    assert mv.automatic_label(none, first) == "Automatic: Go first (opponent tag)"
