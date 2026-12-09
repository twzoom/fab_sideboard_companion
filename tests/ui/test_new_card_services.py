"""Tests for the new sideboard card services."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import PlanKind
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.rules import HeroScope, Rule
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.store import new_cards, plans, repo
from fab_sideboard_companion.store.repo import DeckNotFoundError
from fab_sideboard_companion.ui import services
from tests.factories import swap_lines

if TYPE_CHECKING:
    from sqlmodel import Session

NEW = CardKey("Anothos")
TWIN = CardKey("Talishar, the Lost Prince")
HEROES = ("Gravy Bones, Shipwrecked Looter", "Bravo, Star of the Show")


def pk(hero: str) -> PlanKey:
    """Return the plain matchup's key."""
    return PlanKey(CardKey(hero))


@pytest.fixture
def deck_id(library: services.core.Library, session: Session, matchup_deck: int) -> int:
    """Return the sample deck: Anothos is new, two matchups equip its twin."""
    deck = repo.get_deck(session, matchup_deck)
    plans.save_tags(
        session, deck, DeckTags().add_role_tag(NEW, "wall").add_role_tag(TWIN, "wall")
    )
    for number, name in enumerate(HEROES):
        hero = CardKey(name)
        plans.create_matchup(session, deck, Matchup(hero=hero))
        rule = Rule(
            id=f"00000000-0000-4000-8000-{number:012d}",
            scope=HeroScope(hero=hero),
            lines=swap_lines(CardKey("Ball Breaker"), TWIN),
            priority=0,
        )
        plans.save_rule(session, deck, rule)
    new_cards.add_new_cards(session, deck, [NEW])
    session.commit()
    return matchup_deck


def heroes(deck_id: int, hero: str | None = None) -> list[str]:
    found = services.new_card_suggestions(deck_id, None if hero is None else pk(hero))
    return [m.plan.hero.name for card in found for m in card.matchups]


def test_suggestion_changes_nothing(deck_id: int) -> None:
    before = services.matchups_tab(deck_id)

    assert sorted(heroes(deck_id)) == sorted(HEROES)

    assert services.matchups_tab(deck_id) == before


def test_one_matchup(deck_id: int) -> None:
    assert heroes(deck_id, HEROES[0]) == [HEROES[0]]
    assert heroes(deck_id, "Dorinthea Ironsong") == []


def test_dismiss_for_a_matchup_keeps_the_others(deck_id: int) -> None:
    services.dismiss_new_card_for_matchup(deck_id, NEW, pk(HEROES[0]))

    assert heroes(deck_id) == [HEROES[1]]


def test_dismiss_the_card(deck_id: int) -> None:
    services.dismiss_new_card(deck_id, NEW)

    assert services.new_card_suggestions(deck_id) == ()


def test_a_deleted_matchup_or_deck(deck_id: int) -> None:
    services.delete_matchup(deck_id, pk(HEROES[0]))
    services.dismiss_new_card_for_matchup(deck_id, NEW, pk(HEROES[0]))
    assert heroes(deck_id) == [HEROES[1]]
    services.delete_deck(deck_id)
    with pytest.raises(DeckNotFoundError):
        services.dismiss_new_card(deck_id, NEW)


def test_new_cards_one_plan(deck_id: int, session: Session) -> None:
    deck = repo.get_deck(session, deck_id)
    hero = CardKey(HEROES[0])
    plans.create_matchup(session, deck, Matchup(hero=hero, kind=PlanKind.FIRST))
    session.commit()
    first = PlanKey(hero, PlanKind.FIRST)

    def found(plan: PlanKey | None = None) -> list[PlanKey]:
        views = services.new_card_suggestions(deck_id, plan)
        return [m.plan for card in views for m in card.matchups]

    everything = found()
    assert {pk(HEROES[0]), first} <= set(everything)
    assert found(first) == [first]
    services.dismiss_new_card_for_matchup(deck_id, NEW, first)
    assert found() == [p for p in everything if p != first]
