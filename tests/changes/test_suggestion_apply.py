"""Tests for applying a previewed rule suggestion to a stored deck."""

import dataclasses
import datetime as dt
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.changes.suggestion_apply import (
    Decision,
    StaleSuggestionError,
    apply_suggestion,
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
)
from fab_sideboard_companion.engine.suggestion_plan import (
    deck_suggestions,
    plan_suggestion,
    preview,
)
from fab_sideboard_companion.engine.suggestions import MissingTag, SharedCardTag
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.resolution import load_inputs, resolve_all
from tests.factories import (
    FILLERS,
    SIDE_FILLERS,
    cc_legal_heroes,
    clean_card_db,
    clean_decklist,
    cut,
    put,
)

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.engine.suggestion_plan import Preview

TODAY = dt.date(2026, 12, 2)
BRAVO = CardKey("Bravo, Star of the Show")
DORI = CardKey("Dorinthea Ironsong")
GRAVY = CardKey("Gravy Bones, Shipwrecked Looter")
HEROES = (BRAVO, DORI, GRAVY)
CUT, IN = FILLERS[0], SIDE_FILLERS[0]
NEW_ID = "00000000-0000-4000-8000-00000000ffff"


@pytest.fixture
def db(card_db: CardDatabase) -> CardDatabase:
    return cc_legal_heroes(clean_card_db(card_db), *(h.name for h in HEROES))


def hero_rule(number: int, hero: CardKey, *lines: Line) -> Rule:
    return Rule(
        id=f"00000000-0000-4000-8000-{number:012d}",
        scope=HeroScope(hero=hero),
        lines=lines,
        priority=0,
    )


@pytest.fixture
def deck_id(session: Session, db: CardDatabase) -> int:
    deck = repo.create_deck(
        session,
        name="Test",
        deck_format=Format.CC,
        decklist=clean_decklist(db),
        card_db_version=db.version or "sample-1",
    )
    for number, hero in enumerate(HEROES, 1):
        plans.create_matchup(session, deck, Matchup(hero=hero))
        plans.save_rule(session, deck, hero_rule(number, hero, cut(CUT), put(IN)))
    session.commit()
    assert deck.id is not None
    return deck.id


def shown(session: Session, db: CardDatabase, deck_id: int) -> Preview:
    inputs = load_inputs(session, deck_id, db)
    (suggestion,) = (
        s for s in deck_suggestions(inputs, db) if isinstance(s, MissingTag)
    )
    plan = plan_suggestion(inputs, suggestion, db, rule_id=NEW_ID, tag_name="wide")
    return preview(inputs, plan, db, today=TODAY)


def double_bravo(session: Session, deck_id: int) -> None:
    """Make Bravo's swap two copies, so it is surplus to the suggested rule."""
    deck = repo.get_deck(session, deck_id)
    plans.save_rule(session, deck, hero_rule(1, BRAVO, cut(CUT, 2), put(IN, 2)))
    session.commit()


def decks(session: Session, db: CardDatabase, deck_id: int) -> dict[CardKey, object]:
    return {
        r.matchup.hero: r.resolved.config.match_deck
        for r in resolve_all(session, deck_id, db, today=TODAY)
    }


def test_apply_matches_preview(
    session: Session, db: CardDatabase, deck_id: int
) -> None:
    deck = repo.get_deck(session, deck_id)
    before = decks(session, db, deck_id)
    seen = shown(session, db, deck_id)
    apply_suggestion(session, deck_id, db, Decision(seen, frozenset()), today=TODAY)
    session.commit()
    assert decks(session, db, deck_id) == before
    rules = plans.list_rules(session, deck)
    assert NEW_ID in {r.id for r in rules}
    assert {r.lines for r in rules if r.hero is not None} == {(cut(CUT),)}
    tags = plans.load_tags(session, deck)
    assert all(tags.opponent_tags(h) == {"wide"} for h in HEROES)
    inputs = load_inputs(session, deck_id, db)
    assert seen.plan.suggestion not in deck_suggestions(inputs, db)


def test_stale_preview_writes_nothing(
    session: Session, db: CardDatabase, deck_id: int
) -> None:
    seen = shown(session, db, deck_id)
    double_bravo(session, deck_id)
    deck = repo.get_deck(session, deck_id)
    rules = plans.list_rules(session, deck)
    with pytest.raises(StaleSuggestionError):
        apply_suggestion(session, deck_id, db, Decision(seen), today=TODAY)
    assert plans.list_rules(session, deck) == rules
    assert plans.load_tags(session, deck).opponent == frozenset()


@pytest.mark.parametrize("gone", HEROES, ids=str)
def test_preview_of_a_deleted_matchup_writes_nothing(
    session: Session, db: CardDatabase, deck_id: int, gone: CardKey
) -> None:
    """A matchup deleted after the preview leaves no hero rule behind."""
    seen = shown(session, db, deck_id)
    deck = repo.get_deck(session, deck_id)
    plans.delete_matchup(session, deck, PlanKey(gone))
    session.commit()
    rules = plans.list_rules(session, deck)
    with pytest.raises(StaleSuggestionError):
        apply_suggestion(session, deck_id, db, Decision(seen), today=TODAY)
    assert plans.list_rules(session, deck) == rules


def test_kept_matchup_has_rule_switched_off(
    session: Session, db: CardDatabase, deck_id: int
) -> None:
    double_bravo(session, deck_id)
    deck = repo.get_deck(session, deck_id)
    seen = shown(session, db, deck_id)
    kept = frozenset(e.plan for e in seen.entries)
    assert kept == {PlanKey(BRAVO)}
    before = decks(session, db, deck_id)
    apply_suggestion(session, deck_id, db, Decision(seen, kept), today=TODAY)
    session.commit()
    after = decks(session, db, deck_id)
    assert {p: after[p.hero] for p in kept} == {p: before[p.hero] for p in kept}
    for hero in kept:
        matchup = plans.get_matchup(session, deck, hero)
        assert matchup is not None
        assert NEW_ID in matchup.disabled_rule_ids


def test_blocked_hero_keeps_rules_with_new_one_off(
    session: Session, db: CardDatabase, deck_id: int
) -> None:
    deck = repo.get_deck(session, deck_id)
    for number, delta in ((4, 1), (5, -1)):
        plans.save_rule(
            session, deck, hero_rule(number, DORI, put(IN) if delta > 0 else cut(IN))
        )
    session.commit()
    seen = shown(session, db, deck_id)
    assert seen.blocked == (PlanKey(DORI),)
    before = decks(session, db, deck_id)
    own = [r for r in plans.list_rules(session, deck) if r.hero == DORI]
    apply_suggestion(session, deck_id, db, Decision(seen), today=TODAY)
    session.commit()
    assert [r for r in plans.list_rules(session, deck) if r.hero == DORI] == own
    matchup = plans.get_matchup(session, deck, PlanKey(DORI))
    assert matchup is not None
    assert NEW_ID in matchup.disabled_rule_ids
    assert decks(session, db, deck_id)[DORI] == before[DORI]


def test_keep_outside_preview_refused(
    session: Session, db: CardDatabase, deck_id: int
) -> None:
    seen = shown(session, db, deck_id)
    decision = Decision(seen, frozenset({PlanKey(CardKey("Nobody"))}))
    with pytest.raises(ValueError, match="Not in the preview"):
        apply_suggestion(session, deck_id, db, decision, today=TODAY)


def test_split_shared_rule(session: Session, db: CardDatabase, deck_id: int) -> None:
    deck = repo.get_deck(session, deck_id)
    cut2, in2 = FILLERS[1], SIDE_FILLERS[1]
    shared = hero_rule(1, BRAVO, cut(CUT), cut(cut2), put(IN), put(in2))
    extra = hero_rule(5, BRAVO, cut(FILLERS[2]), put(IN), put(in2))
    plans.save_rule(session, deck, shared)
    plans.save_rule(session, deck, extra)
    plans.create_matchup(session, deck, Matchup(hero=BRAVO, kind=PlanKind.FIRST))
    plans.acknowledge_pair(session, deck, RulePair.of(shared.id, extra.id))
    tags = plans.load_tags(session, deck)
    plans.save_tags(session, deck, dataclasses.replace(tags, core=frozenset({CUT})))
    plain, first = PlanKey(BRAVO), PlanKey(BRAVO, PlanKind.FIRST)
    for result in resolve_all(session, deck_id, db, today=TODAY):
        if result.matchup.hero == BRAVO:
            prints = frozenset(f.fingerprint for f in result.open_flags)
            assert "resolve.core_cut_skipped" in {f.code for f in result.open_flags}
            plans.save_matchup(
                session,
                deck,
                result.matchup.replace(acknowledged_fingerprints=prints),
            )
    session.commit()
    seen = shown(session, db, deck_id)
    planned = {e.plan: e for e in seen.entries}
    keep = frozenset({first})
    apply_suggestion(session, deck_id, db, Decision(seen, keep), today=TODAY)
    session.commit()
    after = {r.matchup.key: r for r in resolve_all(session, deck_id, db, today=TODAY)}
    for plan, entry in planned.items():
        expected = entry.before if plan in keep else entry.after
        assert after[plan].resolved.config.match_deck == (
            expected.resolved.config.match_deck
        )
        assert [f.message for f in after[plan].open_flags] == [
            f.message for f in expected.open_flags
        ]
    rules = {r.id: r for r in plans.list_rules(session, deck)}
    assert rules[shared.id] == shared.replace(priority=rules[shared.id].priority)
    stored = {m.key: m for m in plans.list_matchups(session, deck)}
    assert stored[first].is_enabled(rules[shared.id])
    assert not stored[plain].is_enabled(rules[shared.id])
    copies = [
        r
        for r in plans.list_hero_rules(session, deck, BRAVO)
        if r.id not in {shared.id, extra.id}
    ]
    assert len(copies) == 2
    assert all(stored[plain].is_enabled(c) for c in copies)
    assert not any(stored[first].is_enabled(c) for c in copies)
    acks = plans.load_pair_acks(session, deck)
    assert RulePair.of(copies[0].id, copies[1].id) in acks
    assert "resolve.stacking" not in {f.code for f in after[plain].open_flags}


def test_kept_sibling_gets_the_rule_switched_off(
    session: Session, db: CardDatabase, deck_id: int
) -> None:
    deck = repo.get_deck(session, deck_id)
    off = frozenset({hero_rule(1, BRAVO, put(CUT)).id})
    plans.create_matchup(
        session,
        deck,
        Matchup(hero=BRAVO, kind=PlanKind.FIRST, disabled_rule_ids=off),
    )
    session.commit()
    seen = shown(session, db, deck_id)
    first = PlanKey(BRAVO, PlanKind.FIRST)
    (entry,) = (e for e in seen.entries if e.plan == first)
    assert (entry.in_pattern, entry.default_keep) == (False, True)
    apply_suggestion(
        session, deck_id, db, Decision(seen, frozenset({first})), today=TODAY
    )
    session.commit()
    stored = {m.key: m for m in plans.list_matchups(session, deck)}
    assert NEW_ID in stored[first].disabled_rule_ids
    assert NEW_ID not in stored[PlanKey(BRAVO)].disabled_rule_ids


@pytest.mark.parametrize("keep", [False, True])
def test_target_matchup_in_the_preview(
    session: Session, db: CardDatabase, deck_id: int, *, keep: bool
) -> None:
    """A suggested general rule reaching a tag matchup is accepted or kept."""
    deck = repo.get_deck(session, deck_id)
    target = CardKey("@tag:wide")
    plans.create_matchup(session, deck, Matchup(hero=target))
    session.commit()
    before = decks(session, db, deck_id)
    seen = shown(session, db, deck_id)
    assert PlanKey(target) in {e.plan for e in seen.entries}
    kept = frozenset({PlanKey(target)}) if keep else frozenset()
    apply_suggestion(session, deck_id, db, Decision(seen, kept), today=TODAY)
    session.commit()
    matchup = plans.get_matchup(session, deck, PlanKey(target))
    assert matchup is not None
    assert (NEW_ID in matchup.disabled_rule_ids) is keep
    assert (decks(session, db, deck_id)[target] == before[target]) is keep


SHARED_ID = "00000000-0000-4000-8000-00000000eeee"


def share_in(
    session: Session, deck_id: int, heroes: tuple[CardKey, ...], count: int = 1
) -> Rule:
    """Bring ``count`` ``IN`` in against ``heroes`` by one shared swap instead."""
    deck = repo.get_deck(session, deck_id)
    for number, hero in enumerate(HEROES, 1):
        if hero in heroes:
            plans.save_rule(session, deck, hero_rule(number, hero, cut(CUT)))
    shared = Rule(
        id=SHARED_ID,
        scope=GENERAL,
        condition=Condition(heroes=frozenset(heroes)),
        lines=(put(IN, count),),
        priority=0,
    )
    plans.add_rule_last(session, deck, shared)
    session.commit()
    return shared


def test_absorb_unlists_every_accepting_hero(
    session: Session, db: CardDatabase, deck_id: int
) -> None:
    share_in(session, deck_id, (BRAVO, DORI))
    before = decks(session, db, deck_id)
    seen = shown(session, db, deck_id)
    assert seen.plan.suggestion.heroes == HEROES
    rewrite = seen.plan.rewrite_of(PlanKey(DORI))
    assert rewrite is not None
    assert rewrite.unshared == (SHARED_ID,)

    apply_suggestion(session, deck_id, db, Decision(seen), today=TODAY)
    session.commit()

    deck = repo.get_deck(session, deck_id)
    assert SHARED_ID not in {r.id for r in plans.list_rules(session, deck)}
    assert decks(session, db, deck_id) == before


def test_absorb_keeps_a_kept_hero_listed(
    session: Session, db: CardDatabase, deck_id: int
) -> None:
    share_in(session, deck_id, (BRAVO,), 2)  # surplus: listed, starts on keep
    before = decks(session, db, deck_id)
    seen = shown(session, db, deck_id)
    bravo = PlanKey(BRAVO)
    (entry,) = [e for e in seen.entries if e.plan == bravo]
    assert entry.default_keep

    apply_suggestion(
        session, deck_id, db, Decision(seen, frozenset({bravo})), today=TODAY
    )
    session.commit()

    deck = repo.get_deck(session, deck_id)
    rules = {r.id: r for r in plans.list_rules(session, deck)}
    assert rules[SHARED_ID].condition == Condition(heroes=frozenset({BRAVO}))
    stored = plans.get_matchup(session, deck, bravo)
    assert stored is not None
    assert SHARED_ID not in stored.disabled_rule_ids
    assert NEW_ID in stored.disabled_rule_ids
    assert decks(session, db, deck_id) == before


def test_absorb_switches_off_a_swap_a_hero_line_overrode(
    session: Session, db: CardDatabase, deck_id: int
) -> None:
    """The hero lines of the card go on accepting, so the swap they kept skipped must too."""
    deck = repo.get_deck(session, deck_id)
    overridden = Rule(
        id=SHARED_ID,
        scope=GENERAL,
        condition=Condition(heroes=frozenset(HEROES)),
        lines=(put(IN, 2),),
        priority=0,
    )
    plans.add_rule_last(session, deck, overridden)
    session.commit()
    before = decks(session, db, deck_id)
    seen = shown(session, db, deck_id)

    apply_suggestion(session, deck_id, db, Decision(seen), today=TODAY)
    session.commit()

    assert SHARED_ID not in {r.id for r in plans.list_rules(session, deck)}
    assert decks(session, db, deck_id) == before


AURORA = CardKey("Aurora, Shooting Star")
"""A hero without a plan: it stays listed (owner decision)."""
CUT_ID = "00000000-0000-4000-8000-00000000dddd"


@pytest.mark.parametrize("kept", ["cut", "in"])
def test_absorb_two_shared_swaps(
    session: Session, db: CardDatabase, deck_id: int, kept: str
) -> None:
    deck = repo.get_deck(session, deck_id)
    for number in range(1, len(HEROES) + 1):
        plans.delete_rule(session, deck, f"00000000-0000-4000-8000-{number:012d}")
    tags = (
        plans.load_tags(session, deck)
        .add_role_tag(CUT, "slow")
        .add_role_tag(IN, "fast")
    )
    for hero in HEROES:
        tags = tags.add_opponent_tag(hero, "aggro")
    plans.save_tags(session, deck, tags)
    for rule_id, line, extra in (
        (CUT_ID, cut(CUT), kept == "cut"),
        (SHARED_ID, put(IN), kept == "in"),
    ):
        heroes = frozenset({*HEROES, AURORA} if extra else HEROES)
        shared = Rule(
            id=rule_id,
            scope=GENERAL,
            condition=Condition(heroes=heroes),
            lines=(line,),
            priority=0,
        )
        plans.add_rule_last(session, deck, shared)
    session.commit()
    inputs = load_inputs(session, deck_id, db)
    (suggestion,) = (
        s
        for s in deck_suggestions(inputs, db)
        if isinstance(s, SharedCardTag) and s.cut_tag == "slow"
    )
    plan = plan_suggestion(inputs, suggestion, db, rule_id=NEW_ID)
    seen = preview(inputs, plan, db, today=TODAY)

    apply_suggestion(session, deck_id, db, Decision(seen), today=TODAY)
    session.commit()

    rules = {r.id: r for r in plans.list_rules(session, deck)}
    left = CUT_ID if kept == "cut" else SHARED_ID
    gone = SHARED_ID if kept == "cut" else CUT_ID
    assert gone not in rules
    assert rules[left].condition == Condition(heroes=frozenset({AURORA}))
    assert all(
        m.disabled_rule_ids <= {NEW_ID} for m in plans.list_matchups(session, deck)
    )
