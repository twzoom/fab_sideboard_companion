"""Tests for applying a previewed rule suggestion to a stored deck (#38)."""

import datetime as dt
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.changes.suggestion_apply import (
    Decision,
    StaleSuggestionError,
    apply_suggestion,
)
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.rules import (
    AddCut,
    ConcreteSwap,
    HeroScope,
    Rule,
)
from fab_sideboard_companion.engine.suggestion_plan import (
    deck_suggestions,
    plan_suggestion,
    preview,
)
from fab_sideboard_companion.engine.suggestions import MissingTag
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.resolution import load_inputs, resolve_all
from tests.factories import (
    FILLERS,
    SIDE_FILLERS,
    cc_legal_heroes,
    clean_card_db,
    clean_decklist,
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


def hero_rule(number: int, hero: CardKey, *actions: object) -> Rule:
    return Rule(
        id=f"00000000-0000-4000-8000-{number:012d}",
        scope=HeroScope(hero=hero),
        actions=actions,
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
        swap = ConcreteSwap.of(outs={CUT: 1}, ins={IN: 1})
        plans.save_rule(session, deck, hero_rule(number, hero, swap))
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
    swap = ConcreteSwap.of(outs={CUT: 2}, ins={IN: 2})
    plans.save_rule(session, deck, hero_rule(1, BRAVO, swap))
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
    assert {r.actions[0] for r in rules if r.hero is not None} == {
        ConcreteSwap.of(outs={CUT: 1})
    }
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
            session, deck, hero_rule(number, DORI, AddCut(key=IN, delta=delta))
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
