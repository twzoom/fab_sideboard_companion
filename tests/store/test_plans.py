"""Tests for the sideboard plan repository (tags, rules, matchups, pair acks)."""

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
from sqlmodel import Session, select

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Choice, PlanKind, TurnOrder
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    MAX_PRIORITY,
    Condition,
    HeroScope,
    Rule,
    RulePair,
)
from fab_sideboard_companion.domain.tag_formula import TagFormula
from fab_sideboard_companion.domain.tags import CombinedTag, DeckTags, TagRanking
from fab_sideboard_companion.store import new_cards, pending, repo
from fab_sideboard_companion.store.db import (
    dispose_engines,
    get_engine,
    get_session,
    open_library,
)
from fab_sideboard_companion.store.models import (
    AckFingerprintRow,
    CombinedTagRow,
    CoreCardRow,
    DisabledRuleRow,
    ImportWarningRow,
    MatchupRow,
    OpponentTagRow,
    PairAckRow,
    RankingRow,
    RoleTagRow,
    RuleRow,
    StatTagRow,
)
from fab_sideboard_companion.store.plans import (
    DuplicateMatchupError,
    MatchupNotFoundError,
    RuleNotFoundError,
    acknowledge_pair,
    add_hero_rule,
    add_rule_last,
    create_matchup,
    delete_combined_tag,
    delete_matchup,
    delete_rule,
    get_matchup,
    list_matchups,
    list_rules,
    load_pair_acks,
    load_stat_tags,
    load_tags,
    rename_combined_tag,
    rename_opponent_tag,
    rename_variant,
    reorder_rules,
    rules_deleted_with,
    save_matchup,
    save_rule,
    save_stat_tags,
    save_tags,
    set_archived,
    withdraw_pair,
)
from fab_sideboard_companion.store.repo import delete_deck, get_deck
from tests.factories import cut, cut_tag, put, put_tag, tag_swap
from tests.store.plans_helpers import (
    BALL_LIGHTNING,
    BATTERY_PACK,
    KANO,
    RULE_A,
    SINGULARITY,
    deck_id,
    new_deck,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.store.models import Deck


BRAVO = CardKey("Bravo")


RULE_B = "01968a2e-4c1d-7a3b-9f00-0123456789ab"


RULE_C = "01968a2e-4c1d-7a3b-9f00-0123456789ac"


RULE_D = "01968a2e-4c1d-7a3b-9f00-0123456789ad"


PRINT_1 = "a" * 64


PRINT_2 = "b" * 64


def general_rule(rule_id: str = RULE_A, priority: int = 0) -> Rule:
    return Rule(
        id=rule_id,
        name="Vs aggro",
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"aggro"})),
        lines=(put(BALL_LIGHTNING),),
        priority=priority,
    )


def hero_rule(rule_id: str = RULE_B, priority: int = 0) -> Rule:
    return Rule(
        id=rule_id,
        scope=HeroScope(hero=KANO),
        lines=(cut(SINGULARITY),),
        priority=priority,
    )


def full_tags() -> DeckTags:
    return DeckTags(
        role=frozenset({(SINGULARITY, "finisher"), (BALL_LIGHTNING, "anti-aggro")}),
        core=frozenset({BATTERY_PACK}),
        opponent=frozenset({(KANO, "control"), (KANO, "arcane"), (BRAVO, "aggro")}),
        combined=frozenset(
            {CombinedTag("Closers", TagFormula(op="any", parts=("finisher", "cost:0")))}
        ),
        rankings=frozenset(
            {
                TagRanking("pitch:1", (SINGULARITY, BALL_LIGHTNING)),
                TagRanking("core", (BATTERY_PACK,)),
            }
        ),
    )


def full_matchup() -> Matchup:
    return Matchup(
        hero=KANO,
        disabled_rule_ids=frozenset({RULE_A}),
        turn_order=TurnOrder.FIRST,
        note="  Race him.\nNo blocks  ",
        fat_deck=True,
        acknowledged_fingerprints=frozenset({PRINT_1}),
        fabrary_name="Kano 2nd",
        import_warnings=("-2x Zeta: left out", "+1x Alpha: adds 0"),  # order kept
        archived=True,
    )


def saved_plan(session: Session, db: CardDatabase, name: str = "Dash") -> Deck:
    """Return a deck with tags, rules A (general) and B (Kano), a matchup and a pair."""
    deck = new_deck(session, db, name)
    save_tags(session, deck, full_tags())
    save_rule(session, deck, general_rule())
    save_rule(session, deck, hero_rule())
    create_matchup(session, deck, full_matchup())
    acknowledge_pair(session, deck, RulePair.of(RULE_B, RULE_A))
    return deck


def test_matchup_roundtrip(tmp_path: Path, card_db: CardDatabase) -> None:
    db_file = tmp_path / "library.db"
    open_library(db_file)
    with get_session(get_engine(db_file)) as session:
        saved_id = deck_id(saved_plan(session, card_db))
        session.commit()
    dispose_engines()

    with get_session(get_engine(db_file)) as session:
        deck = get_deck(session, saved_id)
        tags = load_tags(session, deck)
        assert tags == full_tags()
        assert tags.ranking("pitch:1").order == (SINGULARITY, BALL_LIGHTNING)
        assert list_rules(session, deck) == (general_rule(), hero_rule())
        assert get_matchup(session, deck, PlanKey(KANO)) == full_matchup()
        assert get_matchup(session, deck, PlanKey(BRAVO)) is None
        assert list_matchups(session, deck) == [full_matchup()]
        assert load_pair_acks(session, deck) == {RulePair.of(RULE_A, RULE_B)}
    dispose_engines()


def test_nothing_is_committed(session: Session, card_db: CardDatabase) -> None:
    saved_plan(session, card_db)
    session.rollback()
    for table in (
        RoleTagRow,
        CoreCardRow,
        RankingRow,
        OpponentTagRow,
        RuleRow,
        MatchupRow,
        DisabledRuleRow,
        AckFingerprintRow,
        ImportWarningRow,
        PairAckRow,
    ):
        assert session.exec(select(table)).all() == []


def test_delete_rule_drops_it_everywhere(
    session: Session, card_db: CardDatabase
) -> None:
    deck = saved_plan(session, card_db)
    save_rule(session, deck, general_rule(RULE_C, priority=5))
    bravo = Matchup(hero=BRAVO, disabled_rule_ids=frozenset({RULE_A, RULE_C}))
    create_matchup(session, deck, bravo)
    acknowledge_pair(session, deck, RulePair.of(RULE_A, RULE_C))
    acknowledge_pair(session, deck, RulePair.of(RULE_B, RULE_C))
    session.commit()

    delete_rule(session, deck, RULE_A)
    session.commit()
    assert [r.id for r in list_rules(session, deck)] == [RULE_B, RULE_C]
    kano = get_matchup(session, deck, PlanKey(KANO))
    assert kano is not None
    assert kano.disabled_rule_ids == frozenset()
    assert kano.acknowledged_fingerprints == {PRINT_1}
    assert get_matchup(session, deck, PlanKey(BRAVO)) == bravo.replace(
        disabled_rule_ids=frozenset({RULE_C})
    )
    assert load_pair_acks(session, deck) == {RulePair.of(RULE_B, RULE_C)}
    with pytest.raises(RuleNotFoundError):
        delete_rule(session, deck, RULE_A)


def test_delete_rule_of_another_deck_raises(
    session: Session, card_db: CardDatabase
) -> None:
    saved_plan(session, card_db)
    other = new_deck(session, card_db, "Other")
    with pytest.raises(RuleNotFoundError):
        delete_rule(session, other, RULE_A)


def test_duplicate_matchup_for_hero_raises(
    session: Session, card_db: CardDatabase
) -> None:
    deck = saved_plan(session, card_db)
    with pytest.raises(DuplicateMatchupError, match="Kano"):
        create_matchup(session, deck, Matchup(hero=KANO))
    assert get_matchup(session, deck, PlanKey(KANO)) == full_matchup()
    other = new_deck(session, card_db, "Other")
    create_matchup(session, other, Matchup(hero=KANO))  # one per hero per deck
    assert list_matchups(session, other) == [Matchup(hero=KANO)]


def test_disabled_rule_of_another_deck_raises(
    session: Session, card_db: CardDatabase
) -> None:
    saved_plan(session, card_db)
    other = new_deck(session, card_db, "Other")
    foreign = Matchup(hero=BRAVO, disabled_rule_ids=frozenset({RULE_A}))
    with pytest.raises(ValueError, match="not rules of deck"):
        create_matchup(session, other, foreign)
    create_matchup(session, other, Matchup(hero=BRAVO))
    with pytest.raises(ValueError, match="not rules of deck"):
        save_matchup(session, other, foreign)
    assert get_matchup(session, other, PlanKey(BRAVO)) == Matchup(hero=BRAVO)


def test_pair_with_rule_of_another_deck_raises(
    session: Session, card_db: CardDatabase
) -> None:
    saved_plan(session, card_db)
    other = new_deck(session, card_db, "Other")
    save_rule(session, other, general_rule(RULE_C))
    with pytest.raises(ValueError, match="not rules of deck"):
        acknowledge_pair(session, other, RulePair.of(RULE_A, RULE_C))
    assert load_pair_acks(session, other) == frozenset()


def test_save_rule_of_another_deck_raises(
    session: Session, card_db: CardDatabase
) -> None:
    deck = saved_plan(session, card_db)
    other = new_deck(session, card_db, "Other")
    with pytest.raises(ValueError, match="another deck"):
        save_rule(session, other, general_rule(priority=9))
    assert list_rules(session, deck) == (general_rule(), hero_rule())
    assert list_rules(session, other) == ()


def test_list_matchups_keeps_each_matchups_own_sets(
    session: Session, card_db: CardDatabase
) -> None:
    deck = saved_plan(session, card_db)
    other = Matchup(
        hero=CardKey("Bravo, Star of the Show"),
        disabled_rule_ids=frozenset({RULE_B}),
        import_warnings=("only here",),
    )
    empty = Matchup(hero=CardKey("Dorinthea Ironsong"))
    create_matchup(session, deck, other)
    create_matchup(session, deck, empty)
    create_matchup(session, new_deck(session, card_db, "Other"), Matchup(hero=KANO))
    assert list_matchups(session, deck) == [other, empty, full_matchup()]


def test_list_rules_in_priority_order(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db)
    save_rule(session, deck, general_rule(RULE_C, priority=-3))
    save_rule(session, deck, hero_rule(RULE_A, priority=7))
    save_rule(session, deck, general_rule(RULE_B, priority=-3))
    assert [r.id for r in list_rules(session, deck)] == [RULE_B, RULE_C, RULE_A]


def test_edit_rule_keeps_disabled_and_pairs(
    session: Session, card_db: CardDatabase
) -> None:
    deck = saved_plan(session, card_db)
    session.commit()
    edited = general_rule().replace(name="Renamed", priority=4)
    save_rule(session, deck, edited)
    session.commit()
    assert list_rules(session, deck) == (hero_rule(), edited)
    assert get_matchup(session, deck, PlanKey(KANO)) == full_matchup()
    assert load_pair_acks(session, deck) == {RulePair.of(RULE_A, RULE_B)}


def test_save_tags_replaces_previous(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db)
    save_tags(session, deck, full_tags())
    save_tags(session, deck, full_tags())  # the same rows again
    assert load_tags(session, deck) == full_tags()

    moved = full_tags().move("pitch:1", BALL_LIGHTNING, 0)
    save_tags(session, deck, moved)
    session.commit()
    assert load_tags(session, deck).ranking("pitch:1").order == (
        BALL_LIGHTNING,
        SINGULARITY,
    )

    smaller = DeckTags(role=frozenset({(SINGULARITY, "finisher")}))
    save_tags(session, deck, smaller)
    session.commit()
    assert load_tags(session, deck) == smaller
    save_tags(session, deck, DeckTags())
    assert load_tags(session, deck) == DeckTags()


def test_a_stored_name_clash_still_loads(
    session: Session, card_db: CardDatabase
) -> None:
    """An app version without combined tags can give a role tag the same name."""
    deck = new_deck(session, card_db)
    save_tags(session, deck, full_tags())
    key = BATTERY_PACK
    session.add(
        RoleTagRow(
            deck_id=deck_id(deck), name=key.name, pitch=key.pitch.value, tag="Closers"
        )
    )
    session.commit()
    tags = load_tags(session, deck)
    assert "Closers" in tags.tags_for(key, frozenset())
    assert "Closers" in tags.tags_for(SINGULARITY, frozenset())
    save_tags(session, deck, tags.remove_role_tag(key, "Closers"))
    assert load_tags(session, deck) == full_tags()


def combined_deck(session: Session, db: CardDatabase) -> tuple[Deck, DeckTags]:
    """Return a deck whose combined tag Closers a formula and a rule use."""
    deck = new_deck(session, db)
    tags = (
        full_tags()
        .set_combined("Late", TagFormula(op="all", parts=("Closers", "cost:3")))
        .sync_rankings(
            {SINGULARITY: frozenset(), BALL_LIGHTNING: frozenset({"cost:0"})}
        )
        .move("Closers", SINGULARITY, 0)
    )
    save_tags(session, deck, tags)
    save_stat_tags(session, deck, ["core", "Closers", "finisher"])
    lines = (cut_tag("Closers", 2, concentrate=True), put_tag("Closers"))
    save_rule(session, deck, general_rule().replace(lines=lines))
    save_rule(session, deck, hero_rule())
    session.commit()
    return deck, tags


def test_rename_combined_tag_follows_everywhere(
    session: Session, card_db: CardDatabase
) -> None:
    deck, tags = combined_deck(session, card_db)
    renamed = rename_combined_tag(session, deck, tags, "Closers", " Enders ")
    session.commit()
    assert load_tags(session, deck) == renamed
    assert renamed.combined_names == {"Enders", "Late"}
    assert renamed.combined_tag("Late").formula.names() == {"Enders", "cost:3"}
    assert renamed.ranking("Enders").order == (SINGULARITY, BALL_LIGHTNING)
    assert load_stat_tags(session, deck) == ("core", "Enders", "finisher")
    lines = {rule.id: rule.lines for rule in list_rules(session, deck)}
    assert lines[RULE_A] == (
        cut_tag("Enders", 2, concentrate=True),
        put_tag("Enders"),
    )
    assert lines[RULE_B] == hero_rule().lines


def test_rename_combined_tag_refused_writes_nothing(
    session: Session, card_db: CardDatabase
) -> None:
    deck, tags = combined_deck(session, card_db)
    # A rule still names a role tag that no card has any more.
    save_rule(session, deck, general_rule(RULE_C).replace(lines=(put_tag("gone"),)))
    before = list_rules(session, deck)
    for new, match in (
        ("gone", r"'gone' is still used by 1 rule \(Vs aggro\)"),
        ("finisher", "already in use"),
    ):
        with pytest.raises(ValueError, match=match):
            rename_combined_tag(session, deck, tags, "Closers", new)
    assert load_tags(session, deck) == tags
    assert list_rules(session, deck) == before
    assert load_stat_tags(session, deck) == ("core", "Closers", "finisher")


def test_delete_combined_tag_in_use_is_refused(
    session: Session, card_db: CardDatabase
) -> None:
    deck, tags = combined_deck(session, card_db)
    with pytest.raises(ValueError, match="'Closers' is used by the formula of Late"):
        delete_combined_tag(session, deck, tags, "Closers")
    delete_combined_tag(session, deck, tags, "Late")
    tags = load_tags(session, deck)
    save_rule(session, deck, general_rule(RULE_C).replace(lines=(put_tag("Closers"),)))
    with pytest.raises(ValueError, match=r"is used by 2 rules \(Vs aggro\)"):
        delete_combined_tag(session, deck, tags, "Closers")
    assert load_tags(session, deck) == tags


def test_deleted_combined_tag_leaves_stats(
    session: Session, card_db: CardDatabase
) -> None:
    deck, tags = combined_deck(session, card_db)
    delete_combined_tag(session, deck, tags, "Late")
    delete_rule(session, deck, RULE_A)
    delete_combined_tag(session, deck, load_tags(session, deck), "Closers")
    session.commit()
    left = load_tags(session, deck)
    assert left.combined == frozenset()
    assert left.ranking("Closers").order == ()
    assert load_stat_tags(session, deck) == ("core", "finisher")


def test_save_tags_rejects_empty_ranking(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    save_tags(session, deck, full_tags())
    bad = DeckTags(rankings=frozenset({TagRanking("pitch:1")}))
    with pytest.raises(ValueError, match="empty ranking"):
        save_tags(session, deck, bad)
    assert load_tags(session, deck) == full_tags()


def test_matchup_note_round_trips(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db, "Dash")
    matchup = Matchup(hero=KANO, note="  Race him.\n\n No blocks\r\n\t")
    create_matchup(session, deck, matchup)
    session.commit()
    session.expire_all()
    assert get_matchup(session, deck, PlanKey(KANO)) == matchup


def test_save_matchup_replaces_sets(session: Session, card_db: CardDatabase) -> None:
    deck = saved_plan(session, card_db)
    session.commit()
    save_matchup(session, deck, full_matchup())  # the same sets again
    assert get_matchup(session, deck, PlanKey(KANO)) == full_matchup()

    changed = full_matchup().replace(
        disabled_rule_ids=frozenset({RULE_B}),
        acknowledged_fingerprints=frozenset({PRINT_1, PRINT_2}),
        turn_order=None,
        note="",
        fat_deck=False,
        fabrary_name=None,
        import_warnings=("only one",),
    )
    save_matchup(session, deck, changed)
    session.commit()
    assert get_matchup(session, deck, PlanKey(KANO)) == changed
    with pytest.raises(MatchupNotFoundError):
        save_matchup(session, deck, Matchup(hero=BRAVO))


def test_delete_matchup(session: Session, card_db: CardDatabase) -> None:
    deck = saved_plan(session, card_db)
    delete_matchup(session, deck, PlanKey(KANO))
    assert list_matchups(session, deck) == []
    assert session.exec(select(DisabledRuleRow)).all() == []
    assert session.exec(select(AckFingerprintRow)).all() == []
    assert session.exec(select(ImportWarningRow)).all() == []
    # The hero's rules go with its last plan; the general one stays.
    assert [r.hero for r in list_rules(session, deck)] == [None]
    with pytest.raises(MatchupNotFoundError):
        delete_matchup(session, deck, PlanKey(KANO))


def test_pair_acks_are_idempotent_and_withdrawn(
    session: Session, card_db: CardDatabase
) -> None:
    deck = saved_plan(session, card_db)
    acknowledge_pair(session, deck, RulePair.of(RULE_A, RULE_B))
    assert len(session.exec(select(PairAckRow)).all()) == 1
    withdraw_pair(session, deck, RulePair.of(RULE_B, RULE_A))
    assert load_pair_acks(session, deck) == frozenset()
    withdraw_pair(session, deck, RulePair.of(RULE_B, RULE_A))  # no-op
    assert len(list_rules(session, deck)) == 2


def test_delete_deck_removes_plans(session: Session, card_db: CardDatabase) -> None:
    gone = saved_plan(session, card_db, "Gone")
    keep = saved_plan_with_other_ids(session, card_db)
    session.commit()
    delete_deck(session, gone)
    session.commit()
    keep_id = deck_id(keep)
    for table in (
        RoleTagRow,
        CombinedTagRow,
        CoreCardRow,
        RankingRow,
        OpponentTagRow,
        RuleRow,
    ):
        assert {row.deck_id for row in session.exec(select(table))} == {keep_id}
    matchups = session.exec(select(MatchupRow)).all()
    assert {m.deck_id for m in matchups} == {keep_id}
    matchup_ids = {m.id for m in matchups}
    for child in (DisabledRuleRow, AckFingerprintRow):
        assert {row.matchup_id for row in session.exec(select(child))} == matchup_ids
    assert {row.deck_id for row in session.exec(select(PairAckRow))} == {keep_id}


def saved_plan_with_other_ids(session: Session, db: CardDatabase) -> Deck:
    """Return a second deck with every kind of plan row (rule ids are global)."""
    deck = new_deck(session, db, "Keep")
    save_tags(session, deck, full_tags())
    save_rule(session, deck, general_rule(RULE_C))
    save_rule(session, deck, hero_rule("01968a2e-4c1d-7a3b-9f00-0123456789ad"))
    create_matchup(
        session, deck, full_matchup().replace(disabled_rule_ids=frozenset({RULE_C}))
    )
    pair = RulePair.of(RULE_C, "01968a2e-4c1d-7a3b-9f00-0123456789ad")
    acknowledge_pair(session, deck, pair)
    return deck


def test_bad_stored_rule_raises_on_load(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    save_rule(session, deck, general_rule())
    row = session.get(RuleRow, RULE_A)
    assert row is not None
    row.rule_json = general_rule(RULE_B).to_json()
    session.add(row)
    session.flush()
    with pytest.raises(ValueError, match="holds the JSON of rule"):
        list_rules(session, deck)
    row.rule_json = "{}"
    session.add(row)
    session.flush()
    with pytest.raises(ValueError, match="validation error"):
        list_rules(session, deck)


def test_deck_from_another_session_raises(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    with (
        Session(session.get_bind()) as other,
        pytest.raises(ValueError, match="session"),
    ):
        load_tags(other, deck)


def _w_bravo_matchup(session: Session, deck: Deck) -> None:
    create_matchup(session, deck, Matchup(hero=BRAVO))


def _w_save_matchup(session: Session, deck: Deck) -> None:
    save_matchup(session, deck, Matchup(hero=KANO, note="new"))


@pytest.mark.parametrize(
    "writer",
    [
        lambda s, d: save_tags(s, d, DeckTags()),
        lambda s, d: save_rule(s, d, general_rule(priority=5)),
        lambda s, d: delete_rule(s, d, RULE_B),
        _w_bravo_matchup,
        _w_save_matchup,
        lambda s, d: delete_matchup(s, d, PlanKey(KANO)),
        lambda s, d: withdraw_pair(s, d, RulePair.of(RULE_B, RULE_A)),
    ],
    ids=[
        "save_tags",
        "save_rule",
        "delete_rule",
        "create_matchup",
        "save_matchup",
        "delete_matchup",
        "withdraw_pair",
    ],
)
def test_plan_writers_stamp_modified_at(
    session: Session,
    card_db: CardDatabase,
    monkeypatch: pytest.MonkeyPatch,
    writer: Callable[[Session, Deck], None],
) -> None:
    deck = saved_plan(session, card_db)
    later = datetime(2033, 1, 1, tzinfo=UTC)
    monkeypatch.setattr(repo, "_now", lambda: later)
    assert deck.modified_at != later
    writer(session, deck)
    assert deck.modified_at == later


def test_acknowledge_pair_stamps_only_when_it_acts(
    session: Session, card_db: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    deck = saved_plan(session, card_db)
    pair = RulePair.of(RULE_B, RULE_A)
    stamp = deck.modified_at
    later = datetime(2033, 1, 1, tzinfo=UTC)
    monkeypatch.setattr(repo, "_now", lambda: later)
    acknowledge_pair(session, deck, pair)  # already acknowledged: no-op
    assert deck.modified_at == stamp
    withdraw_pair(session, deck, pair)
    assert deck.modified_at == later
    deck.modified_at = stamp
    withdraw_pair(session, deck, pair)  # nothing to withdraw: no-op
    assert deck.modified_at == stamp
    acknowledge_pair(session, deck, pair)
    assert deck.modified_at == later


def swap_rule(rule_id: str, cut: str, add: str, tag: str, priority: int = 0) -> Rule:
    return Rule(
        id=rule_id,
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({tag})),
        lines=(*tag_swap(cut, add, 1),),
        priority=priority,
    )


def test_rename_opponent_tag_updates_heroes_and_conditions(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    save_tags(session, deck, full_tags())
    save_rule(session, deck, swap_rule(RULE_A, "slow", "fast", "aggro"))
    rename_opponent_tag(session, deck, "aggro", "rush")
    loaded = load_tags(session, deck)
    assert loaded.opponent_tags(BRAVO) == {"rush"}
    assert loaded.opponent_tags(KANO) == {"control", "arcane"}
    (rule,) = list_rules(session, deck)
    assert rule.condition == Condition(opponent_tags=frozenset({"rush"}))


def test_rename_refused_writes_nothing(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db)
    save_tags(session, deck, full_tags())
    save_rule(session, deck, swap_rule(RULE_A, "finisher", "x", "aggro"))
    before = (load_tags(session, deck), list_rules(session, deck))
    with pytest.raises(ValueError, match="already in use"):
        rename_opponent_tag(session, deck, "aggro", "arcane")
    assert (load_tags(session, deck), list_rules(session, deck)) == before


def test_reorder_rules_rewrites_priorities(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    save_rule(session, deck, general_rule(RULE_A, priority=5))
    save_rule(session, deck, general_rule(RULE_B, priority=5))
    save_rule(session, deck, general_rule(RULE_C, priority=-2))
    hero = hero_rule(RULE_D, priority=9)
    save_rule(session, deck, hero)
    reorder_rules(session, deck, [RULE_B, RULE_C, RULE_A])
    ordered = list_rules(session, deck)
    assert [(r.id, r.priority) for r in ordered if r.hero is None] == [
        (RULE_B, 0),
        (RULE_C, 1),
        (RULE_A, 2),
    ]
    assert hero in ordered
    reorder_rules(session, deck, [])


def test_reorder_rules_refuses_bad_ids(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db)
    other = new_deck(session, card_db, "Other")
    save_rule(session, deck, general_rule(RULE_A))
    save_rule(session, deck, general_rule(RULE_B, priority=1))
    save_rule(session, deck, hero_rule(RULE_D))
    save_rule(session, other, general_rule(RULE_C))
    with pytest.raises(RuleNotFoundError):
        reorder_rules(session, deck, [RULE_A, RULE_C])
    with pytest.raises(ValueError, match="twice"):
        reorder_rules(session, deck, [RULE_A, RULE_A, RULE_B])
    with pytest.raises(ValueError, match="mix scopes"):
        reorder_rules(session, deck, [RULE_A, RULE_D])
    with pytest.raises(ValueError, match="every rule"):
        reorder_rules(session, deck, [RULE_B])
    assert [r.priority for r in list_rules(session, deck)] == [0, 0, 1]


def test_add_rule_last_goes_after_existing(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    first = add_rule_last(session, deck, general_rule(RULE_A, priority=40))
    assert first.priority == 0
    save_rule(session, deck, general_rule(RULE_B, priority=7))
    hero = add_rule_last(session, deck, hero_rule(RULE_D, priority=3))
    assert hero.priority == 0  # own scope
    third = add_rule_last(session, deck, general_rule(RULE_C, priority=-5))
    assert third.priority == 8
    assert list_rules(session, deck)[-1] == third


def test_add_rule_last_renumbers_at_max_priority(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    save_rule(session, deck, general_rule(RULE_A, priority=MAX_PRIORITY))
    save_rule(session, deck, general_rule(RULE_B, priority=3))
    added = add_rule_last(session, deck, general_rule(RULE_C))
    assert added.priority == 2
    assert [(r.id, r.priority) for r in list_rules(session, deck)] == [
        (RULE_B, 0),
        (RULE_A, 1),
        (RULE_C, 2),
    ]


def test_add_rule_last_at_max_priority_with_stored_id(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    other = new_deck(session, card_db, "Other")
    save_rule(session, deck, general_rule(RULE_A, priority=3))
    save_rule(session, deck, general_rule(RULE_B, priority=MAX_PRIORITY))
    save_rule(session, other, general_rule(RULE_C, priority=1))
    with pytest.raises(ValueError, match="another deck"):
        add_rule_last(session, deck, general_rule(RULE_C))
    assert [(r.id, r.priority) for r in list_rules(session, deck)] == [
        (RULE_A, 3),
        (RULE_B, MAX_PRIORITY),
    ]
    again = add_rule_last(session, deck, general_rule(RULE_A, priority=0))
    assert again.priority == 1
    assert [(r.id, r.priority) for r in list_rules(session, deck)] == [
        (RULE_B, 0),
        (RULE_A, 1),
    ]


def test_rename_and_reorder_stamp_modified_at(
    session: Session, card_db: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    deck = new_deck(session, card_db)
    save_tags(session, deck, full_tags().add_opponent_tag(KANO, "x"))
    save_rule(session, deck, general_rule(RULE_A, priority=5))
    save_rule(session, deck, general_rule(RULE_B, priority=5))
    steps = (
        lambda: rename_opponent_tag(session, deck, "x", "y"),
        lambda: reorder_rules(session, deck, [RULE_B, RULE_A]),
    )
    for day, step in enumerate(steps, start=1):
        later = datetime(2030, 1, day, tzinfo=UTC)
        monkeypatch.setattr(repo, "_now", lambda later=later: later)
        step()
        assert deck.modified_at == later


def stat_deck(session: Session, db: CardDatabase) -> Deck:
    """Return a deck with ``full_tags`` (role tags finisher and anti-aggro)."""
    deck = new_deck(session, db)
    save_tags(session, deck, full_tags())
    return deck


def test_stat_tags_round_trip_in_order(session: Session, card_db: CardDatabase) -> None:
    deck = stat_deck(session, card_db)
    assert load_stat_tags(session, deck) == ()
    stats = ("finisher", "pitch:3", "core", "anti-aggro", "kw:spellvoid")
    save_stat_tags(session, deck, [" finisher ", *stats[1:]])
    session.commit()
    assert load_stat_tags(session, deck) == stats
    save_stat_tags(session, deck, stats[::-1])  # the same tags, moved
    session.commit()
    assert load_stat_tags(session, deck) == stats[::-1]
    save_stat_tags(session, deck, ())
    assert load_stat_tags(session, deck) == ()


def test_save_stat_tags_refuses_unknown_role_tag(
    session: Session, card_db: CardDatabase
) -> None:
    deck = stat_deck(session, card_db)
    save_stat_tags(session, deck, ["core"])
    with pytest.raises(ValueError, match="nope"):
        save_stat_tags(session, deck, ["finisher", "nope"])
    assert load_stat_tags(session, deck) == ("core",)


def test_save_stat_tags_refuses_numbered_total_form(
    session: Session, card_db: CardDatabase
) -> None:
    deck = stat_deck(session, card_db)
    save_stat_tags(session, deck, ["core"])
    with pytest.raises(ValueError, match="kw:arcane-barrier-1"):
        save_stat_tags(session, deck, ["finisher", "kw:arcane-barrier-1"])
    assert load_stat_tags(session, deck) == ("core",)


def test_save_stat_tags_touches_deck(
    session: Session, card_db: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    deck = stat_deck(session, card_db)
    later = datetime(2033, 1, 1, tzinfo=UTC)
    monkeypatch.setattr(repo, "_now", lambda: later)
    assert deck.modified_at != later
    save_stat_tags(session, deck, ["core"])
    assert deck.modified_at == later


def test_stat_tags_deleted_with_deck(session: Session, card_db: CardDatabase) -> None:
    gone = stat_deck(session, card_db)
    keep = new_deck(session, card_db, "Keep")
    save_stat_tags(session, gone, ["core", "finisher"])
    save_stat_tags(session, keep, ["core"])
    session.commit()
    delete_deck(session, gone)
    session.commit()
    rows = session.exec(select(StatTagRow)).all()
    assert [(row.deck_id, row.tag) for row in rows] == [(deck_id(keep), "core")]


def test_removing_last_role_tag_drops_stat_entry(
    session: Session, card_db: CardDatabase
) -> None:
    deck = stat_deck(session, card_db)
    tags = full_tags().add_role_tag(BALL_LIGHTNING, "finisher")
    save_tags(session, deck, tags)
    save_stat_tags(session, deck, ["core", "finisher", "anti-aggro"])
    one_left = tags.remove_role_tag(SINGULARITY, "finisher")
    save_tags(session, deck, one_left)
    assert load_stat_tags(session, deck) == ("core", "finisher", "anti-aggro")
    save_tags(session, deck, one_left.remove_role_tag(BALL_LIGHTNING, "finisher"))
    session.commit()
    assert load_stat_tags(session, deck) == ("core", "anti-aggro")


def test_vanished_inferred_stat_entry_stays(
    session: Session, card_db: CardDatabase
) -> None:
    deck = stat_deck(session, card_db)
    save_stat_tags(session, deck, ["pitch:1", "core", "cost:3"])
    save_tags(session, deck, DeckTags())  # no ranking or core card left
    assert load_stat_tags(session, deck) == ("pitch:1", "core", "cost:3")


def test_archive_keeps_modified_at(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db, "Dash")
    create_matchup(session, deck, Matchup(hero=KANO))
    stamp = deck.modified_at
    set_archived(session, deck, KANO, archived=True)
    assert deck.modified_at == stamp
    matchup = get_matchup(session, deck, PlanKey(KANO))
    assert matchup is not None
    assert matchup.archived
    with pytest.raises(MatchupNotFoundError):
        set_archived(session, deck, BRAVO, archived=True)


FIRST_KANO = PlanKey(KANO, PlanKind.FIRST)


def kano_plan(kind: PlanKind = PlanKind.PLAIN, name: str = "") -> Matchup:
    return Matchup(hero=KANO, kind=kind, variant_name=name)


def test_variants_without_plain(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db)
    create_matchup(session, deck, kano_plan(PlanKind.CUSTOM, "Fatigue"))
    create_matchup(session, deck, kano_plan(PlanKind.FIRST))
    assert [m.key for m in list_matchups(session, deck)] == [
        FIRST_KANO,
        PlanKey(KANO, PlanKind.CUSTOM, "Fatigue"),
    ]
    assert get_matchup(session, deck, PlanKey(KANO)) is None


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ((PlanKind.FIRST, ""), (PlanKind.FIRST, "")),
        ((PlanKind.CUSTOM, "Fatigue"), (PlanKind.CUSTOM, "FATIGUE")),
    ],
)
def test_variant_names_unique(
    session: Session,
    card_db: CardDatabase,
    first: tuple[PlanKind, str],
    second: tuple[PlanKind, str],
) -> None:
    deck = new_deck(session, card_db)
    create_matchup(session, deck, kano_plan(*first))
    with pytest.raises(DuplicateMatchupError):
        create_matchup(session, deck, kano_plan(*second))


def test_add_hero_rule_only_here(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db)
    create_matchup(session, deck, kano_plan())
    create_matchup(session, deck, kano_plan(PlanKind.FIRST))
    saved = add_hero_rule(session, deck, hero_rule(), FIRST_KANO)
    plain, first = list_matchups(session, deck)
    assert not plain.is_enabled(saved)
    assert first.is_enabled(saved)


def test_delete_plan_keeps_shared_rules(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    for rule_id, priority in ((RULE_B, 0), (RULE_C, 1), (RULE_D, 2)):
        save_rule(session, deck, hero_rule(rule_id, priority))
    create_matchup(
        session,
        deck,
        kano_plan().replace(disabled_rule_ids=frozenset({RULE_C, RULE_D})),
    )
    create_matchup(
        session,
        deck,
        kano_plan(PlanKind.FIRST).replace(disabled_rule_ids=frozenset({RULE_D})),
    )
    gone = rules_deleted_with(session, deck, FIRST_KANO)
    assert {r.id for r in gone} == {RULE_C, RULE_D}  # D was on nowhere
    delete_matchup(session, deck, FIRST_KANO)
    assert [r.id for r in list_rules(session, deck)] == [RULE_B]
    delete_matchup(session, deck, PlanKey(KANO))
    assert list_rules(session, deck) == ()


def test_rename_variant(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db)
    create_matchup(session, deck, kano_plan(PlanKind.CUSTOM, "Old"))
    create_matchup(session, deck, kano_plan(PlanKind.CUSTOM, "Taken"))
    old = PlanKey(KANO, PlanKind.CUSTOM, "Old")
    with pytest.raises(DuplicateMatchupError):
        rename_variant(session, deck, old, "taken")
    new = rename_variant(session, deck, old, "  OLD ")
    assert new.name == "OLD"
    assert get_matchup(session, deck, new) is not None
    create_matchup(session, deck, kano_plan())
    with pytest.raises(ValueError, match="custom"):
        rename_variant(session, deck, PlanKey(KANO), "x")


def test_deleted_variant_leaves_no_pending_choice(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    old, taken = (PlanKey(KANO, PlanKind.CUSTOM, name) for name in ("A", "B"))
    for key in (old, taken):
        create_matchup(session, deck, kano_plan(key.kind, key.name))
    pending.save_pending(session, deck, "{}")
    pending.set_choice(session, deck, old, "cause", Choice.PRESERVE)
    pending.set_choice(session, deck, taken, "cause", Choice.FOLLOW)
    delete_matchup(session, deck, taken)
    assert pending.load_choices(session, deck) == {(old, "cause"): Choice.PRESERVE}
    new = rename_variant(session, deck, old, "B")
    assert pending.load_choices(session, deck) == {(new, "cause"): Choice.PRESERVE}


def test_rename_opponent_tag_moves_its_target_matchups(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    target, moved = CardKey("@tag:Aggro"), CardKey("@tag:Rush")
    own = Rule(
        id=RULE_A,
        scope=HeroScope(hero=target),
        lines=(cut(SINGULARITY),),
        priority=0,
    )
    save_rule(session, deck, own)
    create_matchup(session, deck, Matchup(hero=target, note="n"))
    first = PlanKey(target, PlanKind.FIRST)
    create_matchup(session, deck, Matchup(hero=target, kind=PlanKind.FIRST))
    pending.save_pending(session, deck, "{}")
    pending.set_choice(session, deck, first, "cause", Choice.PRESERVE)
    new_cards.add_new_cards(session, deck, [BALL_LIGHTNING])
    new_cards.dismiss_for_plan(session, deck, BALL_LIGHTNING, first)

    # No hero has the tag: the matchup keeps it in use.
    rename_opponent_tag(session, deck, "Aggro", " Rush ")

    assert [m.hero for m in list_matchups(session, deck)] == [moved, moved]
    (rule,) = list_rules(session, deck)
    assert rule.hero == moved
    renamed = PlanKey(moved, PlanKind.FIRST)
    assert pending.load_choices(session, deck) == {(renamed, "cause"): Choice.PRESERVE}
    (card,) = new_cards.list_new_cards(session, deck)
    assert card.dismissed == {renamed}


def test_rename_opponent_tag_refuses_a_targeted_name(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    save_tags(session, deck, full_tags())
    create_matchup(session, deck, Matchup(hero=CardKey("@tag:Rush")))
    before = (load_tags(session, deck), list_matchups(session, deck))
    for old, new in (("aggro", "Rush"), ("Rush", "aggro")):
        with pytest.raises(ValueError, match="already in use"):
            rename_opponent_tag(session, deck, old, new)
    assert (load_tags(session, deck), list_matchups(session, deck)) == before
