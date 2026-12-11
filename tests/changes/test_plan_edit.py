"""Tests for setting swaps directly on a plan (``changes/plan_edit.py``)."""

import datetime as dt
from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlmodel import Session

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes import plan_edit
from fab_sideboard_companion.changes.plan_edit import (
    EditTarget,
    PlanEditError,
    equipment_options,
    set_copies,
    set_equipment,
)
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckZone
from fab_sideboard_companion.domain.enums import Format, Pitch, PlanKind
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    Condition,
    HeroScope,
    Rule,
    new_rule_id,
)
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.domain.targets import Target, TargetKind
from fab_sideboard_companion.engine.actions import NOT_FULLY_APPLIED
from fab_sideboard_companion.engine.stacking import STACKING
from fab_sideboard_companion.store import plans, repo, resolution
from tests.changes.causes_helpers import changed
from tests.factories import (
    FILLERS,
    LOADOUT_BLADE_A,
    LOADOUT_BLADE_B,
    LOADOUT_CHEST,
    LOADOUT_HEAD,
    OUTSIDER,
    OUTSIDER_HEAD,
    SIDE_FILLERS,
    SPARE_HEAD,
    clean_card_db,
    clean_decklist,
    cut,
    cut_tag,
    put,
    put_tag,
    swap_lines,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from sqlalchemy import Engine

    from fab_sideboard_companion.domain.rules import Line
    from fab_sideboard_companion.engine.deck_resolution import MatchupResult

VERSION = "sample-1"
TODAY = dt.date(2026, 12, 1)
AURORA = CardKey("Aurora, Shooting Star")
HARPOON = CardKey("Goldfin Harpoon", Pitch.WHITE)
F0, F1, F2, F3 = FILLERS[:4]
S0, S1 = SIDE_FILLERS
TALISHAR = CardKey("Talishar, the Lost Prince")
"""A weapon that is not in the deck."""
PLAIN = PlanKey(AURORA)
FIRST = PlanKey(AURORA, PlanKind.FIRST)
TAGS = (
    DeckTags()
    .add_opponent_tag(AURORA, "aggro")
    .add_role_tag(F0, "slow")
    .add_role_tag(F1, "slow")
    .add_role_tag(S0, "fast")
    .add_role_tag(S1, "fast")
)


@pytest.fixture(scope="module")
def db(card_db: CardDatabase) -> CardDatabase:
    """Return the filler cards with a version, as ``load`` gives it."""
    return CardDatabase({c.key: c for c in clean_card_db(card_db)}, version=VERSION)


def make_target(
    session: Session,
    db: CardDatabase,
    *plan_keys: PlanKey,
    tags: DeckTags = TAGS,
) -> EditTarget:
    """Save the filler deck (2 Harpoons in main, 1 in the sideboard) with plans."""
    deltas = {(DeckZone.MAIN, HARPOON): 2, (DeckZone.SIDE_CARDS, HARPOON): 1}
    deck = repo.create_deck(
        session,
        name="Deck",
        deck_format=Format.CC,
        decklist=changed(clean_decklist(db), db, deltas),
        card_db_version=VERSION,
    )
    plans.save_tags(session, deck, tags)
    for key in plan_keys or (PLAIN,):
        plans.create_matchup(
            session,
            deck,
            Matchup(hero=key.hero, kind=key.kind, variant_name=key.name),
        )
    return EditTarget(session, db, deck, (plan_keys or (PLAIN,))[0], TODAY)


@pytest.fixture
def target(session: Session, db: CardDatabase) -> EditTarget:
    return make_target(session, db)


def general(target: EditTarget, *lines: Line, name: str | None = None) -> Rule:
    """Add a general rule against aggro heroes, after the others."""
    rule = Rule(
        id=new_rule_id(),
        name=name,
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"aggro"})),
        lines=lines,
        priority=0,
    )
    return plans.add_rule_last(target.session, target.deck, rule)


def hero_rule(
    target: EditTarget, *lines: Line, name: str | None = None, shared: bool = False
) -> Rule:
    """Add a hero rule: on in the target's plan only, or in every plan."""
    rule = Rule(
        id=new_rule_id(),
        name=name,
        scope=HeroScope(hero=target.plan.hero),
        lines=lines,
        priority=0,
    )
    if shared:
        return plans.add_rule_last(target.session, target.deck, rule)
    return plans.add_hero_rule(target.session, target.deck, rule, target.plan)


def resolved(target: EditTarget, plan: PlanKey | None = None) -> MatchupResult:
    """Resolve a plan (the target's) from the database."""
    deck_id = target.deck.id
    assert deck_id is not None
    return resolution.resolve_matchup(
        target.session, deck_id, plan or target.plan, target.cards, today=TODAY
    )


def deck_of(result: MatchupResult) -> Counter:
    return result.resolved.config.match_deck


def codes(result: MatchupResult) -> set[str]:
    return {flag.code for flag in result.resolved.config.flags}


def own_rules(target: EditTarget) -> list[Rule]:
    return plans.list_hero_rules(target.session, target.deck, target.plan.hero)


def lines_of(target: EditTarget) -> list[tuple[Line, ...]]:
    return [rule.lines for rule in own_rules(target)]


def off_in(target: EditTarget, plan: PlanKey | None = None) -> frozenset[str]:
    found = plans.get_matchup(target.session, target.deck, plan or target.plan)
    assert found is not None
    return found.disabled_rule_ids


def check_copies(target: EditTarget, key: CardKey, count: int) -> MatchupResult:
    """Set the copies; check that only ``key`` changed and nothing is flagged."""
    before = resolved(target)
    result = set_copies(target, key, count)
    assert deck_of(result) == +Counter({**deck_of(before), key: count})
    assert result.resolved.config.loadout == before.resolved.config.loadout
    assert NOT_FULLY_APPLIED not in codes(result) - codes(before)
    return result


# --- Copies -------------------------------------------------------------------


@pytest.mark.parametrize("key", [F0, HARPOON, S0])
def test_set_copies(target: EditTarget, key: CardKey) -> None:
    decklist = resolved(target)
    main = deck_of(decklist)[key]
    total = {F0: 3, HARPOON: 3, S0: 2}[key]
    for count in (0, total, 1, total, 0, main):
        check_copies(target, key, count)
        line = (
            put(key, count - main) if count > main else cut(key, max(main - count, 1))
        )
        assert lines_of(target) == ([] if count == main else [(line,)])


def test_own_rule_is_on_in_its_plan_only(session: Session, db: CardDatabase) -> None:
    target = make_target(session, db, PLAIN, FIRST)
    check_copies(target, F0, 1)
    (rule,) = own_rules(target)
    assert rule.name is None
    assert rule.id in off_in(target, FIRST)
    assert deck_of(resolved(target, FIRST))[F0] == 3


def test_unchanged_count_writes_nothing(target: EditTarget) -> None:
    general(target, put(S0))
    check_copies(target, S0, 1)
    assert own_rules(target) == []


def test_other_lines_are_kept(target: EditTarget) -> None:
    rule = hero_rule(target, cut_tag("slow"), put(S0), cut(F2), name="My plan")
    check_copies(target, F2, 0)
    check_copies(target, S1, 2)
    (edited,) = own_rules(target)
    assert (edited.id, edited.name) == (rule.id, "My plan")
    assert set(edited.lines) == {cut_tag("slow"), put(S0), cut(F2, 3), put(S1, 2)}
    check_copies(target, F2, 3)
    check_copies(target, S1, 0)
    (edited,) = own_rules(target)
    assert set(edited.lines) == {cut_tag("slow"), put(S0)}


def test_own_tag_pick_is_overridden(target: EditTarget) -> None:
    hero_rule(target, cut_tag("slow", 2), put(S0))
    check_copies(target, F0, 3)
    assert lines_of(target) == [(cut(F1), put(S0))]


# --- Shared hero rules --------------------------------------------------------


@pytest.mark.parametrize(
    "lines", [(cut(F0), cut(F1), put(S0, 2)), (cut_tag("slow", 2), put(S0, 2))]
)
@pytest.mark.parametrize("count", [0, 3])
def test_shared_rule_changes_only_this_plan(
    session: Session, db: CardDatabase, lines: tuple[Line, ...], count: int
) -> None:
    target = make_target(session, db, PLAIN, FIRST)
    rule = hero_rule(target, *lines, shared=True)
    before = resolved(target, FIRST)
    result = check_copies(target, F0, count)
    assert STACKING not in codes(result)
    assert off_in(target) == {rule.id}
    assert resolved(target, FIRST).resolved == before.resolved


def test_general_rule_the_shared_rule_held_back_stays_without_effect(
    session: Session, db: CardDatabase
) -> None:
    """Switching the shared rule off ends its protection too."""
    target = make_target(session, db, PLAIN, FIRST)
    general(target, cut(F1), cut(F2), put(S1, 2))
    hero_rule(target, cut_tag("slow"), put_tag("fast"), shared=True)
    check_copies(target, F0, 0)


def test_number_wins_even_if_another_rule_falls_short(
    session: Session, db: CardDatabase
) -> None:
    """A rule of this plan cuts what only the switched-off shared rule brought in."""
    target = make_target(session, db, PLAIN, FIRST)
    hero_rule(target, put(S0), shared=True)
    hero_rule(target, cut_tag("fast"))
    hero_rule(target, cut(F2))
    result = set_copies(target, S0, 2)
    assert deck_of(result)[S0] == 2
    assert NOT_FULLY_APPLIED in codes(result)


def test_shared_rule_about_other_cards_stays_on(
    session: Session, db: CardDatabase
) -> None:
    target = make_target(session, db, PLAIN, FIRST)
    hero_rule(target, cut(F0), put(S0), shared=True)
    check_copies(target, F1, 1)
    assert off_in(target) == frozenset()


# --- General rules ------------------------------------------------------------


@pytest.mark.parametrize("count", [0, 1])
def test_general_rule_loses_that_card_only(target: EditTarget, count: int) -> None:
    general(target, cut(F0), put(S0))
    result = check_copies(target, F0, count)
    assert deck_of(result)[S0] == 1
    assert STACKING not in codes(result)
    assert off_in(target) == frozenset()


def test_general_rule_back_to_the_deck_default(target: EditTarget) -> None:
    """No line can say "the default": the rule is switched off here."""
    rule = general(target, put(S0))
    check_copies(target, S0, 0)
    assert off_in(target) == {rule.id}
    assert own_rules(target) == []


def test_both_cards_of_a_general_rule_back_to_the_default(target: EditTarget) -> None:
    rule = general(target, cut(F0), put(S0))
    check_copies(target, F0, 3)
    check_copies(target, S0, 0)
    assert off_in(target) == {rule.id}
    assert own_rules(target) == []


def test_chained_general_rules(target: EditTarget) -> None:
    general(target, cut(F0), put(S0))
    general(target, cut(F0), cut(F1), put(S1, 2))
    result = check_copies(target, F0, 3)
    assert deck_of(result)[F1] == 2
    assert deck_of(result)[S1] == 2
    assert STACKING not in codes(result)


def test_edit_that_starves_a_general_rule_switches_it_off(target: EditTarget) -> None:
    """The own rule's cards are no longer there for a tag rule to pick."""
    general(target, cut(F0), put(S0))
    starved = general(target, cut_tag("slow", 2), put_tag("fast", 2))
    result = check_copies(target, F0, 0)
    assert starved.id in off_in(target)
    assert NOT_FULLY_APPLIED not in codes(result)


def test_general_tag_rule_keeps_its_other_picks(target: EditTarget) -> None:
    general(target, cut_tag("slow", 2), put_tag("fast", 2))
    result = check_copies(target, F0, 3)
    assert deck_of(result)[F1] == 2


def test_back_to_default_deletes_the_rule(target: EditTarget) -> None:
    general(target, cut(F0), put(S0))
    before = deck_of(resolved(target))
    check_copies(target, F0, 0)
    assert own_rules(target)
    result = check_copies(target, F0, before[F0])
    assert deck_of(result) == before
    assert own_rules(target) == []
    assert off_in(target) == frozenset()


# --- Equipment ----------------------------------------------------------------


def worn(result: MatchupResult) -> tuple[CardKey, ...]:
    return result.resolved.config.loadout.items


def test_set_equipment(target: EditTarget) -> None:
    hero_rule(target, cut(F0), put(S0))
    result = set_equipment(target, LOADOUT_HEAD, SPARE_HEAD)
    assert SPARE_HEAD in worn(result)
    assert LOADOUT_HEAD not in worn(result)
    (rule,) = own_rules(target)
    assert set(rule.lines) == {*swap_lines(LOADOUT_HEAD, SPARE_HEAD), cut(F0), put(S0)}
    result = set_equipment(target, SPARE_HEAD, LOADOUT_HEAD)
    assert LOADOUT_HEAD in worn(result)
    (rule,) = own_rules(target)
    assert set(rule.lines) == {cut(F0), put(S0)}


def test_swap_back_deletes_the_rule(target: EditTarget) -> None:
    set_equipment(target, LOADOUT_HEAD, SPARE_HEAD)
    set_equipment(target, SPARE_HEAD, LOADOUT_HEAD)
    assert own_rules(target) == []


def test_wearing_the_same_item_writes_nothing(target: EditTarget) -> None:
    set_equipment(target, LOADOUT_HEAD, LOADOUT_HEAD)
    assert own_rules(target) == []


def test_equipment_back_to_the_deck_default(target: EditTarget) -> None:
    """A general swap undone leaves nothing to write: the rule goes off here."""
    rule = general(target, *swap_lines(LOADOUT_HEAD, SPARE_HEAD), cut(F0), put(S0))
    before = deck_of(resolved(target))
    result = set_equipment(target, SPARE_HEAD, LOADOUT_HEAD)
    assert LOADOUT_HEAD in worn(result)
    assert deck_of(result) == before
    assert off_in(target) == {rule.id}


def test_shared_swap_stays_in_the_other_plan(
    session: Session, db: CardDatabase
) -> None:
    target = make_target(session, db, PLAIN, FIRST)
    hero_rule(target, *swap_lines(LOADOUT_HEAD, SPARE_HEAD), cut(F0), shared=True)
    before = resolved(target, FIRST)
    result = set_equipment(target, SPARE_HEAD, LOADOUT_HEAD)
    assert LOADOUT_HEAD in worn(result)
    assert deck_of(result)[F0] == 2
    assert resolved(target, FIRST).resolved == before.resolved


@pytest.mark.parametrize(
    ("out", "into"),
    [(LOADOUT_CHEST, SPARE_HEAD), (LOADOUT_HEAD, LOADOUT_CHEST)],
)
def test_other_slot_is_refused(target: EditTarget, out: CardKey, into: CardKey) -> None:
    with pytest.raises(PlanEditError, match="same slot"):
        set_equipment(target, out, into)
    assert own_rules(target) == []


# --- Refusals and the result --------------------------------------------------


@pytest.mark.parametrize(
    ("key", "count", "reason"),
    [
        (F0, 4, "only 3"),
        (HARPOON, 4, "only 3"),
        (F0, -1, "fewer than 0"),
        (F1, 2, "core"),
        (OUTSIDER, 1, "not a deck card"),
        (AURORA, 1, "not a deck card"),
        (LOADOUT_HEAD, 0, "not a deck card"),
        (TALISHAR, 1, "not a deck card"),
    ],
)
def test_refusals(
    session: Session, db: CardDatabase, key: CardKey, count: int, reason: str
) -> None:
    target = make_target(session, db, tags=TAGS.lock(F1))
    before = resolved(target)
    with pytest.raises(PlanEditError, match=reason):
        set_copies(target, key, count)
    assert own_rules(target) == []
    assert resolved(target) == before


@pytest.mark.parametrize(
    ("out", "into", "reason"),
    [
        (SPARE_HEAD, LOADOUT_HEAD, "isn't worn"),
        (LOADOUT_HEAD, OUTSIDER_HEAD, "not in the deck's equipment"),
        (LOADOUT_HEAD, F0, "not in the deck's equipment"),
        (LOADOUT_BLADE_A, LOADOUT_BLADE_B, "no free copy"),
    ],
)
def test_equipment_refusals(
    target: EditTarget, out: CardKey, into: CardKey, reason: str
) -> None:
    with pytest.raises(PlanEditError, match=reason):
        set_equipment(target, out, into)
    assert own_rules(target) == []


def test_no_such_plan_is_refused(target: EditTarget) -> None:
    gone = replace(target, plan=FIRST)
    with pytest.raises(PlanEditError, match="no matchup"):
        set_copies(gone, F0, 1)
    with pytest.raises(PlanEditError, match="no matchup"):
        set_equipment(gone, LOADOUT_HEAD, SPARE_HEAD)


def test_goal_no_rule_reaches_is_refused(
    target: EditTarget, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(plan_edit._Edit, "find", lambda _edit, _write: None)
    with pytest.raises(PlanEditError, match="Can't play 1"):
        set_copies(target, F0, 1)
    assert own_rules(target) == []
    assert off_in(target) == frozenset()


def test_core_card_can_go_above_and_back(session: Session, db: CardDatabase) -> None:
    target = make_target(session, db, tags=TAGS.lock(HARPOON))
    check_copies(target, HARPOON, 3)
    check_copies(target, HARPOON, 2)
    assert own_rules(target) == []


def test_returns_what_is_stored(target: EditTarget) -> None:
    general(target, cut(F0), put(S0))
    assert set_copies(target, F0, 0) == resolved(target)
    assert set_equipment(target, LOADOUT_HEAD, SPARE_HEAD) == resolved(target)


@pytest.mark.parametrize("kind", [TargetKind.CLASS, TargetKind.TAG, TargetKind.NAME])
def test_targets_without_a_hero(
    session: Session, db: CardDatabase, kind: TargetKind
) -> None:
    value = "wizard" if kind is TargetKind.CLASS else "aggro"
    plan = PlanKey(CardKey(Target(kind, value).name))
    target = make_target(session, db, plan, PLAIN)
    rule = general(target, cut(F0), put(S0))
    check_copies(target, F0, 0)
    check_copies(target, S1, 2)
    assert deck_of(resolved(target, PLAIN))[F0] == 2
    assert rule.id not in off_in(target)


def check_head_swap(target: EditTarget) -> None:
    """Wear the other head item; check that nothing else changed."""
    before = resolved(target)
    heads = (LOADOUT_HEAD, SPARE_HEAD)
    out, into = heads if LOADOUT_HEAD in worn(before) else heads[::-1]
    result = set_equipment(target, out, into)
    assert Counter(worn(result)) == Counter(worn(before)) - Counter([out]) + Counter(
        [into]
    )
    assert deck_of(result) == deck_of(before)


@pytest.fixture
def make_session(engine: Engine) -> Iterator[Session]:
    """Return a session whose work each example rolls back."""
    with Session(engine) as db_session:
        yield db_session


GENERAL_RULES: tuple[tuple[Line, ...], ...] = (
    (cut(F0), put(S0)),
    (cut_tag("slow", 2), put_tag("fast", 2)),
    (put(S0),),
    (cut(F1), cut(F2), put(S1, 2)),
    (cut(S0), put(S1)),
    (*swap_lines(LOADOUT_HEAD, SPARE_HEAD), put(S0)),
)
SHARED_RULES: tuple[tuple[Line, ...], ...] = (
    (cut(F0), put(S1)),
    (cut_tag("slow"), put_tag("fast")),
    (cut(F3), *swap_lines(LOADOUT_HEAD, SPARE_HEAD)),
)


@pytest.mark.slow
@settings(
    max_examples=100,
    deadline=None,
    derandomize=True,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    general_rules=st.lists(st.sampled_from(GENERAL_RULES), max_size=3, unique=True),
    shared=st.lists(st.sampled_from(SHARED_RULES), max_size=2, unique=True),
    edits=st.lists(
        st.tuples(
            st.sampled_from([FIRST, PLAIN]),
            st.sampled_from([F0, F1, F2, HARPOON, S0, S1, None]),
            st.integers(0, 2),
        ),
        min_size=1,
        max_size=5,
    ),
)
def test_only_the_edited_card_changes(
    make_session: Session,
    db: CardDatabase,
    general_rules: list[tuple[Line, ...]],
    shared: list[tuple[Line, ...]],
    edits: list[tuple[PlanKey, CardKey | None, int]],
) -> None:
    make_session.rollback()  # the example before
    base = make_target(make_session, db, PLAIN, FIRST)
    for lines in general_rules:
        general(base, *lines)
    for lines in shared:
        hero_rule(base, *lines, shared=True)
    for plan, key, count in edits:
        target = replace(base, plan=plan)
        other = FIRST if plan == PLAIN else PLAIN
        before = resolved(target, other)
        if key is None:
            check_head_swap(target)
        else:
            check_copies(target, key, count)
        assert resolved(target, other).resolved == before.resolved


def test_equipment_options_are_accepted_by_set_equipment(target: EditTarget) -> None:
    options = equipment_options(target)
    assert SPARE_HEAD in options[LOADOUT_HEAD]
    assert LOADOUT_CHEST not in options[LOADOUT_HEAD]
    for worn_key, fits in options.items():
        assert worn_key not in fits
        for replacement in fits:
            set_equipment(target, worn_key, replacement)
            set_equipment(target, replacement, worn_key)
    assert own_rules(target) == []
