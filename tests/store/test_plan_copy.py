"""Tests for copying a deck's plan into a new deck."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Format, Pitch, PlanKind, TurnOrder
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    Condition,
    HeroScope,
    Rule,
    RulePair,
)
from fab_sideboard_companion.domain.tags import DeckTags, TagRanking
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.plan_copy import copy_plan
from tests.factories import cut, put

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.store.models import Deck

DASH = CardKey("Dash, Inventor Extraordinaire")
SINGULARITY = CardKey("Singularity", Pitch.RED)
BALL_LIGHTNING = CardKey("Ball Lightning", Pitch.RED)
BATTERY_PACK = CardKey("Evo Battery Pack", Pitch.YELLOW)
HEAD = CardKey("Teklo Base Head")
KANO = CardKey("Kano")
BRAVO = CardKey("Bravo")
RULE_IDS = [f"01968a2e-4c1d-7a3b-9f00-0123456789a{i}" for i in "abcd"]
PRINT = "a" * 64


def make_deck(
    session: Session, db: CardDatabase, name: str, fmt: Format = Format.CC
) -> Deck:
    decklist = DeckList(
        DASH,
        db,
        main={SINGULARITY: 3, BATTERY_PACK: 1, BALL_LIGHTNING: 3},
        default_loadout={HEAD: 1},
        side_cards={BALL_LIGHTNING: 1},
    )
    return repo.create_deck(
        session, name=name, deck_format=fmt, decklist=decklist, card_db_version="v1"
    )


def general(rule_id: str, priority: int) -> Rule:
    return Rule(
        id=rule_id,
        name=f"General {priority}",
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"aggro"})),
        lines=(put(BALL_LIGHTNING),),
        priority=priority,
    )


def source_deck(session: Session, db: CardDatabase, fmt: Format = Format.CC) -> Deck:
    """Return a deck with every kind of plan state."""
    deck = make_deck(session, db, "Source", fmt)
    plans.save_tags(
        session,
        deck,
        DeckTags(
            role=frozenset({(SINGULARITY, "finisher")}),
            core=frozenset({BATTERY_PACK}),
            opponent=frozenset({(KANO, "control"), (BRAVO, "aggro")}),
            rankings=frozenset({TagRanking("pitch:1", (SINGULARITY, BALL_LIGHTNING))}),
        ),
    )
    plans.save_stat_tags(session, deck, ["finisher", "core"])
    # Two rules share a priority: their order must survive the new ids.
    plans.save_rule(session, deck, general(RULE_IDS[0], 0))
    plans.save_rule(session, deck, general(RULE_IDS[1], 1))
    plans.save_rule(session, deck, general(RULE_IDS[3], 1))
    plans.save_rule(
        session,
        deck,
        Rule(
            id=RULE_IDS[2],
            scope=HeroScope(hero=KANO),
            lines=(cut(SINGULARITY),),
            priority=0,
        ),
    )
    plans.create_matchup(
        session,
        deck,
        Matchup(
            hero=KANO,
            disabled_rule_ids=frozenset({RULE_IDS[1], RULE_IDS[2]}),
            turn_order=TurnOrder.FIRST,
            note="Race him.",
            fat_deck=True,
            acknowledged_fingerprints=frozenset({PRINT}),
            fabrary_name="Kano 2nd",
            import_warnings=("-2x Zeta: left out",),
            archived=True,
        ),
    )
    plans.create_matchup(session, deck, Matchup(hero=BRAVO))
    plans.acknowledge_pair(session, deck, RulePair.of(RULE_IDS[1], RULE_IDS[0]))
    repo.set_turn_order_default(session, deck, TurnOrder.FIRST)
    return deck


def test_copy_plan_copies_the_plan_with_new_rule_ids(
    session: Session, card_db: CardDatabase
) -> None:
    source = source_deck(session, card_db)
    target = make_deck(session, card_db, "Fork")
    copied = copy_plan(session, source, target)
    session.commit()

    assert (copied.role_tags, copied.opponent_tags) == (1, 2)
    assert (copied.rules, copied.matchups) == (4, 2)
    assert plans.load_tags(session, target) == plans.load_tags(session, source)
    assert plans.load_stat_tags(session, target) == ("finisher", "core")
    assert target.turn_order_default is TurnOrder.FIRST

    old = plans.list_rules(session, source)
    new = plans.list_rules(session, target)
    assert [r.id for r in old] == [RULE_IDS[0], RULE_IDS[2], RULE_IDS[1], RULE_IDS[3]]
    assert not {r.id for r in new} & {r.id for r in old}
    assert [r.replace(id=o.id) for r, o in zip(new, old, strict=True)] == list(old)
    by_old = {o.id: n.id for o, n in zip(old, new, strict=True)}

    kano = plans.get_matchup(session, target, PlanKey(KANO))
    assert kano == Matchup(
        hero=KANO,
        disabled_rule_ids=frozenset({by_old[RULE_IDS[1]], by_old[RULE_IDS[2]]}),
        turn_order=TurnOrder.FIRST,
        note="Race him.",
        fat_deck=True,
        archived=True,
    )
    assert plans.get_matchup(session, target, PlanKey(BRAVO)) == Matchup(hero=BRAVO)
    assert plans.load_pair_acks(session, target) == {
        RulePair.of(by_old[RULE_IDS[1]], by_old[RULE_IDS[0]])
    }


def test_copy_plan_leaves_the_source_and_other_state_alone(
    session: Session, card_db: CardDatabase
) -> None:
    source = source_deck(session, card_db)
    before = (
        plans.load_tags(session, source),
        plans.list_rules(session, source),
        plans.list_matchups(session, source),
        plans.load_pair_acks(session, source),
    )
    target = make_deck(session, card_db, "Fork")
    repo.set_link(session, source, "01ARZ3NDEKTSV4RRFFQ69G5FAV")
    copy_plan(session, source, target)
    assert (
        plans.load_tags(session, source),
        plans.list_rules(session, source),
        plans.list_matchups(session, source),
        plans.load_pair_acks(session, source),
    ) == before
    assert target.fabrary_link is None
    assert target.name == "Fork"


def test_copy_plan_archived_only_between_equal_formats(
    session: Session, card_db: CardDatabase
) -> None:
    source = source_deck(session, card_db, Format.CC)
    same = make_deck(session, card_db, "CC fork", Format.CC)
    other = make_deck(session, card_db, "LL fork", Format.LL)
    copy_plan(session, source, same)
    copy_plan(session, source, other)
    kept = plans.get_matchup(session, same, PlanKey(KANO))
    dropped = plans.get_matchup(session, other, PlanKey(KANO))
    assert kept is not None
    assert kept.archived
    assert dropped is not None
    assert not dropped.archived


def test_copy_plan_refusals(session: Session, card_db: CardDatabase) -> None:
    source = source_deck(session, card_db)
    with pytest.raises(ValueError, match="own plan"):
        copy_plan(session, source, source)
    target = make_deck(session, card_db, "Fork")
    plans.save_rule(session, target, general(RULE_IDS[0].replace("aa", "bb"), 0))
    with pytest.raises(ValueError, match="already has a plan"):
        copy_plan(session, source, target)
    assert plans.list_matchups(session, target) == []


def test_copy_plan_refuses_another_hero(
    session: Session, card_db: CardDatabase
) -> None:
    source = source_deck(session, card_db)
    other_hero = repo.create_deck(
        session,
        name="Other",
        deck_format=Format.CC,
        decklist=DeckList(KANO, card_db),
        card_db_version="v1",
    )
    with pytest.raises(ValueError, match="one hero"):
        copy_plan(session, source, other_hero)


def test_copy_variants(session: Session, card_db: CardDatabase) -> None:
    source = source_deck(session, card_db)
    plans.create_matchup(
        session,
        source,
        Matchup(
            hero=KANO,
            kind=PlanKind.CUSTOM,
            variant_name="Fatigue",
            disabled_rule_ids=frozenset({RULE_IDS[0]}),
        ),
    )
    target = make_deck(session, card_db, "Fork")
    copy_plan(session, source, target)
    assert [m.key for m in plans.list_matchups(session, target)] == [
        m.key for m in plans.list_matchups(session, source)
    ]
    copied = plans.get_matchup(
        session, target, PlanKey(KANO, PlanKind.CUSTOM, "Fatigue")
    )
    assert copied is not None
    (off,) = copied.disabled_rule_ids
    assert off in {r.id for r in plans.list_rules(session, target)}
    assert off != RULE_IDS[0]


def test_copy_plan_copies_target_matchups(
    session: Session, card_db: CardDatabase
) -> None:
    source = make_deck(session, card_db, "Source")
    target = CardKey("@class:wizard")
    rule = Rule(
        id=RULE_IDS[0],
        scope=HeroScope(hero=target),
        lines=(cut(SINGULARITY),),
        priority=0,
    )
    plans.save_rule(session, source, rule)
    plans.create_matchup(session, source, Matchup(hero=target, note="Block"))
    fork = make_deck(session, card_db, "Fork")
    copy_plan(session, source, fork)
    assert plans.list_matchups(session, fork) == [Matchup(hero=target, note="Block")]
    (copied,) = plans.list_hero_rules(session, fork, target)
    assert copied.lines == rule.lines


def test_copies_listed_heroes(session: Session, card_db: CardDatabase) -> None:
    source = make_deck(session, card_db, "Source")
    wizard = CardKey("@class:wizard")
    listed = general(RULE_IDS[0], 0).replace(
        condition=Condition(heroes=frozenset({KANO, wizard}))
    )
    plans.save_rule(session, source, listed)
    plans.create_matchup(
        session, source, Matchup(hero=KANO, disabled_rule_ids=frozenset({listed.id}))
    )
    fork = make_deck(session, card_db, "Fork")

    copy_plan(session, source, fork)

    (copied,) = plans.list_rules(session, fork)
    assert copied.condition == listed.condition
    assert copied.id != listed.id
    (matchup,) = plans.list_matchups(session, fork)
    assert matchup.disabled_rule_ids == frozenset({copied.id})
