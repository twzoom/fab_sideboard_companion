"""Tests for the rules a sync breaks, their fixes and the withheld Ignore."""

from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes.breaks import (
    BreakKind,
    BreakReport,
    FixKind,
    find_breaks,
)
from fab_sideboard_companion.changes.causes import CauseKind, Choice, analyze
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import EquipZone, Format, HandUse, Pitch
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.rules import (
    AddCut,
    ConcreteSwap,
    HandsChange,
    HeroScope,
    ModularChange,
    TagSwap,
    ZoneChange,
)
from fab_sideboard_companion.engine.actions import NOT_FULLY_APPLIED
from fab_sideboard_companion.engine.deck_resolution import resolve_deck
from tests.changes.causes_helpers import (
    AURORA,
    DORINTHEA,
    F0,
    F1,
    F2,
    GEAR,
    MAIN,
    S0,
    S1,
    SIDE,
    SIDE_GEAR,
    TODAY,
    changed_cards,
    rule,
    states,
)
from tests.factories import (
    FUTURE,
    FUTURE_HEAD,
    LOADOUT_BLADE_A,
    LOADOUT_BLADE_B,
    LOADOUT_CHEST,
    LOADOUT_HEAD,
    LOADOUT_LEGS,
    OUTSIDER_HEAD,
    SPARE_HEAD,
    UNDATED,
    cc_legal_heroes,
    clean_card_db,
    make_card,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.changes.breaks import Fix, RuleBreak
    from fab_sideboard_companion.domain.rules import Action, Rule
    from fab_sideboard_companion.engine.deck_resolution import DeckInputs
    from tests.changes.causes_helpers import Deltas

GHOST = CardKey("Ghost Card", Pitch.RED)
NOBODY = CardKey("Nobody")
MOD_A = CardKey("Modular A")
MOD_B = CardKey("Modular B")
SIDE_BLADE = CardKey("Side Blade")
GREATSWORD = CardKey("Side Greatsword")

# Deck cards for the ranking tests. Names put the worse card first, so the key
# order alone would give the wrong answer.
BROKEN = CardKey("Zz Broken", Pitch.RED)
BOTH_ROLES = CardKey("Zz Both Roles", Pitch.BLUE)
ONE_ROLE = CardKey("Yy One Role", Pitch.BLUE)
KEYWORD = CardKey("Xx Keyword", Pitch.BLUE)
PITCHED = CardKey("Ww Same Pitch", Pitch.RED)
TYPED = CardKey("Vv Same Type", Pitch.BLUE)
CLASS_ONLY = CardKey("Aa Class Only", Pitch.BLUE)
NUMBERED = CardKey("Bb Numbered", Pitch.BLUE)
TWO_KEYWORDS = CardKey("Uu Two Keywords", Pitch.BLUE)
WAYS = CardKey("Cc Ways", Pitch.BLUE)
_DECK_CARDS = {
    BROKEN: {
        "types": {"instant", "wizard"},
        "keywords": {"go-again", "dominate", "ward-1"},
        "ways": {"go-again", "dominate", "ward-1"},
    },
    NUMBERED: {"keywords": {"ward-1"}},
    # one keyword, in both ways: still one shared keyword
    WAYS: {"keywords": {"ward-1"}, "ways": {"ward-1"}},
    TWO_KEYWORDS: {"keywords": {"go-again", "dominate"}},
    BOTH_ROLES: {},
    ONE_ROLE: {},
    KEYWORD: {"keywords": {"go-again"}},
    PITCHED: {},
    TYPED: {"types": {"instant"}},
    CLASS_ONLY: {"types": {"action", "wizard"}},
}


TWO_FREE_ZONES = {(GEAR, LOADOUT_CHEST): -1, (GEAR, LOADOUT_LEGS): -1}
"""Deltas that leave two zones free for modular items."""


@pytest.fixture
def cards(card_db: CardDatabase) -> CardDatabase:
    base = cc_legal_heroes(clean_card_db(card_db), AURORA.name, DORINTHEA.name)
    extra = [
        make_card(
            key.name,
            key.pitch,
            types=frozenset(fields.get("types", {"action"})),
            classes=frozenset(fields.get("types", set()) & {"wizard"}),
            keywords=frozenset(fields.get("keywords", set())),
            unconditional_keywords=frozenset(fields.get("ways", set())),
            conditional_keywords=frozenset(fields.get("ways", set())),
        )
        for key, fields in _DECK_CARDS.items()
    ]
    extra.append(make_card(GHOST.name, GHOST.pitch, types=frozenset({"action"})))
    extra.extend(
        make_card(key.name, Pitch.WHITE, types=frozenset({"equipment"}))
        for key in (MOD_A, MOD_B)
    )
    extra.extend(
        make_card(key.name, Pitch.WHITE, types=frozenset({"weapon"}), hand_use=use)
        for key, use in (
            (SIDE_BLADE, HandUse.ONE_HANDED),
            (GREATSWORD, HandUse.TWO_HANDED),
        )
    )
    found = {card.key: card for card in base} | {card.key: card for card in extra}
    return CardDatabase(found, version=base.version)


def run(old: DeckInputs, new: DeckInputs, cards: CardDatabase) -> BreakReport:
    return find_breaks(old, new, analyze(old, new, cards, today=TODAY), cards)


def broken(
    cards: CardDatabase, deltas: Deltas, *rules: Rule, before: Deltas | None = None
) -> tuple[DeckInputs, DeckInputs, tuple[RuleBreak, ...]]:
    old, new = states(cards, deltas, *rules, before=before)
    return old, new, run(old, new, cards).breaks


def one(*actions: Action, n: int = 1, tag: str = "aggro") -> Rule:
    return rule(n, tag, *actions)


def swap(
    outs: dict[CardKey, int] | None = None, ins: dict[CardKey, int] | None = None
) -> ConcreteSwap:
    return ConcreteSwap.of(outs or {}, ins or {})


def fixed_rule(fix: Fix) -> Rule:
    assert fix.rule is not None
    return fix.rule


def assert_valid(new: DeckInputs, cards: CardDatabase, fix: Fix) -> None:
    """Resolve the fixed rule alone: every action applies fully."""
    state = replace(new, rules=(fixed_rule(fix),))
    for result in resolve_deck(state, cards, today=TODAY):
        codes = [flag.code for flag in result.resolved.config.flags]
        assert NOT_FULLY_APPLIED not in codes


@pytest.mark.parametrize(
    ("actions", "deltas", "found"),
    [
        pytest.param(
            (swap(ins={S0: 1}),),
            {(SIDE, S0): -2},
            [(S0, BreakKind.CUT, 1, 0)],
            id="cut-in",
        ),
        pytest.param(
            (swap(outs={F0: 1}),),
            {(MAIN, F0): -3},
            [(F0, BreakKind.CUT, 1, 0)],
            id="cut-out",
        ),
        pytest.param(
            (swap(ins={S0: 2}),),
            {(SIDE, S0): -1},
            [(S0, BreakKind.SHORT, 2, 1)],
            id="short",
        ),
        pytest.param(
            (AddCut(key=F0, delta=-2), AddCut(key=F0, delta=-1)),
            {(MAIN, F0): -1},
            [(F0, BreakKind.SHORT, 3, 2)],
            id="deck-asks-add-up",
        ),
        pytest.param(
            (swap(outs={F0: 3}),),
            {(MAIN, F0): -2, (SIDE, F0): 2},
            [],
            id="move",
        ),
        pytest.param(
            (TagSwap(cut_tag="pitch:1", add_tag="pitch:1", count=9),),
            {(SIDE, S0): -2},
            [],
            id="tag-swap",
        ),
        pytest.param(
            (ZoneChange(zone=EquipZone.HEAD, item=SPARE_HEAD),),
            {(SIDE_GEAR, SPARE_HEAD): -1},
            [(SPARE_HEAD, BreakKind.CUT, 1, 0)],
            id="zone",
        ),
        pytest.param(
            (HandsChange(items=(LOADOUT_BLADE_A, LOADOUT_BLADE_B)),),
            {(GEAR, LOADOUT_BLADE_B): -1},
            [(LOADOUT_BLADE_B, BreakKind.CUT, 1, 0)],
            id="hands",
        ),
        pytest.param(
            (HandsChange(items=(SIDE_BLADE, SIDE_BLADE)),),
            {(SIDE_GEAR, SIDE_BLADE): -1},
            [(SIDE_BLADE, BreakKind.SHORT, 2, 1)],
            id="hands-two-copies",
        ),
        pytest.param(
            (ModularChange(item=MOD_A, wear=True, count=2),),
            {(SIDE_GEAR, MOD_A): -1},
            [(MOD_A, BreakKind.SHORT, 2, 1)],
            id="modular",
        ),
        pytest.param(
            (ZoneChange(zone=EquipZone.HEAD, item=None),),
            {(SIDE_GEAR, SPARE_HEAD): -1},
            [],
            id="empty-zone",
        ),
        pytest.param(
            (swap(ins={CardKey("Not In Data"): 1}),),
            {(SIDE, S0): -1},
            [],
            id="card-not-in-data",
        ),
    ],
)
def test_break_cases(
    cards: CardDatabase,
    actions: tuple[Action, ...],
    deltas: Deltas,
    found: list[tuple[CardKey, BreakKind, int, int]],
) -> None:
    before = {(SIDE_GEAR, SIDE_BLADE): 2, (SIDE_GEAR, MOD_A): 2}
    _, _, breaks = broken(cards, deltas, one(*actions), before=before)
    assert [(b.card, b.kind, b.asked, b.available) for b in breaks] == found
    for item in breaks:
        assert item.fixes[-1].kind is FixKind.DROP
        assert item.fixes[-1].rule is None


def test_illegal_card_after_a_format_change(cards: CardDatabase) -> None:
    old, new = states(cards, {}, one(swap(ins={S0: 1})))
    new = replace(new, format=Format.LL)  # the sample cards are only CC legal
    (item,) = run(old, new, cards).breaks
    assert (item.card, item.kind) == (S0, BreakKind.ILLEGAL)
    assert [f.kind for f in item.fixes] == [FixKind.DROP]


@pytest.mark.parametrize(
    ("before", "deltas"),
    [
        pytest.param({(SIDE, S0): -1}, {(SIDE, S0): -1}, id="short-then-cut"),
        pytest.param({(SIDE, S0): -1}, {(SIDE, S1): -1}, id="still-short"),
        pytest.param({(SIDE, S0): -2}, {(SIDE, S0): 1}, id="cut-then-short"),
    ],
)
def test_old_breaks_not_listed(
    cards: CardDatabase, before: Deltas, deltas: Deltas
) -> None:
    _, _, breaks = broken(cards, deltas, one(swap(ins={S0: 2})), before=before)
    assert breaks == ()


def test_breaks_are_listed_in_rule_then_card_order(cards: CardDatabase) -> None:
    second = one(swap(ins={S0: 1}), n=2)
    first = one(swap(ins={S1: 1, S0: 1}), n=1)
    _, _, breaks = broken(cards, {(SIDE, S0): -2, (SIDE, S1): -2}, second, first)
    assert [(b.rule, b.card) for b in breaks] == [
        *((first, key) for key in sorted((S0, S1))),
        (second, S0),
    ]


def test_break_heroes(cards: CardDatabase) -> None:
    """Disabled rules, unmatched conditions and heroes not in the data."""
    both = one(swap(ins={S0: 1}), n=1)
    unused = one(swap(ins={S0: 1}), n=2, tag="nobody has this")
    old, new = states(cards, {(SIDE, S0): -2}, both, unused)
    tags = old.tags.add_opponent_tag(DORINTHEA, "aggro")
    tags = tags.add_opponent_tag(NOBODY, "aggro")
    matchups = (
        Matchup(hero=AURORA),
        Matchup(hero=DORINTHEA, disabled_rule_ids=frozenset({both.id})),
        Matchup(hero=NOBODY),
    )
    old = replace(old, tags=tags, matchups=matchups)
    new = replace(new, tags=tags, matchups=matchups)
    assert [tuple(p.hero for p in b.plans) for b in run(old, new, cards).breaks] == [
        (AURORA,),
        (),
    ]


def test_break_without_a_reviewed_matchup(cards: CardDatabase) -> None:
    unused = one(swap(ins={S0: 1}), tag="nobody has this")
    old, new = states(cards, {(SIDE, S0): -2}, unused)
    analysis = analyze(old, new, cards, today=TODAY)
    assert not analysis.needs_review
    assert [b.card for b in find_breaks(old, new, analysis, cards).breaks] == [S0]


def test_preserve_not_offered_for_cut_card(cards: CardDatabase) -> None:
    brings = one(swap(outs={F0: 2}, ins={S0: 2}))
    deltas = {(SIDE, S0): -2, (MAIN, F1): -1, (SIDE, F1): 1}
    old, new = states(cards, deltas, brings)
    analysis = analyze(old, new, cards, today=TODAY)
    report = find_breaks(old, new, analysis, cards)
    effects = {effect.cause.key: effect for effect in analysis.causes}
    cut, moved = effects[S0].cause, effects[F1].cause
    assert report.follow_only == {(PlanKey(AURORA), cut)}  # Dorinthea never played S0
    assert report.choices_for(cut, PlanKey(AURORA)) == (Choice.FOLLOW,)
    assert report.choices_for(moved, PlanKey(AURORA)) == (
        Choice.FOLLOW,
        Choice.PRESERVE,
    )


@pytest.mark.parametrize(
    ("deltas", "key", "kind"),
    [
        pytest.param({(MAIN, F0): -1}, F0, CauseKind.COUNT_CHANGED, id="too-few"),
        pytest.param(
            {(GEAR, LOADOUT_HEAD): -1}, LOADOUT_HEAD, CauseKind.LOADOUT, id="loadout"
        ),
    ],
)
def test_preserve_not_offered_for_missing_copies(
    cards: CardDatabase, deltas: Deltas, key: CardKey, kind: CauseKind
) -> None:
    old, new = states(cards, deltas)
    analysis = analyze(old, new, cards, today=TODAY)
    report = find_breaks(old, new, analysis, cards)
    (effect,) = analysis.causes
    assert effect.cause.kind is kind
    assert key in {delta.key for delta in effect.cause.deltas}
    assert report.follow_only == {
        (PlanKey(AURORA), effect.cause),
        (PlanKey(DORINTHEA), effect.cause),
    }


def test_preserve_not_offered_for_illegal_card(cards: CardDatabase) -> None:
    """A banned card the sync adds to: an ordinary cause, Apply only here."""
    cards = changed_cards(cards, F0, banned={Format.CC: True})
    old, new = states(cards, {(MAIN, F0): 1}, before={(MAIN, F0): -1})
    analysis = analyze(old, new, cards, today=TODAY)
    report = find_breaks(old, new, analysis, cards)
    (effect,) = analysis.causes
    assert effect.cause.kind is CauseKind.COUNT_CHANGED
    assert report.choices_for(effect.cause, PlanKey(AURORA)) == (Choice.FOLLOW,)


def test_illegal_cause_stays_follow_only(cards: CardDatabase) -> None:
    cards = changed_cards(cards, F0, banned={Format.CC: True})
    old, new = states(cards, {(MAIN, F0): -1})
    analysis = analyze(old, new, cards, today=TODAY)
    report = find_breaks(old, new, analysis, cards)
    (effect,) = analysis.causes
    assert effect.cause.kind is CauseKind.ILLEGAL
    assert report.choices_for(effect.cause, PlanKey(AURORA)) == (Choice.FOLLOW,)


def tagged(
    old: DeckInputs, new: DeckInputs, *pairs: tuple[CardKey, str]
) -> tuple[DeckInputs, DeckInputs]:
    tags = old.tags
    for key, name in pairs:
        tags = tags.add_role_tag(key, name)
    return replace(old, tags=tags), replace(new, tags=tags)


@pytest.mark.parametrize(
    ("candidates", "best"),
    [
        pytest.param((ONE_ROLE, BOTH_ROLES), (BOTH_ROLES, ONE_ROLE), id="roles"),
        pytest.param((KEYWORD, ONE_ROLE), (ONE_ROLE, KEYWORD), id="role-first"),
        pytest.param((PITCHED, KEYWORD), (KEYWORD, PITCHED), id="keyword"),
        pytest.param(
            (NUMBERED, TWO_KEYWORDS), (TWO_KEYWORDS, NUMBERED), id="numbered-once"
        ),
        pytest.param((WAYS, TWO_KEYWORDS), (TWO_KEYWORDS, WAYS), id="ways-once"),
        pytest.param((TYPED, PITCHED), (PITCHED, TYPED), id="pitch"),
        pytest.param((CLASS_ONLY, TYPED), (TYPED, CLASS_ONLY), id="type"),
        pytest.param(
            (CLASS_ONLY, ONE_ROLE), (CLASS_ONLY, ONE_ROLE), id="class-is-no-type"
        ),
        pytest.param(
            (CLASS_ONLY, ONE_ROLE, KEYWORD), (ONE_ROLE, KEYWORD), id="best-two"
        ),
    ],
)
def test_fix_ranking(
    cards: CardDatabase,
    candidates: tuple[CardKey, ...],
    best: tuple[CardKey, ...],
    request: pytest.FixtureRequest,
) -> None:
    before = {(SIDE, key): 2 for key in (BROKEN, *candidates)}
    before |= {(SIDE, S0): -2, (SIDE, S1): -2}
    old, new = states(
        cards, {(SIDE, BROKEN): -2}, one(swap(ins={BROKEN: 2})), before=before
    )
    if request.node.callspec.id == "class-is-no-type":
        pairs = []
    else:
        pairs = [(BROKEN, "a"), (BROKEN, "b"), (BOTH_ROLES, "a"), (BOTH_ROLES, "b")]
        pairs.append((ONE_ROLE, "a"))
    old, new = tagged(old, new, *pairs)
    (item,) = run(old, new, cards).breaks
    assert [f.kind for f in item.fixes] == [FixKind.REPLACE] * 2 + [FixKind.DROP]
    assert tuple(f.card for f in item.fixes[:2]) == best
    assert fixed_rule(item.fixes[0]).actions == (swap(ins={best[0]: 2}),)
    assert fixed_rule(item.fixes[0]).id == item.rule.id
    for fix in item.fixes[:2]:
        assert_valid(new, cards, fix)


def test_replacement_pool(cards: CardDatabase) -> None:
    """Too few copies, named by the rule or illegal: never a candidate."""
    cards = changed_cards(cards, KEYWORD, banned={Format.CC: True})
    before = {(SIDE, key): 2 for key in (BROKEN, PITCHED, KEYWORD, TYPED)}
    before[SIDE, ONE_ROLE] = 1
    names = one(swap(outs={PITCHED: 1}, ins={BROKEN: 2}))
    _, _, (item,) = broken(cards, {(SIDE, BROKEN): -2}, names, before=before)
    found = [f.card for f in item.fixes if f.card is not None]
    assert TYPED in found
    assert not {PITCHED, KEYWORD, ONE_ROLE} & set(found)


def test_cut_side_replacement_comes_from_main_without_core(
    cards: CardDatabase,
) -> None:
    old, new = states(cards, {(MAIN, F0): -3}, one(swap(outs={F0: 2})))
    (plain,) = run(old, new, cards).breaks
    first = plain.fixes[0].card
    assert first in new.decklist.main
    old, new = (replace(s, tags=s.tags.lock(first)) for s in (old, new))
    (item,) = run(old, new, cards).breaks
    assert first not in [f.card for f in item.fixes]
    for fix in item.fixes[:2]:
        assert fix.card in new.decklist.main
        assert_valid(new, cards, fix)


@pytest.mark.parametrize(
    ("actions", "deltas", "clamped"),
    [
        pytest.param(
            (swap(outs={F0: 2}, ins={S0: 2}),),
            {(SIDE, S0): -1},
            (swap(outs={F0: 1}, ins={S0: 1}),),
            id="both-sides",
        ),
        pytest.param(
            (swap(outs={F0: 1, F1: 1}, ins={S0: 2}),),
            {(SIDE, S0): -1},
            (swap(outs={F0: 1, F1: 1}, ins={S0: 1}),),
            id="mixed-other-side",
        ),
        pytest.param(
            (swap(outs={F0: 1}, ins={S0: 2}),),
            {(SIDE, S0): -1},
            (swap(ins={S0: 1}),),
            id="other-side-emptied",
        ),
        pytest.param(
            (swap(outs={F0: 3}, ins={S0: 2}),),
            {(MAIN, F0): -2},
            (swap(outs={F0: 1}),),
            id="short-out",
        ),
        pytest.param(
            (AddCut(key=F0, delta=-2), AddCut(key=F0, delta=-1)),
            {(MAIN, F0): -1},
            (AddCut(key=F0, delta=-2),),
            id="last-action-first",
        ),
        pytest.param(
            (swap(outs={F1: 2}, ins={S0: 1}), swap(outs={F2: 1}, ins={S0: 1})),
            {(SIDE, S0): -1},
            (swap(outs={F1: 2}, ins={S0: 1}),),
            id="emptied-action",
        ),
        pytest.param(
            (ModularChange(item=MOD_A, wear=True, count=2),),
            {(SIDE_GEAR, MOD_A): -1},
            (ModularChange(item=MOD_A, wear=True, count=1),),
            id="modular",
        ),
        pytest.param(
            (HandsChange(items=(SIDE_BLADE, SIDE_BLADE)),),
            {(SIDE_GEAR, SIDE_BLADE): -1},
            (HandsChange(items=(SIDE_BLADE,)),),
            id="hands",
        ),
    ],
)
def test_clamp_fixes(
    cards: CardDatabase,
    actions: tuple[Action, ...],
    deltas: Deltas,
    clamped: tuple[Action, ...],
) -> None:
    before = {(SIDE_GEAR, SIDE_BLADE): 2, (SIDE_GEAR, MOD_A): 2, **TWO_FREE_ZONES}
    _, new, (item,) = broken(cards, deltas, one(*actions), before=before)
    clamp = item.fixes[0]
    assert (clamp.kind, clamp.card) == (FixKind.CLAMP, None)
    assert fixed_rule(clamp).actions == clamped
    assert_valid(new, cards, clamp)


@pytest.mark.parametrize(
    ("actions", "deltas", "filler", "filled"),
    [
        pytest.param(
            (swap(outs={F0: 2}, ins={S0: 2}),),
            {(SIDE, S0): -1},
            S1,
            (swap(outs={F0: 2}, ins={S0: 1, S1: 1}),),
            id="swap",
        ),
        pytest.param(
            (AddCut(key=S0, delta=2),),
            {(SIDE, S0): -1},
            S1,
            (AddCut(key=S0, delta=1), AddCut(key=S1, delta=1)),
            id="add-cut",
        ),
        pytest.param(
            (ModularChange(item=MOD_A, wear=True, count=2),),
            {(SIDE_GEAR, MOD_A): -1},
            MOD_B,
            (
                ModularChange(item=MOD_A, wear=True, count=1),
                ModularChange(item=MOD_B, wear=True, count=1),
            ),
            id="modular",
        ),
        pytest.param(
            (HandsChange(items=(SIDE_BLADE, SIDE_BLADE)),),
            {(SIDE_GEAR, SIDE_BLADE): -1},
            LOADOUT_BLADE_A,
            (HandsChange(items=(LOADOUT_BLADE_A, SIDE_BLADE)),),
            id="hands",
        ),
    ],
)
def test_fill_fixes(
    cards: CardDatabase,
    actions: tuple[Action, ...],
    deltas: Deltas,
    filler: CardKey,
    filled: tuple[Action, ...],
) -> None:
    before = {
        (SIDE_GEAR, SIDE_BLADE): 2,
        (SIDE_GEAR, MOD_A): 2,
        (SIDE_GEAR, MOD_B): 1,
        **TWO_FREE_ZONES,
    }
    old, new = states(cards, deltas, one(*actions), before=before)
    old, new = tagged(old, new, (S0, "a"), (S1, "a"))
    (item,) = run(old, new, cards).breaks
    assert [f.kind for f in item.fixes] == [FixKind.CLAMP, FixKind.FILL, FixKind.DROP]
    fill = item.fixes[1]
    assert fill.card == filler
    assert fixed_rule(fill).actions == filled
    assert_valid(new, cards, fill)


def test_fill_omitted_without_a_candidate(cards: CardDatabase) -> None:
    before = {(SIDE, FUTURE): -1, (SIDE, UNDATED): -1, (SIDE, S1): -2}
    _, _, (item,) = broken(
        cards, {(SIDE, S0): -1}, one(swap(ins={S0: 2})), before=before
    )
    assert [f.kind for f in item.fixes] == [FixKind.CLAMP, FixKind.DROP]


@pytest.mark.parametrize(
    ("action", "before", "deltas", "offered"),
    [
        pytest.param(
            ZoneChange(zone=EquipZone.HEAD, item=SPARE_HEAD),
            {(GEAR, OUTSIDER_HEAD): 1, (SIDE_GEAR, FUTURE_HEAD): -1},
            {(SIDE_GEAR, SPARE_HEAD): -1},
            [OUTSIDER_HEAD],  # a spare of the default loadout
            id="zone-spare",
        ),
        pytest.param(
            HandsChange(items=(LOADOUT_BLADE_B,)),
            {(SIDE_GEAR, SIDE_BLADE): 1, (SIDE_GEAR, GREATSWORD): 1},
            {(GEAR, LOADOUT_BLADE_B): -1},
            [LOADOUT_BLADE_A, SIDE_BLADE],  # default items too, never a 2H
            id="hands",
        ),
        pytest.param(
            ModularChange(item=MOD_A, wear=True, count=1),
            {(SIDE_GEAR, MOD_A): 1, (SIDE_GEAR, MOD_B): 1, **TWO_FREE_ZONES},
            {(SIDE_GEAR, MOD_A): -1},
            [MOD_B],
            id="wear",
        ),
        pytest.param(
            ModularChange(item=MOD_A, wear=False, count=1),
            {
                (GEAR, LOADOUT_LEGS): -1,
                (GEAR, MOD_B): 1,
                (SIDE_GEAR, MOD_A): 1,
            },
            {(SIDE_GEAR, MOD_A): -1},
            [MOD_B],  # the worn modular item
            id="remove",
        ),
    ],
)
def test_loadout_fixes(
    cards: CardDatabase,
    action: Action,
    before: Deltas,
    deltas: Deltas,
    offered: list[CardKey],
) -> None:
    old, new = states(cards, deltas, one(action), before=before)
    choice = Counter(new.decklist.default_loadout)
    del choice[OUTSIDER_HEAD]
    choice = choice if OUTSIDER_HEAD in new.decklist.default_loadout else None
    old, new = (replace(s, loadout_choice=choice) for s in (old, new))
    (item,) = run(old, new, cards).breaks
    assert [f.card for f in item.fixes if f.card is not None] == offered
    for fix in item.fixes[:-1]:
        assert_valid(new, cards, fix)


def test_zone_replacement_fits_the_zone(cards: CardDatabase) -> None:
    action = ZoneChange(zone=EquipZone.CHEST, item=LOADOUT_CHEST)
    _, _, (item,) = broken(cards, {(GEAR, LOADOUT_CHEST): -1}, one(action))
    assert [f.kind for f in item.fixes] == [FixKind.DROP]  # only head items spare


def test_rerun_keeps_other_break(cards: CardDatabase) -> None:
    both = one(swap(ins={S0: 1, S1: 1}))
    before = {(SIDE, PITCHED): 2, (SIDE, TYPED): 2}
    deltas = {(SIDE, S0): -2, (SIDE, S1): -2}
    old, new, (first, second) = broken(cards, deltas, both, before=before)
    fixed = first.fixes[0]
    old, new = (replace(s, rules=(fixed_rule(fixed),)) for s in (old, new))
    (item,) = run(old, new, cards).breaks
    assert item.card == second.card
    action = fixed_rule(item.fixes[0]).actions[0]
    assert isinstance(action, ConcreteSwap)
    assert fixed.card in action.in_counts
    assert_valid(new, cards, item.fixes[0])


@pytest.mark.parametrize(
    ("actions", "before", "deltas"),
    [
        pytest.param(
            (swap(outs={F0: 3}, ins={S0: 2}),),
            {},
            {(MAIN, F0): -2, (SIDE, F0): 1},
            id="cut-copies-in-sideboard",
        ),
        pytest.param(
            (swap(ins={S0: 2}),),
            {},
            {(SIDE, S0): -2, (MAIN, S0): 1},
            id="add-copies-in-main",
        ),
        pytest.param(
            (ModularChange(item=MOD_A, wear=False, count=2),),
            {**TWO_FREE_ZONES, (GEAR, MOD_A): 2},
            {(GEAR, MOD_A): -2, (SIDE_GEAR, MOD_A): 1},
            id="remove-unworn",
        ),
        pytest.param(
            (ModularChange(item=MOD_A, wear=True, count=1),),
            {(SIDE_GEAR, MOD_A): 1, (SIDE_GEAR, MOD_B): 1},
            {(SIDE_GEAR, MOD_A): -1},
            id="wear-without-a-free-zone",
        ),
    ],
)
def test_fixes_that_would_not_apply_are_left_out(
    cards: CardDatabase,
    actions: tuple[Action, ...],
    before: Deltas,
    deltas: Deltas,
) -> None:
    _, _, (item,) = broken(cards, deltas, one(*actions), before=before)
    assert [f.kind for f in item.fixes] == [FixKind.DROP]


def test_other_broken_card_does_not_disqualify_a_fix(cards: CardDatabase) -> None:
    both = one(HandsChange(items=(LOADOUT_BLADE_A, LOADOUT_BLADE_B)))
    deltas = {(GEAR, LOADOUT_BLADE_A): -1, (GEAR, LOADOUT_BLADE_B): -1}
    before = {(SIDE_GEAR, SIDE_BLADE): 1}
    _, _, breaks = broken(cards, deltas, both, before=before)
    assert [[f.card for f in b.fixes] for b in breaks] == [[SIDE_BLADE, None]] * 2


def test_hands_item_missing_from_the_card_data(cards: CardDatabase) -> None:
    hands = one(HandsChange(items=(LOADOUT_BLADE_B, CardKey("Not In Data"))))
    before = {(SIDE_GEAR, SIDE_BLADE): 1}
    deltas = {(GEAR, LOADOUT_BLADE_B): -1}
    _, _, (item,) = broken(cards, deltas, hands, before=before)
    assert SIDE_BLADE in [f.card for f in item.fixes]


@pytest.mark.parametrize(
    ("action", "gone", "offered"),
    [
        pytest.param(swap(ins={S0: 1}), S0, (UNDATED, S1), id="swap"),
        pytest.param(AddCut(key=S0, delta=1), S0, (UNDATED,), id="add-cut"),
        pytest.param(
            ZoneChange(zone=EquipZone.HEAD, item=SPARE_HEAD),
            SPARE_HEAD,
            (FUTURE_HEAD,),
            id="zone",
        ),
        pytest.param(
            HandsChange(items=(SIDE_BLADE,)),
            SIDE_BLADE,
            (LOADOUT_BLADE_A,),
            id="hands",
        ),
        pytest.param(
            ModularChange(item=MOD_A, wear=True, count=1),
            MOD_A,
            (MOD_B,),
            id="modular",
        ),
    ],
)
def test_illegal_card_fixes(
    cards: CardDatabase,
    action: Action,
    gone: CardKey,
    offered: tuple[CardKey, ...],
) -> None:
    """A format change leaves only ``offered`` legal among the candidates."""
    for key in offered:
        cards = changed_cards(cards, key, legality={Format.CC: True, Format.LL: True})
    before = {
        (SIDE_GEAR, SIDE_BLADE): 1,
        (SIDE_GEAR, MOD_A): 1,
        (SIDE_GEAR, MOD_B): 1,
        **TWO_FREE_ZONES,
    }
    old, new = states(cards, {}, one(action), before=before)
    new = replace(new, format=Format.LL)
    (item,) = run(old, new, cards).breaks
    assert (item.card, item.kind) == (gone, BreakKind.ILLEGAL)
    assert [f.card for f in item.fixes] == [*offered, None]


def test_fix_check_runs_the_rule_tag_swaps(cards: CardDatabase) -> None:
    """The tag swap takes a copy first, so the best candidate can't apply."""
    takes = TagSwap(cut_tag="pitch:1", add_tag="a", count=1)
    both = one(takes, swap(ins={S0: 2}))
    old, new = states(cards, {(SIDE, S0): -2}, both, before={(SIDE, PITCHED): 2})
    old, new = tagged(old, new, (S0, "a"), (S1, "a"))
    (item,) = run(old, new, cards).breaks
    assert [f.card for f in item.fixes] == [PITCHED, None]


def test_breaks_list_target_matchups(cards: CardDatabase) -> None:
    """A general rule naming a target and a target's own rule."""
    target = CardKey("@tag:aggro")
    named = one(swap(ins={S0: 1}), n=1)
    own = one(swap(ins={S0: 1}), n=2).replace(
        scope=HeroScope(hero=target), condition=None
    )
    old, new = states(cards, {(SIDE, S0): -2}, named, own)
    matchups = (Matchup(hero=target),)
    old = replace(old, matchups=matchups)
    new = replace(new, matchups=matchups)
    found = run(old, new, cards).breaks
    assert [tuple(p.hero for p in b.plans) for b in found] == [(target,), (target,)]
