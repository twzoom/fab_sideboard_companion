"""Tests for the pure matchup views (``services/views/matchup_views.py``)."""

import datetime as dt
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import (
    FlagLevel,
    Format,
    MatchupStatus,
    Pitch,
    PlanKind,
    TurnOrder,
)
from fab_sideboard_companion.domain.flags import Flag
from fab_sideboard_companion.domain.hero_names import HeroAliases, HeroNamer
from fab_sideboard_companion.domain.loadout import (
    DerivedLoadout,
    Loadout,
    derive_default,
)
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.rules import (
    HeroScope,
    Line,
    Rule,
    RulePair,
)
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine import matchup as engine_matchup
from fab_sideboard_companion.engine.config import Configuration, default_config
from fab_sideboard_companion.engine.deck_resolution import MatchupResult
from fab_sideboard_companion.engine.matchup import ResolvedMatchup
from fab_sideboard_companion.engine.resolve import ResolveInputs
from fab_sideboard_companion.engine.stacking import STACKING, StackingFlag
from fab_sideboard_companion.engine.validate import MATCH_DECK_OVER
from fab_sideboard_companion.services.views import matchup_views as mv
from tests.factories import (
    FILLERS,
    LOADOUT_HEAD,
    SIDE_FILLERS,
    SPARE_HEAD,
    cc_legal_heroes,
    clean_card_db,
    clean_decklist,
    cut,
    deck_swap,
    make_card,
    put,
    swap_lines,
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


def hero_rule(*lines: Line) -> Rule:
    return Rule(id=RULE_ID, scope=HeroScope(hero=HERO), lines=lines, priority=0)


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


LEFT_OUT = "a line was left out"


def flag(level: FlagLevel, code: str, text: str) -> Flag:
    return Flag.create(level, code, text, "x", condition=text)


def test_list_row_changes_and_default_turn_order(cards: CardDatabase) -> None:
    rule = hero_rule(
        cut(RED_A, 3),
        put(RED_SIDE, 2),
        *swap_lines(LOADOUT_HEAD, SPARE_HEAD),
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
    matchup = Matchup(hero=HERO, note=note, import_warnings=(LEFT_OUT,))
    warned = resolve(cards, matchup)
    assert mv.status_reasons(warned) == ("1 unacknowledged warning",)


def test_status_reasons(cards: CardDatabase) -> None:
    ready = resolve(cards, Matchup(hero=HERO, note=NOTE))
    assert ready.status is MatchupStatus.READY
    assert mv.status_reasons(ready) == ()
    # Three cards out and none in: the match deck is too small (an error).
    bad = resolve(cards, Matchup(hero=HERO), hero_rule(*deck_swap({RED_A: 3})))
    assert mv.status_reasons(bad) == ("1 error",)
    matchup = Matchup(hero=HERO, note=NOTE, import_warnings=(LEFT_OUT,))
    assert mv.status_reasons(resolve(cards, matchup)) == ("1 unacknowledged warning",)


def test_pitch_flag_is_an_info_even_when_acknowledged(cards: CardDatabase) -> None:
    shift = hero_rule(cut(RED_B), put(BLUE_SIDE))
    (found,) = resolve(cards, Matchup(hero=HERO), shift).resolved.config.flags
    # An acknowledgment stored while the pitch flag was a warning.
    matchup = Matchup(
        hero=HERO, acknowledged_fingerprints=frozenset({found.fingerprint})
    )
    result = resolve(cards, matchup, shift)
    assert result.status is MatchupStatus.READY
    assert mv.status_reasons(result) == ()
    views = mv.flag_views(result, frozenset())
    assert views.open == views.acknowledged == ()
    assert [(v.kind, v.fingerprint) for v in views.infos] == [
        (mv.KIND_INFO, found.fingerprint)
    ]


def test_result_view_out_in_and_size(cards: CardDatabase) -> None:
    rule = hero_rule(
        *deck_swap({RED_A: 2, RED_B: 1}, {RED_SIDE: 2, BLUE_SIDE: 1}),
        *swap_lines(LOADOUT_HEAD, SPARE_HEAD),
    )
    result = resolve(cards, Matchup(hero=HERO), rule)
    view = mv.result_view(result, TurnOrder.FIRST)
    assert view.outs == ((2, RED_A), (1, RED_B))
    assert view.ins == ((2, RED_SIDE), (1, BLUE_SIDE))
    assert view.match_deck_count == 60
    assert view.turn_order == "First (default)"


def test_result_view_no_changes(cards: CardDatabase) -> None:
    view = mv.result_view(resolve(cards, Matchup(hero=HERO)))
    assert view.outs == view.ins == ()
    assert view.turn_order == "Deck default"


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


def _namer(heroes: list[Card], aliases: dict[str, str] | None = None) -> HeroNamer:
    return HeroNamer(heroes, HeroAliases.selecting(aliases or {}), TODAY)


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


def _facts(**changes: int | bool) -> mv.DeleteFacts:
    base = {
        "hero_rules": 0,
        "pairs": 0,
        "last": True,
        "unreleased": False,
        "is_target": False,
        "plan_count": 1,
    }
    return mv.DeleteFacts(**(base | changes))  # type: ignore[arg-type]


_FANG = PlanKey(CardKey("Fang"))
_LAST = "Its notes, turn order, toggles and acknowledgments go with it"


@pytest.mark.parametrize(
    ("facts", "plan", "title", "confirm", "text"),
    [
        (
            _facts(hero_rules=2, pairs=1),
            _FANG,
            "Delete the matchup against Fang?",
            "Delete matchup",
            (
                f"{_LAST}, and so do its 2 hero rules. 1 acknowledged stacking "
                "warning of those rules goes too. Fang goes back to Not started. "
                "This can't be undone."
            ),
        ),
        (
            _facts(unreleased=True),
            _FANG,
            "Delete the matchup against Fang?",
            "Delete matchup",
            f"{_LAST}. Fang goes back to Unreleased. This can't be undone.",
        ),
        (
            _facts(hero_rules=1, pairs=2, last=False, plan_count=2),
            PlanKey(CardKey("Fang"), PlanKind.FIRST),
            "Delete Fang — Going first?",
            "Delete plan",
            (
                "Its note and settings are removed. 1 hero rule used by no other "
                "plan is deleted too. 2 acknowledged stacking warnings of those "
                "rules go too. This can't be undone."
            ),
        ),
        (
            _facts(hero_rules=3, is_target=True),
            PlanKey(CardKey("@tag:Wall")),
            "Delete the matchup against Wall?",
            "Delete matchup",
            f"{_LAST}, and so do its 3 rules. This can't be undone.",
        ),
        (
            _facts(last=False, plan_count=2),
            _FANG,
            "Delete Fang?",
            "Delete plan",
            "Its note and settings are removed. This can't be undone.",
        ),
    ],
)
def test_delete_dialog_wording(
    facts: mv.DeleteFacts, plan: PlanKey, title: str, confirm: str, text: str
) -> None:
    label = "Wall" if facts.is_target else "Fang"
    dialog = mv.delete_dialog(plan, label, facts)
    assert (dialog.title, dialog.confirm, dialog.text) == (title, confirm, text)


def test_list_row_lists_open_flags_in_order() -> None:
    warning = flag(FlagLevel.WARNING, MATCH_DECK_OVER, "61 cards")
    error = flag(FlagLevel.ERROR, "x.error", "broken")
    info = flag(FlagLevel.INFO, "x.info", "note")
    result = synthetic(Matchup(hero=HERO), (warning, error, info))
    row = mv.list_row(result, TurnOrder.FIRST, "Aurora")
    assert row.flags == (
        mv.RowFlag(FlagLevel.ERROR, "x.error", "broken", "broken"),
        mv.RowFlag(
            FlagLevel.WARNING, MATCH_DECK_OVER, "Match deck too big", "61 cards"
        ),
    )


@pytest.mark.parametrize(
    ("code", "short"),
    [
        (MATCH_DECK_OVER, "Match deck too big"),
        (STACKING, "Two rules stack"),
        ("resolve.core_cut_skipped", "Core cut skipped"),
        ("loadout.empty_slot", "Head slot empty"),
    ],
)
def test_short_text_of_known_codes(code: str, short: str) -> None:
    found = Flag.create(FlagLevel.WARNING, code, "long message", "head")
    assert mv.short_text(found) == short


def test_short_text_falls_back_to_the_cut_message() -> None:
    message = "Something unexpected happened to this matchup today"
    found = flag(FlagLevel.WARNING, "x.new", message)
    assert mv.short_text(found) == "Something unexpected happened to …"


def test_flag_views_carry_the_code() -> None:
    warning = flag(FlagLevel.WARNING, MATCH_DECK_OVER, "61 cards")
    result = synthetic(Matchup(hero=HERO), (warning,))
    (view,) = mv.flag_views(result, frozenset()).open
    assert (view.code, view.short) == (MATCH_DECK_OVER, "Match deck too big")


def test_hero_traits_are_classes_and_talents() -> None:
    card = make_card(
        "Traits",
        Pitch.WHITE,
        classes=frozenset({"warrior"}),
        talents=frozenset({"light"}),
        essence=frozenset({"ice"}),
    )
    assert mv.hero_traits(card) == ("Light", "Warrior")


def test_split_by_release_carries_traits() -> None:
    warrior = frozenset({"warrior"})
    soon = TODAY + dt.timedelta(days=5)
    heroes = [
        make_card("Now", Pitch.WHITE, classes=warrior, release_date=TODAY),
        make_card("Soon", Pitch.WHITE, classes=warrior, release_date=soon),
    ]
    released, unreleased = mv.split_by_release(heroes, TODAY, _namer(heroes))
    assert released[0].traits == unreleased[0].traits == ("Warrior",)
