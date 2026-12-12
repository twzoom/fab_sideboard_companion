"""Tests of the new sideboard card routes."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.rules import HeroScope, Rule
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.store import new_cards, plans, repo
from tests.factories import swap_lines

if TYPE_CHECKING:
    from fastapi.testclient import TestClient
    from sqlmodel import Session

    from fab_sideboard_companion import services

NEW = {"name": "Anothos", "pitch": 0}
TWIN = CardKey("Talishar, the Lost Prince")
HERO = "Gravy Bones, Shipwrecked Looter"
PLAN = {"hero": HERO, "kind": "plain", "name": ""}


@pytest.fixture
def deck(library: services.core.Library, session: Session, matchup_deck: int) -> int:
    """Return the sample deck: Anothos is new and one matchup equips its twin."""
    saved = repo.get_deck(session, matchup_deck)
    plans.save_tags(
        session,
        saved,
        DeckTags().add_role_tag(CardKey("Anothos"), "wall").add_role_tag(TWIN, "wall"),
    )
    hero = CardKey(HERO)
    plans.create_matchup(session, saved, Matchup(hero=hero))
    rule = Rule(
        id="00000000-0000-4000-8000-000000000001",
        scope=HeroScope(hero=hero),
        lines=swap_lines(CardKey("Ball Breaker"), TWIN),
        priority=0,
    )
    plans.save_rule(session, saved, rule)
    new_cards.add_new_cards(session, saved, [CardKey("Anothos")])
    session.commit()
    return matchup_deck


def test_the_new_card_is_suggested(client: TestClient, deck: int) -> None:
    found = client.get(f"/api/decks/{deck}/new-cards").json()
    (card,) = found["cards"]
    assert card["key"] == NEW
    (matchup,) = card["matchups"]
    assert matchup["plan"] == PLAN
    assert matchup["flag"].startswith("New sideboard card Anothos")
    here = client.get(f"/api/decks/{deck}/matchup/new-cards", params=PLAN).json()
    assert here == found


def test_dismiss_for_a_matchup_then_for_good(client: TestClient, deck: int) -> None:
    sent = client.post(
        f"/api/decks/{deck}/new-cards/dismiss-matchup", json={"card": NEW, "plan": PLAN}
    )
    assert sent.status_code == 204
    assert client.get(f"/api/decks/{deck}/new-cards").json() == {"cards": []}
    gone = client.post(f"/api/decks/{deck}/new-cards/dismiss", json={"card": NEW})
    assert gone.status_code == 204
