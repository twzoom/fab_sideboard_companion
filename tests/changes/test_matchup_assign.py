"""Tests for picking the hero of an imported matchup that has none."""

import datetime as dt
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes.matchup_assign import (
    AssignError,
    HeroAnswer,
    assign_matchup,
)
from fab_sideboard_companion.changes.matchup_import import (
    NAME_IMPORTED,
    import_matchups,
)
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import (
    Choice,
    Format,
    Pitch,
    PlanKind,
    TurnOrder,
)
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.targets import name_target
from fab_sideboard_companion.importers.fabrary.pdf import (
    ChangeAction,
    FabraryMatchup,
    MatchupChange,
    PdfTurnOrder,
)
from fab_sideboard_companion.store import pending, plans, repo
from fab_sideboard_companion.store.resolution import resolve_all

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.store.models import Deck

VERSION = "sample-1"
DORINTHEA = CardKey("Dorinthea Ironsong")
BRAVO = CardKey("Bravo, Star of the Show")
GRAVY = CardKey("Gravy Bones, Shipwrecked Looter")
SINK = CardKey("Sink Below", Pitch.RED)
STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)
BLOOD = CardKey("Blood on Her Hands", Pitch.YELLOW)
TALISHAR = CardKey("Talishar, the Lost Prince")
TODAY = dt.date(2026, 12, 1)
AGGRO = CardKey(name_target("Aggro").name)


@pytest.fixture(scope="module")
def db(card_db: CardDatabase) -> CardDatabase:
    """Return the sample card database with a version, as ``load`` gives it."""
    return CardDatabase({card.key: card for card in card_db}, version=VERSION)


def change(delta: int, key: CardKey) -> MatchupChange:
    action = ChangeAction.ADD if delta > 0 else ChangeAction.REMOVE
    return MatchupChange(key=key, count=abs(delta), action=action)


def block(name: str, cut: CardKey = BLOOD, **fields: object) -> FabraryMatchup:
    """Return a PDF matchup bringing in Sink Below for ``cut``."""
    return FabraryMatchup.model_validate(
        {
            "name": name,
            "turn_order": PdfTurnOrder.NO_PREFERENCE,
            "deck_size": 7,
            "changes": (change(+1, SINK), change(-1, cut)),
            "note": "",
        }
        | fields
    )


def imported(session: Session, db: CardDatabase, *matchups: FabraryMatchup) -> Deck:
    """Save a Dorinthea deck, import ``matchups`` into it; return the deck."""
    decklist = DeckList(
        DORINTHEA,
        db,
        main={SINK: 2, STEELBLADE: 2, BLOOD: 2},
        side_cards={SINK: 1},
        default_loadout={TALISHAR: 1},
    )
    deck = repo.create_deck(
        session,
        name="Dori",
        deck_format=Format.CC,
        decklist=decklist,
        card_db_version=VERSION,
    )
    import_matchups(session, db, deck, matchups)
    session.commit()
    return deck


def by_key(session: Session, deck: Deck) -> dict[PlanKey, Matchup]:
    return {m.key: m for m in plans.list_matchups(session, deck)}


def test_assign_keeps_everything(session: Session, db: CardDatabase) -> None:
    aggro = block("Aggro", turn_order=PdfTurnOrder.SECOND, note="Race them.")
    deck = imported(session, db, aggro)
    (rule,) = plans.list_hero_rules(session, deck, AGGRO)
    keys = assign_matchup(session, db, deck, PlanKey(AGGRO), HeroAnswer((BRAVO,)))
    session.commit()
    assert keys == (PlanKey(BRAVO),)
    assert by_key(session, deck) == {
        PlanKey(BRAVO): Matchup(
            hero=BRAVO,
            turn_order=TurnOrder.SECOND,
            note="Race them.",
            fabrary_name="Aggro",
        )
    }
    assert plans.list_hero_rules(session, deck, BRAVO) == [
        rule.replace(scope={"kind": "hero", "hero": BRAVO})
    ]
    (result,) = resolve_all(session, deck.id or 0, db, today=TODAY)
    assert result.resolved.config.match_deck[SINK] == 3
    again = import_matchups(session, db, deck, [aggro])
    assert [(s.name, s.why) for s in again.skipped] == [("Aggro", NAME_IMPORTED)]


def test_assign_leaves_other_plans_alone(session: Session, db: CardDatabase) -> None:
    """Rules shared by hero don't leak between the moved plan and the hero's own."""
    deck = imported(session, db, block("Bravo", STEELBLADE), block("Aggro"))
    (own,) = plans.list_hero_rules(session, deck, BRAVO)
    (moved,) = plans.list_hero_rules(session, deck, AGGRO)
    first = PlanKey(BRAVO, PlanKind.FIRST)
    answer = HeroAnswer((BRAVO,), PlanKind.FIRST)
    assign_matchup(session, db, deck, PlanKey(AGGRO), answer)
    session.commit()
    found = by_key(session, deck)
    assert found[PlanKey(BRAVO)].disabled_rule_ids == {moved.id}
    assert found[first].disabled_rule_ids == {own.id}
    assert found[first].turn_order is None


def test_assign_to_several_heroes(session: Session, db: CardDatabase) -> None:
    deck = imported(session, db, block("Aggro", note="Race them."))
    (rule,) = plans.list_hero_rules(session, deck, AGGRO)
    answer = HeroAnswer((BRAVO, GRAVY), PlanKind.CUSTOM, "Aggro")
    keys = assign_matchup(session, db, deck, PlanKey(AGGRO), answer)
    session.commit()
    assert keys == (
        PlanKey(BRAVO, PlanKind.CUSTOM, "Aggro"),
        PlanKey(GRAVY, PlanKind.CUSTOM, "Aggro"),
    )
    found = by_key(session, deck)
    assert set(found) == set(keys)
    assert {m.fabrary_name for m in found.values()} == {"Aggro"}
    assert {m.note for m in found.values()} == {"Race them."}
    (bravo,) = plans.list_hero_rules(session, deck, BRAVO)
    (gravy,) = plans.list_hero_rules(session, deck, GRAVY)
    assert bravo.id == rule.id
    assert gravy.id != rule.id
    assert gravy.lines == rule.lines


@pytest.mark.parametrize(
    ("plan", "answer", "problem"),
    [
        (PlanKey(AGGRO), HeroAnswer(()), "at least one"),
        (PlanKey(AGGRO), HeroAnswer((GRAVY, GRAVY)), "twice"),
        (PlanKey(AGGRO), HeroAnswer((SINK,)), "not a hero legal"),
        (PlanKey(AGGRO), HeroAnswer((CardKey(name_target("Foo").name),)), "name"),
        (PlanKey(AGGRO), HeroAnswer((GRAVY,), PlanKind.CUSTOM, ""), "name"),
        (PlanKey(AGGRO), HeroAnswer((GRAVY, BRAVO)), "already has"),
        (PlanKey(BRAVO), HeroAnswer((GRAVY,)), "without a hero"),
        (
            PlanKey(CardKey(name_target("Gone").name)),
            HeroAnswer((GRAVY,)),
            "no matchup",
        ),
    ],
)
def test_refusals(
    session: Session,
    db: CardDatabase,
    plan: PlanKey,
    answer: HeroAnswer,
    problem: str,
) -> None:
    """Every refusal comes before any write."""
    deck = imported(session, db, block("Bravo", STEELBLADE), block("Aggro"))
    before = (by_key(session, deck), plans.list_rules(session, deck))
    with pytest.raises(AssignError, match=problem):
        assign_matchup(session, db, deck, plan, answer)
    assert (by_key(session, deck), plans.list_rules(session, deck)) == before


def test_assign_refuses_a_name_with_other_plans(
    session: Session, db: CardDatabase
) -> None:
    """Rules are shared by hero: one plan of several can't take them along."""
    deck = imported(session, db, block("Aggro"))
    plans.create_matchup(session, deck, Matchup(hero=AGGRO, kind=PlanKind.FIRST))
    before = (by_key(session, deck), plans.list_rules(session, deck))
    with pytest.raises(AssignError, match="other plans"):
        assign_matchup(session, db, deck, PlanKey(AGGRO), HeroAnswer((BRAVO,)))
    assert (by_key(session, deck), plans.list_rules(session, deck)) == before


def test_assign_moves_the_review_choices(session: Session, db: CardDatabase) -> None:
    """A pending review's choice for the matchup follows it to its new plan."""
    deck = imported(session, db, block("Aggro"))
    pending.set_choice(session, deck, PlanKey(AGGRO), "cause", Choice.PRESERVE)
    first = PlanKey(BRAVO, PlanKind.FIRST)
    assign_matchup(session, db, deck, PlanKey(AGGRO), HeroAnswer((BRAVO,), first.kind))
    assert pending.load_choices(session, deck) == {(first, "cause"): Choice.PRESERVE}
