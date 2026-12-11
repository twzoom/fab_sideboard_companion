"""Tests for sharing one card's swap with chosen plans (``changes/shared_swap.py``)."""

import datetime as dt
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes.shared_swap import (
    SharedSwapError,
    ShareTarget,
    share_swap,
)
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format, PlanKind
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    Condition,
    HeroScope,
    Line,
    Rule,
    RulePair,
    new_rule_id,
)
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.domain.targets import name_target
from fab_sideboard_companion.store import plans, repo, resolution
from tests.factories import (
    FILLERS,
    OUTSIDER,
    SIDE_FILLERS,
    clean_card_db,
    clean_decklist,
    cut,
    put,
    put_tag,
)

if TYPE_CHECKING:
    from sqlmodel import Session

VERSION = "sample-1"
TODAY = dt.date(2026, 12, 1)
AURORA = CardKey("Aurora, Shooting Star")
KAYO = CardKey("Kayo, Armed and Dangerous")
F0, F1 = FILLERS[:2]
S0, S1 = SIDE_FILLERS
A = PlanKey(AURORA)
A_FIRST = PlanKey(AURORA, PlanKind.FIRST)
K = PlanKey(KAYO)
TAGS = (
    DeckTags()
    .add_opponent_tag(AURORA, "aggro")
    .add_role_tag(S0, "fast")
    .add_role_tag(S1, "fast")
)


@pytest.fixture(scope="module")
def db(card_db: CardDatabase) -> CardDatabase:
    """Return the filler cards with a version, as ``load`` gives it."""
    return CardDatabase({c.key: c for c in clean_card_db(card_db)}, version=VERSION)


def make_target(session: Session, db: CardDatabase, *keys: PlanKey) -> ShareTarget:
    """Save the filler deck (3 of each filler, 2 of each side filler) with plans."""
    deck = repo.create_deck(
        session,
        name="Deck",
        deck_format=Format.CC,
        decklist=clean_decklist(db),
        card_db_version=VERSION,
    )
    plans.save_tags(session, deck, TAGS)
    for key in keys:
        plans.create_matchup(
            session, deck, Matchup(hero=key.hero, kind=key.kind, variant_name=key.name)
        )
    return ShareTarget(session, db, deck)


def hero_rule(
    target: ShareTarget, plan: PlanKey, *lines: Line, shared: bool = False
) -> Rule:
    """Add a hero rule: on in ``plan`` only, or in every plan of its hero."""
    rule = Rule(
        id=new_rule_id(), scope=HeroScope(hero=plan.hero), lines=lines, priority=0
    )
    if shared:
        return plans.add_rule_last(target.session, target.deck, rule)
    return plans.add_hero_rule(target.session, target.deck, rule, plan)


def general(target: ShareTarget, *lines: Line) -> Rule:
    """Add a general rule against aggro heroes."""
    rule = Rule(
        id=new_rule_id(),
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"aggro"})),
        lines=lines,
        priority=0,
    )
    return plans.add_rule_last(target.session, target.deck, rule)


def rules(target: ShareTarget) -> dict[str, Rule]:
    return {r.id: r for r in plans.list_rules(target.session, target.deck)}


def off_in(target: ShareTarget, plan: PlanKey) -> frozenset[str]:
    matchup = plans.get_matchup(target.session, target.deck, plan)
    assert matchup is not None
    return matchup.disabled_rule_ids


def count(target: ShareTarget, plan: PlanKey, key: CardKey) -> int:
    deck_id = target.deck.id
    assert deck_id is not None
    found = resolution.resolve_matchup(
        target.session, deck_id, plan, target.cards, today=TODAY
    )
    return found.resolved.config.match_deck[key]


def test_new_rule_lists_the_chosen_heroes(session: Session, db: CardDatabase) -> None:
    target = make_target(session, db, A, K)

    rule_id = share_swap(target, S0, 1, [A, K])

    assert rule_id is not None
    rule = rules(target)[rule_id]
    assert rule.scope == GENERAL
    assert rule.condition == Condition(heroes=frozenset({AURORA, KAYO}))
    assert rule.lines == (put(S0),)
    assert count(target, A, S0) == count(target, K, S0) == 1


def test_hero_lines_of_the_card_go(session: Session, db: CardDatabase) -> None:
    target = make_target(session, db, A, K)
    mixed = hero_rule(target, A, put(S0, 2), cut(F0, 2))
    only = hero_rule(target, A, put(S0))
    kayo = hero_rule(target, K, put(S0, 2), cut(F0, 2))

    share_swap(target, S0, 1, [A])

    stored = rules(target)
    assert stored[mixed.id].lines == (cut(F0, 2),)
    assert only.id not in stored
    assert stored[kayo.id] == kayo
    assert count(target, A, S0) == 1
    assert count(target, A, F0) == 1


def test_unchosen_plan_of_listed_hero_has_it_off(
    session: Session, db: CardDatabase
) -> None:
    target = make_target(session, db, A, A_FIRST)

    rule_id = share_swap(target, S0, 1, [A])

    assert rule_id is not None
    assert rule_id not in off_in(target, A)
    assert rule_id in off_in(target, A_FIRST)
    assert (count(target, A, S0), count(target, A_FIRST, S0)) == (1, 0)

    assert share_swap(target, S0, 1, [A_FIRST]) == rule_id
    assert rule_id in off_in(target, A)
    assert rule_id not in off_in(target, A_FIRST)


def test_shared_hero_rule_is_copied(session: Session, db: CardDatabase) -> None:
    target = make_target(session, db, A, A_FIRST)
    before = hero_rule(target, A, cut(F1), shared=True)
    both = hero_rule(target, A, put(S0, 2), cut(F0, 2), shared=True)
    plans.acknowledge_pair(session, target.deck, RulePair.of(before.id, both.id))

    share_swap(target, S0, 1, [A])

    stored = rules(target)
    assert stored[both.id] == both
    (copy,) = [
        r for r in stored.values() if r.id not in {before.id, both.id} and r.hero
    ]
    assert copy.lines == (cut(F0, 2),)
    order = [r.id for r in plans.list_hero_rules(session, target.deck, AURORA)]
    assert order == [before.id, both.id, copy.id]
    assert both.id in off_in(target, A)
    assert copy.id not in off_in(target, A)
    assert copy.id in off_in(target, A_FIRST)
    assert RulePair.of(before.id, copy.id) in plans.load_pair_acks(session, target.deck)
    assert (count(target, A, S0), count(target, A_FIRST, S0)) == (1, 2)


def test_reuse_keeps_exactly_the_chosen(session: Session, db: CardDatabase) -> None:
    target = make_target(session, db, A, K, A_FIRST)
    rule_id = share_swap(target, S0, 1, [A, A_FIRST, K])
    assert rule_id is not None

    assert share_swap(target, S0, 1, [A]) == rule_id

    assert rules(target)[rule_id].condition == Condition(heroes=frozenset({AURORA}))
    assert count(target, K, S0) == 0
    assert rule_id not in off_in(target, K)
    assert rule_id in off_in(target, A_FIRST)
    assert share_swap(target, S0, 1, []) is None
    assert rule_id not in rules(target)
    assert off_in(target, A_FIRST) == frozenset()


def test_other_shared_swap_of_the_card_stops(
    session: Session, db: CardDatabase
) -> None:
    target = make_target(session, db, A, A_FIRST, K)
    two = share_swap(target, S0, 2, [A, A_FIRST, K])
    assert two is not None

    one = share_swap(target, S0, 1, [A])  # A_FIRST stays on +2

    assert one is not None
    assert two in off_in(target, A)
    assert rules(target)[two].condition == Condition(heroes=frozenset({AURORA, KAYO}))
    assert (count(target, A, S0), count(target, A_FIRST, S0)) == (1, 2)

    share_swap(target, S0, 1, [A, A_FIRST])  # every Aurora plan: unlisted

    assert rules(target)[two].condition == Condition(heroes=frozenset({KAYO}))
    assert two not in off_in(target, A)
    share_swap(target, S0, 1, [A, A_FIRST, K])
    assert two not in rules(target)
    assert count(target, K, S0) == 1


def test_general_rule_naming_the_card_is_switched_off(
    session: Session, db: CardDatabase
) -> None:
    target = make_target(session, db, A, K)
    aggro = general(target, put(S0, 2), cut(F1, 2))

    share_swap(target, S0, 1, [A, K])

    assert aggro.id in off_in(target, A)
    assert aggro.id not in off_in(target, K)  # never applied there
    assert (count(target, A, S0), count(target, A, F1)) == (1, 3)


def test_a_class_matchup_can_be_chosen(session: Session, db: CardDatabase) -> None:
    wizard = PlanKey(CardKey("@class:wizard"))
    target = make_target(session, db, wizard)

    rule_id = share_swap(target, S0, 1, [wizard])

    assert rule_id is not None
    assert rules(target)[rule_id].condition == Condition(
        heroes=frozenset({wizard.hero})
    )
    assert count(target, wizard, S0) == 1


def test_hero_line_skips_shared_swap(session: Session, db: CardDatabase) -> None:
    target = make_target(session, db, A, K)
    share_swap(target, S0, 1, [A, K])

    hero_rule(target, A, put(S0, 2))

    assert (count(target, A, S0), count(target, K, S0)) == (2, 1)


@pytest.mark.parametrize(
    ("share", "message"),
    [
        ((OUTSIDER, 1, [A]), "not a deck card"),
        ((S0, 0, [A]), "1 to 99 copies"),
        ((S0, 3, [A]), "only 2 of"),
        ((F0, -4, [A]), "only 3 of"),
        ((S0, 1, [PlanKey(AURORA, PlanKind.SECOND)]), "no matchup"),
    ],
)
def test_refusals_write_nothing(
    session: Session,
    db: CardDatabase,
    share: tuple[CardKey, int, list[PlanKey]],
    message: str,
) -> None:
    target = make_target(session, db, A)
    mine = hero_rule(target, A, put(S0))

    with pytest.raises(SharedSwapError, match=message):
        share_swap(target, *share)

    assert rules(target) == {mine.id: mine}


def test_core_cut_and_unnamed_matchup_refused(
    session: Session, db: CardDatabase
) -> None:
    unnamed = PlanKey(CardKey(name_target("Fatigue").name))
    target = make_target(session, db, A, unnamed)
    plans.save_tags(session, target.deck, TAGS.lock(F0))

    with pytest.raises(SharedSwapError, match="core"):
        share_swap(target, F0, -1, [A])
    with pytest.raises(SharedSwapError, match="Pick a hero"):
        share_swap(target, S0, 1, [unnamed])
    assert rules(target) == {}


def test_own_tag_line_that_keeps_skipping_is_refused(
    session: Session, db: CardDatabase
) -> None:
    target = make_target(session, db, A)
    fast = hero_rule(target, A, put_tag("fast"), put(S0))

    with pytest.raises(SharedSwapError, match="tag line"):
        share_swap(target, S0, 1, [A])

    assert rules(target) == {fast.id: fast}
