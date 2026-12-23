"""Tests of the all-matchups grid route and the shared swap route."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.engine.deck_resolution import LoadoutChoiceNeededError
from tests.services.services_helpers import BRAVO_NAME, DORI_NAME, create_matchup

if TYPE_CHECKING:
    from fastapi.testclient import TestClient


BRAVO = {"hero": BRAVO_NAME, "kind": "plain", "name": ""}
DORI = {"hero": DORI_NAME, "kind": "plain", "name": ""}
SINK = {"card": "Sink Below", "pitch": 1}


@pytest.fixture
def deck(library: services.core.Library, matchup_deck: int) -> int:
    create_matchup(matchup_deck, BRAVO_NAME)
    create_matchup(matchup_deck, DORI_NAME)
    return matchup_deck


def _swaps(deck: int) -> str:
    return f"/api/decks/{deck}/shared-swaps"


def _grid(client: TestClient, deck: int) -> dict:
    found = client.get(f"/api/decks/{deck}/matchups/grid")
    assert found.status_code == 200
    return found.json()


def _row(grid: dict, name: str) -> dict:
    (row,) = (r for r in grid["rows"] if r["card"]["name"] == name)
    return row


def test_cells_show_the_played_count_and_its_limits(
    client: TestClient, deck: int
) -> None:
    grid = _grid(client, deck)
    assert {c["plan"]["hero"] for c in grid["columns"]} == {BRAVO_NAME, DORI_NAME}
    assert grid["deck_target"] == 60
    sink = _row(grid, "Sink Below")
    assert (sink["main"], sink["side"], sink["most"]) == (2, 1, 3)
    assert sink["now"] == [2, 2]
    assert sink["shared"] == [-1, -1]


def test_equipment_names_the_worn_item_and_what_fits(
    client: TestClient, deck: int
) -> None:
    (hands,) = _grid(client, deck)["equipment"]
    talishar = {"name": "Talishar, the Lost Prince", "pitch": 0}
    assert (hands["group"], hands["default"]) == ("Hands", talishar)
    assert hands["worn"] == [talishar, talishar]
    (first, second) = hands["options"]
    assert first == second
    changed = client.put(
        f"/api/decks/{deck}/matchup/equipment",
        json={
            "plan": BRAVO,
            "worn": talishar["name"],
            "replacement": first[0]["name"],
        },
    )
    assert changed.status_code == 200
    grid = _grid(client, deck)
    column = [c["plan"]["hero"] for c in grid["columns"]].index(BRAVO_NAME)
    assert grid["equipment"][0]["worn"][column] == first[0]
    assert talishar in grid["equipment"][0]["options"][column]


def test_a_shared_swap_is_in_the_cells_of_its_plans(
    client: TestClient, deck: int
) -> None:
    found = client.post(
        _swaps(deck), json={**SINK, "change": 1, "plans": [BRAVO], "again": None}
    )
    assert found.status_code == 200
    grid = found.json()
    (swap,) = grid["swaps"]
    assert (swap["change"], swap["plans"]) == (1, [BRAVO])
    sink = _row(grid, "Sink Below")
    by_hero = dict(
        zip(
            (c["plan"]["hero"] for c in grid["columns"]),
            zip(sink["now"], sink["shared"], strict=True),
            strict=True,
        )
    )
    assert by_hero[BRAVO_NAME] == (3, 0)
    assert by_hero[DORI_NAME] == (2, -1)


def test_a_refused_share_gives_the_reason(client: TestClient, deck: int) -> None:
    found = client.post(
        _swaps(deck), json={**SINK, "change": 0, "plans": [BRAVO], "again": None}
    )
    assert (found.status_code, found.json()["error"]["code"]) == (422, "refused")
    assert found.json()["error"]["message"]
    assert _grid(client, deck)["swaps"] == []


def test_sharing_again_moves_the_plans_it_is_on_in(
    client: TestClient, deck: int
) -> None:
    body = {**SINK, "plans": [], "again": None}
    client.post(_swaps(deck), json={**body, "change": 1, "plans": [BRAVO, DORI]})
    (swap,) = _grid(client, deck)["swaps"]
    found = client.post(_swaps(deck), json={**body, "change": -1, "again": swap["id"]})
    assert found.status_code == 200
    (new,) = found.json()["swaps"]
    assert new["change"] == -1
    assert {p["hero"] for p in new["plans"]} == {BRAVO_NAME, DORI_NAME}
    assert _row(found.json(), "Sink Below")["now"] == [1, 1]


def test_sharing_again_at_the_default_is_refused(client: TestClient, deck: int) -> None:
    client.post(
        _swaps(deck), json={**SINK, "change": 1, "plans": [BRAVO], "again": None}
    )
    (swap,) = _grid(client, deck)["swaps"]
    found = client.post(
        _swaps(deck),
        json={**SINK, "change": 0, "plans": [], "again": swap["id"]},
    )
    assert (found.status_code, found.json()["error"]["code"]) == (422, "refused")


def test_sharing_again_a_swap_that_is_gone_is_refused(
    client: TestClient, deck: int
) -> None:
    gone = "01968a2e-4c1d-7a3b-9f00-0123456789aa"
    found = client.post(
        _swaps(deck), json={**SINK, "change": 1, "plans": [], "again": gone}
    )
    assert (found.status_code, found.json()["error"]["code"]) == (422, "refused")


def test_the_editor_names_the_shared_swap_of_a_card(
    client: TestClient, deck: int
) -> None:
    client.post(
        _swaps(deck), json={**SINK, "change": 1, "plans": [BRAVO], "again": None}
    )
    (swap,) = _grid(client, deck)["swaps"]
    page = client.get(f"/api/decks/{deck}/matchup", params=BRAVO).json()
    (line,) = (x for x in page["editor"]["main"] if x["key"]["name"] == "Sink Below")
    assert line["shared"] == swap["id"]


def test_groups_are_what_the_column_heroes_have(client: TestClient, deck: int) -> None:
    groups = _grid(client, deck)["groups"]
    assert groups
    for group in groups:
        assert {p["hero"] for p in group["plans"]} <= {BRAVO_NAME, DORI_NAME}
    assert {g["kind"] for g in groups} == {"class or talent"}


def test_an_unreadable_list_is_a_409(
    client: TestClient, deck: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(services, "matchup_grid", lambda _deck_id: None)
    found = client.get(f"/api/decks/{deck}/matchups/grid")
    assert (found.status_code, found.json()["error"]["code"]) == (
        409,
        "deck_unreadable",
    )


def test_a_loadout_that_needs_a_pick_gives_the_message(
    client: TestClient, deck: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise LoadoutChoiceNeededError

    monkeypatch.setattr("fab_sideboard_companion.store.resolution.resolve_all", refuse)
    grid = _grid(client, deck)
    assert grid["message"]
    assert grid["columns"] == grid["rows"] == []
