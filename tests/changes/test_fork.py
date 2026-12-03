"""Tests for a new deck that copies the plan of a saved deck (#35)."""

from datetime import date
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes.matchup_import import (
    HeroAnswer,
    confirm_matchup_import,
    stage_matchup_import,
)
from fab_sideboard_companion.changes.review import Applied, submit_sync
from fab_sideboard_companion.changes.sync_confirm import confirm_sync
from fab_sideboard_companion.changes.sync_stage import (
    StaleSyncError,
    SyncError,
    stage_sync,
)
from fab_sideboard_companion.changes.sync_target import NEW_DECK, SyncTarget
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Format, Pitch, TurnOrder
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    AddCut,
    Condition,
    HeroScope,
    Rule,
    RulePair,
)
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.importers import ParsedExports, parse_exports
from fab_sideboard_companion.importers.fabrary.pdf import (
    ChangeAction,
    FabraryMatchup,
    FabraryPdfExport,
    MatchupChange,
    PdfCardLine,
    PdfTurnOrder,
    SheetColumn,
)
from fab_sideboard_companion.store import plans, repo

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.store.models import Deck

VERSION = "sample-1"
DORINTHEA = CardKey("Dorinthea Ironsong")
GRAVY = CardKey("Gravy Bones, Shipwrecked Looter")
SINK = CardKey("Sink Below", Pitch.RED)
STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)
BLOOD = CardKey("Blood on Her Hands", Pitch.YELLOW)
HALA = CardKey("Hala Goldenhelm")
TALISHAR = CardKey("Talishar, the Lost Prince")
KANO = CardKey("Kano")
BRAVO = CardKey("Bravo, Star of the Show")
LINK = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
SOURCE_LINK = "01ARZ3NDEKTSV4RRFFQ69G5FAW"
RULE_GENERAL = "01968a2e-4c1d-7a3b-9f00-0123456789aa"
RULE_HERO = "01968a2e-4c1d-7a3b-9f00-0123456789ab"
PRINT = "a" * 64
SHEET = [
    (1, "Talishar, the Lost Prince", SheetColumn.EQUIPMENT),
    (3, "Sink Below", SheetColumn.WHITE_OR_RED),
    (1, "Hala Goldenhelm", SheetColumn.WHITE_OR_RED),
    (2, "Glistening Steelblade", SheetColumn.YELLOW),
    (2, "Blood on Her Hands", SheetColumn.YELLOW),
]
"""The saved deck as PDF sheet lines."""
EXPORT = f"""Name: Fork
Hero: Dorinthea Ironsong
Format: Classic Constructed

Arena cards
1x Talishar, the Lost Prince

Deck cards
3x Sink Below (red)
2x Glistening Steelblade (yellow)
2x Blood on Her Hands (yellow)
1x Hala Goldenhelm

See the full deck @ https://fabrary.net/decks/{LINK}
"""


@pytest.fixture(scope="module")
def db(card_db: CardDatabase) -> CardDatabase:
    """Return the sample card database with a version, as ``load`` gives it."""
    return CardDatabase({card.key: card for card in card_db}, version=VERSION)


def parsed(db: CardDatabase) -> ParsedExports:
    return parse_exports(db, text=EXPORT)


def make_source(session: Session, db: CardDatabase, hero: CardKey = DORINTHEA) -> Deck:
    """Return a saved deck with a plan (the plan's cards need not be in the deck)."""
    deck = repo.create_deck(
        session,
        name="Source",
        deck_format=Format.CC,
        decklist=DeckList(
            hero,
            db,
            main={SINK: 3, STEELBLADE: 2, BLOOD: 2, HALA: 1},
            default_loadout={TALISHAR: 1},
        ),
        card_db_version="v0",
    )
    repo.set_link(session, deck, SOURCE_LINK)
    plans.save_tags(
        session,
        deck,
        DeckTags(
            role=frozenset({(SINK, "finisher")}),
            core=frozenset({HALA}),
            opponent=frozenset({(KANO, "control")}),
        ),
    )
    plans.save_stat_tags(session, deck, ["finisher"])
    plans.save_rule(
        session,
        deck,
        Rule(
            id=RULE_GENERAL,
            scope=GENERAL,
            condition=Condition(opponent_tags=frozenset({"control"})),
            actions=(AddCut(key=SINK, delta=1),),
            priority=0,
        ),
    )
    plans.save_rule(
        session,
        deck,
        Rule(
            id=RULE_HERO,
            scope=HeroScope(hero=KANO),
            actions=(AddCut(key=KEY_NOT_IN_DECK, delta=-1),),
            priority=0,
        ),
    )
    plans.create_matchup(
        session,
        deck,
        Matchup(
            hero=KANO,
            disabled_rule_ids=frozenset({RULE_GENERAL}),
            turn_order=TurnOrder.FIRST,
            note="Race him.",
            acknowledged_fingerprints=frozenset({PRINT}),
            fabrary_name="Kano 2nd",
        ),
    )
    plans.acknowledge_pair(session, deck, RulePair.of(RULE_GENERAL, RULE_HERO))
    repo.set_turn_order_default(session, deck, TurnOrder.FIRST)
    session.commit()
    return deck


KEY_NOT_IN_DECK = CardKey("Parry Blade")
"""A card the forked deck's list does not hold (the plan is copied unchanged)."""


def fork(session: Session, db: CardDatabase, source_id: int) -> Deck:
    """Stage and apply a new deck copying ``source_id``'s plan; return it."""
    staged = stage_sync(session, db, parsed(db), NEW_DECK, copy_from=source_id)
    outcome = submit_sync(session, db, staged, today=date(2026, 1, 1))
    session.commit()
    assert isinstance(outcome, Applied)
    return repo.get_deck(session, outcome.result.deck_id)


def test_fork_copies_state(session: Session, db: CardDatabase) -> None:
    source = make_source(session, db)
    staged = stage_sync(session, db, parsed(db), NEW_DECK, copy_from=source.id)
    assert staged.copy_from == source.id
    assert staged.copy_source_name == "Source"
    assert staged.copy_counts is not None
    assert (staged.copy_counts.rules, staged.copy_counts.matchups) == (2, 1)
    assert len(repo.list_decks(session)) == 1  # staging saves nothing

    new = fork(session, db, source.id or 0)
    assert new.id != source.id
    assert plans.load_tags(session, new) == plans.load_tags(session, source)
    assert plans.load_stat_tags(session, new) == ("finisher",)
    assert new.turn_order_default is TurnOrder.FIRST
    old_rules = plans.list_rules(session, source)
    new_rules = plans.list_rules(session, new)
    assert {r.id for r in new_rules}.isdisjoint({r.id for r in old_rules})
    assert [r.replace(id=o.id) for r, o in zip(new_rules, old_rules, strict=True)] == [
        *old_rules
    ]
    by_old = {o.id: n.id for o, n in zip(old_rules, new_rules, strict=True)}
    assert plans.get_matchup(session, new, PlanKey(KANO)) == Matchup(
        hero=KANO,
        disabled_rule_ids=frozenset({by_old[RULE_GENERAL]}),
        turn_order=TurnOrder.FIRST,
        note="Race him.",
    )
    assert plans.load_pair_acks(session, new) == {
        RulePair.of(by_old[RULE_GENERAL], by_old[RULE_HERO])
    }
    # Nothing but the plan: the fork has its own name, the export's link and no source link.
    assert new.name == "Fork"
    assert new.fabrary_link == LINK != source.fabrary_link
    assert plans.get_matchup(session, source, PlanKey(KANO)) is not None
    assert plans.load_pair_acks(session, source) == {
        RulePair.of(RULE_GENERAL, RULE_HERO)
    }


def test_fork_keeps_a_plan_that_does_not_fit(
    session: Session, db: CardDatabase
) -> None:
    """The hero rule names a card the new deck lacks: copied anyway, never dropped."""
    source = make_source(session, db)
    new = fork(session, db, source.id or 0)
    assert len(plans.list_rules(session, new)) == len(plans.list_rules(session, source))
    assert len(plans.list_matchups(session, new)) == 1
    assert plans.load_tags(session, new) == plans.load_tags(session, source)
    hero_rules = [r for r in plans.list_rules(session, new) if r.hero == KANO]
    assert [r.actions for r in hero_rules] == [(AddCut(key=KEY_NOT_IN_DECK, delta=-1),)]


def test_new_deck_without_a_source_copies_nothing(
    session: Session, db: CardDatabase
) -> None:
    make_source(session, db)
    staged = stage_sync(session, db, parsed(db), NEW_DECK)
    assert staged.copy_from is None
    assert staged.copy_counts is None
    result = confirm_sync(session, db, staged)
    new = repo.get_deck(session, result.deck_id)
    assert plans.list_rules(session, new) == ()
    assert plans.list_matchups(session, new) == []


def test_fork_refuses_another_hero(session: Session, db: CardDatabase) -> None:
    source = make_source(session, db, GRAVY)
    with pytest.raises(SyncError, match="one hero"):
        stage_sync(session, db, parsed(db), NEW_DECK, copy_from=source.id)


def test_only_a_new_deck_copies(session: Session, db: CardDatabase) -> None:
    source = make_source(session, db)
    other = repo.create_deck(
        session,
        name="Other",
        deck_format=Format.CC,
        decklist=DeckList(DORINTHEA, db),
        card_db_version="v0",
    )
    session.commit()
    with pytest.raises(SyncError, match="new deck"):
        stage_sync(session, db, parsed(db), SyncTarget(other.id), copy_from=source.id)


def test_fork_with_a_deleted_source_is_stale_before_any_write(
    session: Session, db: CardDatabase
) -> None:
    source = make_source(session, db)
    staged = stage_sync(session, db, parsed(db), NEW_DECK, copy_from=source.id)
    repo.delete_deck(session, source)
    session.commit()
    with pytest.raises(StaleSyncError, match="no longer exists"):
        confirm_sync(session, db, staged)
    assert repo.list_decks(session) == []
    with pytest.raises(StaleSyncError):
        stage_sync(session, db, parsed(db), NEW_DECK, copy_from=source.id)


def test_fork_with_a_source_that_changed_hero_is_stale(
    session: Session, db: CardDatabase
) -> None:
    source = make_source(session, db)
    staged = stage_sync(session, db, parsed(db), NEW_DECK, copy_from=source.id)
    repo.set_hero(session, source, GRAVY)
    repo.add_version(session, source, DeckList(GRAVY, db, main={SINK: 1}))
    session.commit()
    with pytest.raises(StaleSyncError, match="another hero"):
        confirm_sync(session, db, staged)
    assert [d.name for d in repo.list_decks(session)] == ["Source"]


def test_matchup_import_after_a_copy_fills_only_new_heroes(
    session: Session, db: CardDatabase
) -> None:
    source = make_source(session, db)
    new = fork(session, db, source.id or 0)
    swap = (
        MatchupChange(key=BLOOD, count=1, action=ChangeAction.REMOVE),
        MatchupChange(key=SINK, count=1, action=ChangeAction.ADD),
    )

    def pdf_block(name: str) -> FabraryMatchup:
        return FabraryMatchup(
            name=name,
            turn_order=PdfTurnOrder.SECOND,
            deck_size=7,
            changes=swap,
            note="From the PDF",
        )

    pdf = FabraryPdfExport(
        hero=DORINTHEA.name,
        lines=tuple(
            PdfCardLine(name=name, count=count, column=column, page=1, line=number)
            for number, (count, name, column) in enumerate(SHEET, start=1)
        ),
        matchups=(pdf_block("Kano"), pdf_block(BRAVO.name)),
    )
    parsed_pdf = ParsedExports(
        text=None,
        pdf=pdf,
        hero=DORINTHEA.name,
        deck_link=None,
        hero_key=DORINTHEA,
        format=None,
        format_options=(Format.CC, Format.LL),
    )
    staged = stage_matchup_import(session, db, new.id or 0, parsed_pdf)
    assert [r.hero for r in staged.ready] == [BRAVO]
    assert KANO not in staged.offered  # the copy already has that matchup
    assert len(staged.hero_questions) == 1  # "Kano" is not a hero name: asked
    result = confirm_matchup_import(
        session, db, staged, hero_answers={0: HeroAnswer()}, loadout_answers={}
    )
    session.commit()
    assert result.created == (PlanKey(BRAVO),)
    kano = plans.get_matchup(session, new, PlanKey(KANO))
    assert kano is not None
    assert kano.note == "Race him."
