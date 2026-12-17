"""Tests of the matchup routes."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format, PlanKind
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.targets import name_target
from fab_sideboard_companion.engine.deck_resolution import LoadoutChoiceNeededError
from fab_sideboard_companion.services.rules import save_rule
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.db import get_session
from tests.services.services_helpers import (
    BRAVO_NAME,
    DORI_NAME,
    _banned,
    _hero_draft,
    _living_legend_deck,
    create_matchup,
)

if TYPE_CHECKING:
    from fastapi.testclient import TestClient


RULE_A = "01968a2e-4c1d-7a3b-9f00-0123456789aa"
RULE_B = "01968a2e-4c1d-7a3b-9f00-0123456789bb"
PLAN = {"hero": BRAVO_NAME, "kind": "plain", "name": ""}
SINK = {"card": "Sink Below", "pitch": 1}


@pytest.fixture
def deck(library: services.core.Library, matchup_deck: int) -> int:
    create_matchup(matchup_deck, BRAVO_NAME)
    return matchup_deck


def _url(deck_id: int, tail: str = "matchup") -> str:
    return f"/api/decks/{deck_id}/{tail}"


def test_matchups_lists_the_plans(client: TestClient, deck: int) -> None:
    found = client.get(_url(deck, "matchups"))
    assert found.status_code == 200
    tab = found.json()
    (row,) = tab["rows"]
    assert row["plan"] == PLAN
    assert row["status"] in {"ready", "needs_attention"}
    assert tab["deck_target"] == 60
    assert DORI_NAME not in {h["hero"] for h in tab["archive_suggestions"]}
    assert BRAVO_NAME not in {h["hero"] for h in tab["not_started"]}
    assert set(tab) >= {"not_started", "unreleased", "covered", "archived", "message"}


def test_matchup_page_has_the_editor_and_the_result(
    client: TestClient, deck: int
) -> None:
    found = client.get(_url(deck), params=PLAN)
    assert found.status_code == 200
    page = found.json()
    assert page["plan"] == PLAN
    assert page["plans"] == [PLAN]
    (sink,) = (x for x in page["editor"]["main"] if x["key"]["name"] == "Sink Below")
    assert (sink["main"], sink["side"], sink["now"]) == (2, 1, 2)
    assert page["result"]["outs"] == []
    assert {"open", "infos", "acknowledged"} == set(page["flags"])
    assert page["deck_target"] == 60


def test_unknown_plan_is_not_found(client: TestClient, deck: int) -> None:
    found = client.get(_url(deck), params={**PLAN, "hero": DORI_NAME})
    assert (found.status_code, found.json()["error"]["code"]) == (
        404,
        "matchup_not_found",
    )


def test_a_bad_plan_is_refused(client: TestClient, deck: int) -> None:
    found = client.get(_url(deck), params={**PLAN, "kind": "custom"})
    assert found.status_code == 422


def test_set_copies_answers_with_the_new_page(client: TestClient, deck: int) -> None:
    found = client.put(
        _url(deck, "matchup/copies"), json={"plan": PLAN, **SINK, "count": 3}
    )
    assert found.status_code == 200
    page = found.json()
    assert page["result"]["ins"] == [
        {"card": {"name": "Sink Below", "pitch": 1}, "count": 1}
    ]
    assert page["editor"]["sideboard"] == []
    (line,) = (x for x in page["editor"]["main"] if x["key"]["name"] == "Sink Below")
    assert (line["now"], line["start"], line["changed"]) == (3, 2, True)


def test_refused_copies_change_nothing(client: TestClient, deck: int) -> None:
    found = client.put(
        _url(deck, "matchup/copies"), json={"plan": PLAN, **SINK, "count": 9}
    )
    assert (found.status_code, found.json()["error"]["code"]) == (422, "refused")
    page = client.get(_url(deck), params=PLAN).json()
    assert page["result"]["ins"] == []


def test_edit_of_a_missing_plan_is_not_found(client: TestClient, deck: int) -> None:
    missing = {**PLAN, "hero": DORI_NAME}
    found = client.put(
        _url(deck, "matchup/copies"), json={"plan": missing, **SINK, "count": 1}
    )
    assert (found.status_code, found.json()["error"]["code"]) == (
        404,
        "matchup_not_found",
    )


def test_set_equipment(client: TestClient, deck: int) -> None:
    page = client.get(_url(deck), params=PLAN).json()
    (slot,) = (s for s in page["editor"]["equipment"] if s["options"])
    option = slot["options"][0]["name"]
    found = client.put(
        _url(deck, "matchup/equipment"),
        json={"plan": PLAN, "worn": slot["worn"]["name"], "replacement": option},
    )
    assert found.status_code == 200
    worn = {s["worn"]["name"] for s in found.json()["editor"]["equipment"]}
    assert option in worn
    assert slot["worn"]["name"] not in worn


def test_note_and_turn_order(client: TestClient, deck: int) -> None:
    found = client.put(
        _url(deck, "matchup/note"), json={"plan": PLAN, "text": "Keep  it\n"}
    )
    assert found.json()["note"] == "Keep  it\n"
    found = client.put(
        _url(deck, "matchup/turn-order"), json={"plan": PLAN, "order": "second"}
    )
    assert found.json()["turn_order"] == "second"
    found = client.put(
        _url(deck, "matchup/turn-order"), json={"plan": PLAN, "order": None}
    )
    assert found.json()["turn_order"] is None


def test_turn_order_of_a_built_in_plan_is_refused(
    client: TestClient, deck: int
) -> None:
    services.create_variant(deck, PlanKey(CardKey(BRAVO_NAME), PlanKind.FIRST), [])
    first = {**PLAN, "kind": "first"}
    found = client.put(
        _url(deck, "matchup/turn-order"), json={"plan": first, "order": "second"}
    )
    assert found.status_code == 422


def test_flag_routes(client: TestClient, deck: int) -> None:
    bad = {"plan": PLAN, "fingerprint": "bad"}
    assert client.post(_url(deck, "matchup/acknowledge"), json=bad).status_code == 422
    assert client.post(_url(deck, "matchup/withdraw"), json=bad).status_code == 422
    good = {"plan": PLAN, "fingerprint": "0" * 64}
    assert client.post(_url(deck, "matchup/acknowledge"), json=good).status_code == 200
    assert client.post(_url(deck, "matchup/withdraw"), json=good).status_code == 200


def test_pair_routes_refuse_unknown_rules(client: TestClient, deck: int) -> None:
    body = {"plan": PLAN, "first": RULE_A, "second": RULE_B}
    assert (
        client.post(_url(deck, "matchup/acknowledge-pair"), json=body).status_code
        == 422
    )
    assert (
        client.post(_url(deck, "matchup/withdraw-pair"), json=body).status_code == 200
    )


def test_create_matchups_and_skip_the_ones_that_exist(
    client: TestClient, deck: int
) -> None:
    found = client.post(
        _url(deck, "matchups"), json={"heroes": [DORI_NAME, BRAVO_NAME]}
    )
    assert found.status_code == 200
    names = {row["plan"]["hero"] for row in found.json()["rows"]}
    assert names == {DORI_NAME, BRAVO_NAME}
    found = client.post(_url(deck, "matchups"), json={"heroes": ["Nobody"]})
    assert found.status_code == 422


def test_archive_heroes(
    client: TestClient,
    deck: int,
    monkeypatch: pytest.MonkeyPatch,
    library: services.core.Library,
) -> None:
    _banned(monkeypatch, library, BRAVO_NAME, Format.CC)
    tab = client.get(_url(deck, "matchups")).json()
    assert [s["hero"] for s in tab["archive_suggestions"]] == [BRAVO_NAME]
    found = client.post(_url(deck, "matchups/archive"), json={"heroes": [BRAVO_NAME]})
    assert found.status_code == 200
    assert found.json()["rows"] == []
    again = client.post(_url(deck, "matchups/archive"), json={"heroes": [BRAVO_NAME]})
    assert (again.status_code, again.json()["error"]["code"]) == (409, "not_suggested")


def test_pick_hero_answers_with_the_new_plan(
    client: TestClient, deck: int, library: services.core.Library
) -> None:
    unclear = name_target("Aggro").name
    with get_session(library.engine) as session:
        deck_row = repo.get_deck(session, deck)
        made = Matchup(hero=CardKey(unclear))
        plans.create_matchup(session, deck_row, made)
        session.commit()
    plan = {"hero": unclear, "kind": "plain", "name": ""}
    page = client.get(_url(deck), params=plan).json()
    assert DORI_NAME in {h["hero"] for h in page["heroes_to_pick"]}
    found = client.post(
        _url(deck, "matchup/hero"), json={"plan": plan, "hero": DORI_NAME}
    )
    assert found.status_code == 200
    assert found.json()["plan"]["hero"] == DORI_NAME
    taken = client.post(
        _url(deck, "matchup/hero"), json={"plan": plan, "hero": DORI_NAME}
    )
    assert taken.status_code == 422


def test_an_unreadable_list_is_a_409(
    client: TestClient, deck: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(services, "matchups_tab", lambda _deck_id: None)
    monkeypatch.setattr(services, "matchup_page", lambda _deck_id, _plan: None)
    for found in (
        client.get(_url(deck, "matchups")),
        client.get(_url(deck), params=PLAN),
        client.put(_url(deck, "matchup/note"), json={"plan": PLAN, "text": "x"}),
    ):
        assert (found.status_code, found.json()["error"]["code"]) == (
            409,
            "deck_unreadable",
        )


def test_a_loadout_that_needs_a_pick_is_a_409(
    client: TestClient, deck: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_args: object) -> None:
        raise LoadoutChoiceNeededError

    monkeypatch.setattr(services, "set_plan_copies", refuse)
    found = client.put(
        _url(deck, "matchup/copies"), json={"plan": PLAN, **SINK, "count": 1}
    )
    assert (found.status_code, found.json()["error"]["code"]) == (
        409,
        "loadout_pick_needed",
    )


# --- Plans, deleting and class/tag matchups -----------------------------------


def _plan(kind: str = "first", name: str = "") -> dict[str, str]:
    return {"hero": BRAVO_NAME, "kind": kind, "name": name}


def test_create_variant(client: TestClient, deck: int) -> None:
    options = client.get(
        _url(deck, "matchup/variant-options"), params={"hero": BRAVO_NAME}
    )
    assert options.status_code == 200
    assert "custom" in options.json()["kinds"]
    assert "plain" not in options.json()["kinds"]
    found = client.post(
        _url(deck, "matchup/variant"), json={"plan": _plan(), "use_rules": []}
    )
    assert found.status_code == 200
    assert found.json()["plan"] == _plan()
    assert [p["kind"] for p in found.json()["plans"]] == ["plain", "first"]
    tab = client.get(_url(deck, "matchups")).json()
    assert [r["plan"]["kind"] for r in tab["rows"]] == ["plain", "first"]


def test_rename_variant(client: TestClient, deck: int) -> None:
    plan = _plan("custom", "Fatigue build")
    client.post(_url(deck, "matchup/variant"), json={"plan": plan, "use_rules": []})
    found = client.put(
        _url(deck, "matchup/variant-name"), json={"plan": plan, "name": "Aggro build"}
    )
    assert found.status_code == 200
    assert found.json()["plan"] == _plan("custom", "Aggro build")
    gone = client.get(_url(deck), params=plan)
    assert gone.status_code == 404


def test_variant_errors(client: TestClient, deck: int) -> None:
    create = _url(deck, "matchup/variant")
    body = {"plan": _plan(), "use_rules": []}
    assert client.post(create, json=body).status_code == 200
    assert client.post(create, json=body).status_code == 422  # a kind is taken once
    custom = {"plan": _plan("custom", "Fatigue"), "use_rules": []}
    assert client.post(create, json=custom).status_code == 200
    again = {"plan": _plan("custom", "FATIGUE"), "use_rules": []}
    assert client.post(create, json=again).status_code == 422  # unique ignoring case
    long = {"plan": _plan("custom", "x" * 41), "use_rules": []}
    assert client.post(create, json=long).status_code == 422
    unknown_rule = {"plan": _plan("custom", "Other"), "use_rules": [RULE_A]}
    assert client.post(create, json=unknown_rule).status_code == 422
    other = {"plan": _plan("custom", "Other"), "use_rules": []}
    assert client.post(create, json=other).status_code == 200
    rename = _url(deck, "matchup/variant-name")
    clash = client.put(rename, json={"plan": other["plan"], "name": "fatigue"})
    assert clash.status_code == 422
    built_in = client.put(rename, json={"plan": _plan(), "name": "Mine"})
    assert built_in.status_code == 422
    missing = client.put(rename, json={"plan": _plan("custom", "Nope"), "name": "Mine"})
    assert (missing.status_code, missing.json()["error"]["code"]) == (
        404,
        "matchup_not_found",
    )


def test_delete_dialog_and_delete(client: TestClient, deck: int) -> None:
    only = client.get(_url(deck, "matchup/delete-dialog"), params=PLAN).json()
    assert only["confirm"] == "Delete matchup"
    assert only["title"].startswith("Delete the matchup against ")
    assert "goes back to Not started" in only["text"]
    assert only["text"].endswith("This can't be undone.")
    client.post(_url(deck, "matchup/variant"), json={"plan": _plan(), "use_rules": []})
    two = client.get(_url(deck, "matchup/delete-dialog"), params=_plan()).json()
    assert two["confirm"] == "Delete plan"
    assert "Its note and settings are removed." in two["text"]
    assert "goes back" not in two["text"]
    found = client.delete(_url(deck), params=_plan())
    assert found.status_code == 200
    assert [r["plan"]["kind"] for r in found.json()["rows"]] == ["plain"]
    missing = client.delete(_url(deck), params=_plan())
    assert (missing.status_code, missing.json()["error"]["code"]) == (
        404,
        "matchup_not_found",
    )
    assert (
        client.get(_url(deck, "matchup/delete-dialog"), params=_plan()).status_code
        == 404
    )


def test_target_options_and_create(client: TestClient, deck: int) -> None:
    options = client.get(_url(deck, "matchups/targets"))
    assert options.status_code == 200
    names = {o["name"]: o for o in options.json()}
    assert "@class:guardian" in names
    assert names["@class:guardian"]["label"] == "Guardian (class)"
    assert names["@class:guardian"]["covers"].startswith("Covers")
    found = client.post(_url(deck, "matchups/target"), json={"name": "@class:guardian"})
    assert found.status_code == 200
    assert found.json()["plan"]["hero"] == "@class:guardian"
    assert found.json()["target"] is not None
    taken = client.post(_url(deck, "matchups/target"), json={"name": "@class:guardian"})
    assert taken.status_code == 422
    assert "@class:guardian" not in {
        o["name"] for o in client.get(_url(deck, "matchups/targets")).json()
    }
    for bad in (DORI_NAME, "@go:first"):
        refused = client.post(_url(deck, "matchups/target"), json={"name": bad})
        assert refused.status_code == 422


def test_a_hero_without_a_plan_gets_only_the_chosen_plan(
    client: TestClient, deck: int
) -> None:
    second = {"hero": DORI_NAME, "kind": "second", "name": ""}
    found = client.post(
        _url(deck, "matchup/variant"), json={"plan": second, "use_rules": []}
    )
    assert found.status_code == 200
    assert found.json()["plans"] == [second]
    tab = client.get(_url(deck, "matchups")).json()
    assert [(r["plan"]["hero"], r["plan"]["kind"]) for r in tab["rows"]] == [
        (BRAVO_NAME, "plain"),
        (DORI_NAME, "second"),
    ]
    assert DORI_NAME not in {h["hero"] for h in tab["not_started"]}


def test_variant_refusals_of_a_hero_and_a_name(
    client: TestClient,
    deck: int,
    monkeypatch: pytest.MonkeyPatch,
    library: services.core.Library,
) -> None:
    create = _url(deck, "matchup/variant")
    nobody = {"hero": "Nobody", "kind": "first", "name": ""}
    assert (
        client.post(create, json={"plan": nobody, "use_rules": []}).status_code == 422
    )
    clash = _plan("custom", "Going first")
    assert client.post(create, json={"plan": clash, "use_rules": []}).status_code == 422
    _banned(monkeypatch, library, DORI_NAME, Format.CC)
    banned = {"hero": DORI_NAME, "kind": "first", "name": ""}
    assert (
        client.post(create, json={"plan": banned, "use_rules": []}).status_code == 422
    )


def test_delete_dialog_counts_hero_rules_and_words_targets(
    client: TestClient, deck: int
) -> None:
    first = PlanKey(CardKey(BRAVO_NAME), PlanKind.FIRST)
    client.post(_url(deck, "matchup/variant"), json={"plan": _plan(), "use_rules": []})
    assert save_rule(deck, _hero_draft("Own"), None, plan=first) == ()
    two = client.get(_url(deck, "matchup/delete-dialog"), params=_plan()).json()
    assert "1 hero rule used by no other plan is deleted too." in two["text"]
    client.post(_url(deck, "matchups/target"), json={"name": "@class:guardian"})
    plan = {"hero": "@class:guardian", "kind": "plain", "name": ""}
    target = client.get(_url(deck, "matchup/delete-dialog"), params=plan).json()
    assert target["title"] == "Delete the matchup against Guardian?"
    assert "goes back" not in target["text"]


def test_delete_dialog_of_an_archived_plan(
    client: TestClient,
    deck: int,
    monkeypatch: pytest.MonkeyPatch,
    library: services.core.Library,
) -> None:
    _banned(monkeypatch, library, BRAVO_NAME, Format.CC)
    client.post(_url(deck, "matchups/archive"), json={"heroes": [BRAVO_NAME]})
    found = client.get(_url(deck, "matchup/delete-dialog"), params=PLAN).json()
    assert found["confirm"] == "Delete matchup"
    assert "goes back to Not started" in found["text"]


def test_create_living_legend_matchups_route(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    clean_library: services.core.Library,
) -> None:
    deck_id = _living_legend_deck(monkeypatch, clean_library, BRAVO_NAME, DORI_NAME)
    tab = client.get(_url(deck_id, "matchups")).json()
    assert tab["living_legend_missing"] == 2
    found = client.post(_url(deck_id, "matchups/living-legends"))
    assert found.status_code == 200
    assert found.json()["living_legend_missing"] == 0
    names = {row["plan"]["hero"] for row in found.json()["rows"]}
    assert names == {BRAVO_NAME, DORI_NAME}
    again = client.post(_url(deck_id, "matchups/living-legends"))
    assert again.status_code == 200
    assert len(again.json()["rows"]) == 2


def test_living_legend_box_is_hidden_outside_living_legend(
    client: TestClient, deck: int
) -> None:
    assert client.get(_url(deck, "matchups")).json()["living_legend_missing"] is None


def test_acknowledge_everywhere_route(client: TestClient, deck: int) -> None:
    url = _url(deck, "matchups/acknowledge")
    found = client.post(url, json={"code": "matchup.match_deck_over"})
    assert found.status_code == 200
    assert found.json()["rows"]
    missing = client.post(_url(999, "matchups/acknowledge"), json={"code": "x"})
    assert missing.status_code == 404
    assert client.post(url, json={"code": "resolve.stacking"}).status_code == 422
