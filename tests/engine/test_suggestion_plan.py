"""Tests for planning and previewing a rule suggestion."""

import dataclasses
import datetime as dt
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import FlagLevel, Format, PlanKind
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    Condition,
    HeroScope,
    Line,
    Rule,
)
from fab_sideboard_companion.domain.tag_formula import TagFormula
from fab_sideboard_companion.domain.tags import GO_FIRST, DeckTags
from fab_sideboard_companion.engine.deck_resolution import (
    DeckInputs,
    resolve_deck_matchup,
)
from fab_sideboard_companion.engine.suggestion_plan import (
    deck_card_tags,
    deck_suggestions,
    matchup_with,
    plan_suggestion,
    preview,
)
from fab_sideboard_companion.engine.suggestions import (
    MissingTag,
    RepeatedSwap,
    SharedCardTag,
    SharedOpponentTag,
)
from tests.factories import (
    FILLERS,
    SIDE_FILLERS,
    cc_legal_heroes,
    clean_card_db,
    clean_decklist,
    cut,
    deck_swap,
    put,
    tag_swap,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fab_sideboard_companion.engine.suggestions import Suggestion

TODAY = dt.date(2026, 12, 2)
BRAVO = CardKey("Bravo, Star of the Show")
DORI = CardKey("Dorinthea Ironsong")
GRAVY = CardKey("Gravy Bones, Shipwrecked Looter")
KAYO = CardKey("Kayo, Armed and Dangerous")
HEROES = (BRAVO, DORI, GRAVY, KAYO)
CUT, CUT2 = FILLERS[0], FILLERS[1]
IN, IN2 = SIDE_FILLERS[0], SIDE_FILLERS[1]
NEW_ID = "00000000-0000-4000-8000-00000000ffff"


@pytest.fixture
def db(card_db: CardDatabase) -> CardDatabase:
    return cc_legal_heroes(clean_card_db(card_db), *(h.name for h in HEROES))


def rule_id(number: int) -> str:
    return f"00000000-0000-4000-8000-{number:012d}"


def hero_rule(number: int, hero: CardKey, *lines: object) -> Rule:
    return Rule(
        id=rule_id(number),
        scope=HeroScope(hero=hero),
        lines=lines,
        priority=number,
    )


def swap(count: int = 1) -> tuple[Line, ...]:
    return deck_swap(outs={CUT: count}, ins={IN: count})


def general(number: int, tag: str, *lines: object) -> Rule:
    return Rule(
        id=rule_id(number),
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({tag})),
        lines=lines,
        priority=0,
    )


def inputs(
    db: CardDatabase,
    rules: Iterable[Rule],
    tags: DeckTags | None = None,
    heroes: Iterable[CardKey] = HEROES,
) -> DeckInputs:
    return DeckInputs(
        deck_id=1,
        name="Test",
        format=Format.CC,
        decklist=clean_decklist(db),
        loadout_choice=None,
        tags=tags or DeckTags(),
        rules=tuple(rules),
        matchups=tuple(Matchup(hero=h) for h in heroes),
        pair_acks=frozenset(),
    )


def tagged(tag: str, *heroes: CardKey) -> DeckTags:
    tags = DeckTags()
    for hero in heroes:
        tags = tags.add_opponent_tag(hero, tag)
    return tags


def only[S](found: Iterable[Suggestion], kind: type[S]) -> S:
    (one,) = (s for s in found if isinstance(s, kind))
    return one


def missing_case(db: CardDatabase) -> DeckInputs:
    """Three heroes bring ``IN``; ``KAYO`` is "wide", which adds ``IN2``."""
    rules = [hero_rule(n, h, *swap()) for n, h in enumerate((BRAVO, DORI, GRAVY), 1)]
    rules.append(general(9, "wide", put(IN2)))
    return inputs(db, rules, tagged("wide", KAYO))


def test_preview_includes_untouched_matchups(db: CardDatabase) -> None:
    deck = missing_case(db)
    suggestion = only(deck_suggestions(deck, db), MissingTag)
    plan = plan_suggestion(deck, suggestion, db, rule_id=NEW_ID, tag_name="wide")
    found = preview(deck, plan, db, today=TODAY)
    entries = {e.plan.hero: e for e in found.entries}
    outside = entries[KAYO]  # not in the pattern, reached by the new rule
    assert not outside.in_pattern
    assert outside.after.resolved.config.match_deck[IN] == 1
    # A pattern hero is reached by the old rule of the existing tag.
    assert entries[BRAVO].in_pattern
    assert entries[BRAVO].after.resolved.config.match_deck[IN2] == 1
    assert not entries[BRAVO].default_keep


def test_reject_disables_rule_there(db: CardDatabase) -> None:
    deck = missing_case(db)
    suggestion = only(deck_suggestions(deck, db), MissingTag)
    plan = plan_suggestion(deck, suggestion, db, rule_id=NEW_ID, tag_name="new")
    for matchup in deck.matchups:
        before = resolve_deck_matchup(deck, matchup, db, today=TODAY)
        new_deck, kept = matchup_with(deck, plan, matchup, db, keep=True)
        assert NEW_ID in kept.disabled_rule_ids
        assert new_deck.rules == (*deck.rules, plan.rule)
        after = resolve_deck_matchup(new_deck, kept, db, today=TODAY)
        assert after.resolved.config == before.resolved.config


def test_keep_disables_newly_matching_rules(db: CardDatabase) -> None:
    deck = missing_case(db)
    suggestion = only(deck_suggestions(deck, db), MissingTag)
    plan = plan_suggestion(deck, suggestion, db, rule_id=NEW_ID, tag_name="wide")
    bravo, kayo = (m for m in deck.matchups if m.hero in {BRAVO, KAYO})
    _, kept = matchup_with(deck, plan, bravo, db, keep=True)
    assert kept.disabled_rule_ids == {NEW_ID, rule_id(9)}
    _, other = matchup_with(deck, plan, kayo, db, keep=True)
    assert other.disabled_rule_ids == {NEW_ID}  # it already had the old rule


def test_accept_replaces_covered_swaps(db: CardDatabase) -> None:
    rules = [
        hero_rule(1, BRAVO, *swap()),
        hero_rule(2, DORI, put(IN)),
        hero_rule(3, DORI, cut(CUT)),
    ]
    deck = inputs(db, rules, tagged("arc", BRAVO, DORI), (BRAVO, DORI))
    suggestion = only(deck_suggestions(deck, db), SharedOpponentTag)
    plan = plan_suggestion(deck, suggestion, db, rule_id=NEW_ID)
    bravo, dori = plan.rewrites
    assert bravo.changed == (rules[0].replace(lines=(*deck_swap(outs={CUT: 1}),)),)
    assert bravo.deleted == ()
    assert dori.changed == ()
    assert dori.deleted == (rule_id(2),)
    found = preview(deck, plan, db, today=TODAY)
    assert found.entries == ()
    assert found.unchanged == (PlanKey(BRAVO), PlanKey(DORI))


def test_surplus_hero_defaults_to_keep(db: CardDatabase) -> None:
    rules = [
        hero_rule(1, BRAVO, *swap()),
        hero_rule(2, DORI, *swap(2)),
    ]
    deck = inputs(db, rules, tagged("arc", BRAVO, DORI), (BRAVO, DORI))
    suggestion = only(deck_suggestions(deck, db), SharedOpponentTag)
    plan = plan_suggestion(deck, suggestion, db, rule_id=NEW_ID)
    (entry,) = preview(deck, plan, db, today=TODAY).entries
    assert entry.plan.hero == DORI
    assert entry.default_keep
    assert entry.after.resolved.config.match_deck_count == 59
    assert any(f.level is FlagLevel.ERROR for f in entry.after.open_flags)


@pytest.mark.parametrize(
    "extra",
    [(cut(IN),), tag_swap("x", "y", 1)],
    ids=["leftover add/cut", "hero tag swap"],
)
def test_hero_still_protecting_card_is_not_rewritten(
    db: CardDatabase, extra: tuple[Line, ...]
) -> None:
    rules = [
        hero_rule(1, BRAVO, *deck_swap(ins={IN: 2})),
        hero_rule(2, DORI, *deck_swap(ins={IN: 2})),
        hero_rule(3, DORI, *extra),
    ]
    tags = tagged("arc", BRAVO, DORI).add_role_tag(IN, "y").add_role_tag(CUT2, "x")
    deck = inputs(db, rules, tags, (BRAVO, DORI))
    suggestion = only(deck_suggestions(deck, db), SharedOpponentTag)
    plan = plan_suggestion(deck, suggestion, db, rule_id=NEW_ID)
    found = preview(deck, plan, db, today=TODAY)
    assert found.blocked == (PlanKey(DORI),)
    assert DORI not in {e.plan.hero for e in found.entries}
    rewrite = plan.rewrites[1]
    assert (rewrite.changed, rewrite.deleted) == ((), ())


@pytest.mark.parametrize(
    "extra",
    [
        (tag_swap("x", "anti", 1),),
        (tag_swap("slow", "other", 1),),
        ((put(IN),), (cut(IN),)),
    ],
    ids=["add side protected", "cut side protected", "leftover add/cut"],
)
def test_tag_rule_never_rewrites_a_protecting_hero(
    db: CardDatabase, extra: tuple[tuple[Line, ...], ...]
) -> None:
    rules = [hero_rule(n, h, *swap()) for n, h in enumerate((BRAVO, DORI), 1)]
    rules.extend(hero_rule(n, DORI, *a) for n, a in enumerate(extra, 3))
    tags = (
        tagged("arc", BRAVO, DORI)
        .add_role_tag(CUT, "slow")
        .add_role_tag(IN, "anti")
        .add_role_tag(CUT2, "x")
        .add_role_tag(IN2, "other")
    )
    deck = inputs(db, rules, tags, (BRAVO, DORI))
    suggestion = next(
        s
        for s in deck_suggestions(deck, db)
        if isinstance(s, SharedCardTag) and (s.cut_tag, s.add_tag) == ("slow", "anti")
    )
    plan = plan_suggestion(deck, suggestion, db, rule_id=NEW_ID)
    found = preview(deck, plan, db, today=TODAY)
    assert found.blocked == (PlanKey(DORI),)
    rewrite = plan.rewrites[1]
    assert (rewrite.changed, rewrite.deleted) == ((), ())


def test_shared_card_tag_replaces_swaps(db: CardDatabase) -> None:
    rules = [hero_rule(n, h, *swap()) for n, h in enumerate((BRAVO, DORI), 1)]
    tags = tagged("arc", BRAVO, DORI).add_role_tag(CUT, "slow").add_role_tag(IN, "anti")
    deck = inputs(db, rules, tags, (BRAVO, DORI))
    suggestion = next(
        s
        for s in deck_suggestions(deck, db)
        if isinstance(s, SharedCardTag) and (s.cut_tag, s.add_tag) == ("slow", "anti")
    )
    plan = plan_suggestion(deck, suggestion, db, rule_id=NEW_ID)
    assert [r.deleted for r in plan.rewrites] == [(rule_id(1),), (rule_id(2),)]
    assert preview(deck, plan, db, today=TODAY).unchanged == (
        PlanKey(BRAVO),
        PlanKey(DORI),
    )


def test_card_roles_make_no_suggestions(db: CardDatabase) -> None:
    """The tags offered leave them out; a combined tag on one still counts."""
    text = "This can't be defended."
    cards = {card.key: card for card in db}
    cards[IN] = cards[IN].model_copy(update={"text": text})
    db = CardDatabase(cards, version=db.version)
    formula = TagFormula(op="all", parts=("card-role:evasive-damage",))
    deck = inputs(db, (), DeckTags().set_combined("Sneaky", formula))
    tags = deck_card_tags(deck, db)
    assert "Sneaky" in tags[IN]
    assert "Sneaky" not in tags[CUT]
    assert not {t for found in tags.values() for t in found if "card-role:" in t}


@pytest.mark.parametrize("name", [None, "  ", GO_FIRST])
def test_blank_or_builtin_tag_name_refused(db: CardDatabase, name: str | None) -> None:
    deck = missing_case(db)
    suggestion = only(deck_suggestions(deck, db), MissingTag)
    with pytest.raises(ValueError, match=r"blank|built-in"):
        plan_suggestion(deck, suggestion, db, rule_id=NEW_ID, tag_name=name)


def test_sibling_without_the_swap_starts_on_keep(db: CardDatabase) -> None:
    deck = missing_case(db)
    sibling = Matchup(
        hero=BRAVO, kind=PlanKind.FIRST, disabled_rule_ids=frozenset({rule_id(1)})
    )
    deck = dataclasses.replace(deck, matchups=(*deck.matchups, sibling))
    suggestion = only(deck_suggestions(deck, db), MissingTag)
    plan = plan_suggestion(deck, suggestion, db, rule_id=NEW_ID, tag_name="wide")
    assert plan.rewrite_of(sibling.key) is None
    entries = {e.plan: e for e in preview(deck, plan, db, today=TODAY).entries}
    found = entries[sibling.key]
    assert (found.in_pattern, found.default_keep) == (False, True)
    _, kept = matchup_with(deck, plan, sibling, db, keep=True)
    assert NEW_ID in kept.disabled_rule_ids


def test_sibling_with_half_a_tag_swap_is_not_rewritten(db: CardDatabase) -> None:
    cut_only = hero_rule(7, BRAVO, cut(CUT))
    rules = [hero_rule(n, h, *swap()) for n, h in enumerate((BRAVO, DORI), 1)]
    off = frozenset({cut_only.id})
    sibling = Matchup(
        hero=BRAVO, kind=PlanKind.FIRST, disabled_rule_ids=frozenset({rule_id(1)})
    )
    tags = tagged("arc", BRAVO, DORI).add_role_tag(CUT, "slow").add_role_tag(IN, "anti")
    deck = inputs(db, [*rules, cut_only], tags, (BRAVO, DORI))
    plain, dori = deck.matchups
    plain = plain.replace(disabled_rule_ids=off)
    deck = dataclasses.replace(deck, matchups=(plain, dori, sibling))
    suggestion = next(
        s
        for s in deck_suggestions(deck, db)
        if isinstance(s, SharedCardTag) and (s.cut_tag, s.add_tag) == ("slow", "anti")
    )
    plan = plan_suggestion(deck, suggestion, db, rule_id=NEW_ID)
    assert plan.rewrite_of(sibling.key) is None
    entries = {e.plan: e for e in preview(deck, plan, db, today=TODAY).entries}
    found = entries[sibling.key]
    assert (found.in_pattern, found.default_keep) == (False, True)


def repeated(deck: DeckInputs, db: CardDatabase, card: CardKey) -> RepeatedSwap:
    return next(
        s
        for s in deck_suggestions(deck, db)
        if isinstance(s, RepeatedSwap) and s.card == card
    )


def test_repeated_swap_in_makes_one_shared_swap(db: CardDatabase) -> None:
    rules = [hero_rule(n, h, *swap()) for n, h in enumerate(HEROES[:3], 1)]
    deck = inputs(db, rules, heroes=HEROES)
    plan = plan_suggestion(deck, repeated(deck, db, IN), db, rule_id=NEW_ID)
    assert plan.rule.condition == Condition(heroes=frozenset(HEROES[:3]))
    assert plan.rule.lines == deck_swap(ins={IN: 1})
    assert [r.changed for r in plan.rewrites] == [
        (rules[n].replace(lines=deck_swap(outs={CUT: 1})),) for n in range(3)
    ]
    found = preview(deck, plan, db, today=TODAY)
    assert not [e for e in found.entries if e.default_keep]
    assert found.unchanged == tuple(PlanKey(h) for h in HEROES[:3])


def test_repeated_swap_cut_matching_count_is_not_surplus(db: CardDatabase) -> None:
    rules = [hero_rule(n, h, *swap()) for n, h in enumerate(HEROES[:3], 1)]
    deck = inputs(db, rules, heroes=HEROES)
    plan = plan_suggestion(deck, repeated(deck, db, CUT), db, rule_id=NEW_ID)
    assert plan.rule.lines == deck_swap(outs={CUT: 1})
    assert not any(r.surplus for r in plan.rewrites)
    assert [r.changed for r in plan.rewrites] == [
        (rules[n].replace(lines=deck_swap(ins={IN: 1})),) for n in range(3)
    ]
    assert not preview(deck, plan, db, today=TODAY).entries


def test_repeated_swap_leaves_out_a_hero_with_another_count(db: CardDatabase) -> None:
    rules = [hero_rule(1, BRAVO, *swap()), hero_rule(2, DORI, *swap())]
    rules += [hero_rule(3, GRAVY, *swap()), hero_rule(4, KAYO, *swap(2))]
    deck = inputs(db, rules, heroes=HEROES)
    plan = plan_suggestion(deck, repeated(deck, db, CUT), db, rule_id=NEW_ID)
    assert [r.surplus for r in plan.rewrites] == [False, False, False]
    assert plan.rewrite_of(PlanKey(KAYO)) is None
