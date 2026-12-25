"""Tests of the shared rule routes: the page, its edits, groups and suggestions."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.services.rules import save_rule
from tests.services.services_helpers import (
    BRAVO_NAME,
    DORI_NAME,
    KAYO_NAME,
    filler_tag_draft,
    general_rules,
    swap_deck,
)

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

HEROES = (BRAVO_NAME, DORI_NAME, KAYO_NAME)
MISSING = "00000000-0000-4000-8000-000000000000"


@pytest.fixture
def deck(clean_library: services.core.Library) -> int:
    """Return a deck of three matchups that swap fillers, with two general rules."""
    deck_id = swap_deck(clean_library)
    services.add_opponent_tag(deck_id, "aggro", [BRAVO_NAME])
    for name in ("A", "B"):
        save_rule(deck_id, filler_tag_draft(name), None)
    return deck_id


def _url(deck: int, tail: str = "") -> str:
    return f"/api/decks/{deck}/shared-rules{tail}"


def _page(client: TestClient, deck: int) -> dict:
    found = client.get(_url(deck))
    assert found.status_code == 200
    return found.json()


def _offers(page: dict) -> list[dict]:
    return [o for s in page["suggestions"] for o in s["offers"]]


def test_a_tag_and_a_rule_for_the_same_heroes_are_one_suggestion(
    client: TestClient, deck: int
) -> None:
    (merged,) = (s for s in _page(client, deck)["suggestions"] if len(s["offers"]) > 1)
    assert "".join(s["text"] for s in merged["text"]).endswith(
        "in 3 matchups whose heroes share no tag."
    )
    rule, tag = merged["offers"]
    assert (rule["needs_name"], tag["needs_name"]) == (False, True)
    assert rule["dismiss_key"] == rule["key"]
    assert tag["dismiss_key"] == f"{tag['key']}|1"
    for body in ({"key": rule["key"]}, {"key": tag["key"], "tag_name": "slow"}):
        shown = client.post(f"/api/decks/{deck}/suggestions/preview", json=body)
        assert shown.status_code == 200


def test_the_page_lists_rules_suggestions_and_groups(
    client: TestClient, deck: int
) -> None:
    page = _page(client, deck)
    assert [r["title"] for r in page["rules"]] == ["A", "B"]
    first = page["rules"][0]
    assert first["opponent_tags"] == ["aggro"]
    assert [r["plan"]["hero"] for r in first["reach"]] == [BRAVO_NAME]
    assert page["groups"] == [{"name": "aggro", "heroes": [BRAVO_NAME]}]
    (suggestion,) = (
        s for s in page["suggestions"] if "take out" in s["text"][0]["text"]
    )
    assert len(suggestion["offers"]) == 1
    assert "".join(s["text"] for s in suggestion["text"]).endswith(
        "in 3 matchups. Make it one rule?"
    )
    assert sorted(suggestion["hero_names"]) == sorted(HEROES)
    assert {o["name"] for o in page["hero_options"]} >= set(HEROES)


def test_edit_move_switch_and_delete_a_rule(client: TestClient, deck: int) -> None:
    first, second = _page(client, deck)["rules"]
    plan = first["reach"][0]["plan"]
    off = client.put(
        _url(deck, f"/{first['rule_id']}/plans"), json={"plan": plan, "on": False}
    )
    assert off.json()["rules"][0]["reach"][0]["on"] is False
    body = {
        "heroes": [DORI_NAME],
        "opponent_tags": [],
        "classes_talents": [],
        "counts": [{"index": 0, "count": 2}],
    }
    edited = client.put(_url(deck, f"/{first['rule_id']}"), json=body).json()
    assert edited["rules"][0]["heroes"] == [DORI_NAME]
    assert edited["rules"][0]["lines"][0]["count"] == 2
    moved = client.post(_url(deck, f"/{first['rule_id']}/move"), json={"step": 1})
    assert [r["rule_id"] for r in moved.json()["rules"]] == [
        second["rule_id"],
        first["rule_id"],
    ]
    gone = client.delete(_url(deck, f"/{second['rule_id']}"))
    assert [r["rule_id"] for r in gone.json()["rules"]] == [first["rule_id"]]


def test_an_edit_that_names_nobody_is_refused(client: TestClient, deck: int) -> None:
    first = _page(client, deck)["rules"][0]
    body = {"heroes": [], "opponent_tags": [], "classes_talents": [], "counts": []}
    found = client.put(_url(deck, f"/{first['rule_id']}"), json=body)
    assert found.status_code == 422
    assert "opponent tag" in found.json()["error"]["message"]


def test_the_reach_of_a_condition_before_it_is_saved(
    client: TestClient, deck: int
) -> None:
    body = {"heroes": [], "opponent_tags": [], "classes_talents": []}
    found = client.post(_url(deck, "/reach"), json=body)
    assert (found.status_code, found.json()) == (200, {"heroes": []})


def test_unknown_or_malformed_rules(client: TestClient, deck: int) -> None:
    assert client.delete(_url(deck, f"/{MISSING}")).status_code == 404
    assert client.delete(_url(deck, "/nope")).status_code == 422
    body = {"step": 2}
    assert client.post(_url(deck, f"/{MISSING}/move"), json=body).status_code == 422


def test_groups_are_made_changed_renamed_and_dropped(
    client: TestClient, deck: int
) -> None:
    base = f"/api/decks/{deck}/groups"
    made = client.post(base, json={"name": "slow", "heroes": [DORI_NAME]})
    assert {"name": "slow", "heroes": [DORI_NAME]} in made.json()["groups"]
    more = client.put(
        f"{base}/heroes", json={"name": "slow", "heroes": [DORI_NAME, KAYO_NAME]}
    )
    assert {"name": "slow", "heroes": sorted([DORI_NAME, KAYO_NAME])} in more.json()[
        "groups"
    ]
    renamed = client.put(f"{base}/name", json={"name": "slow", "new_name": "slower"})
    assert "slower" in [g["name"] for g in renamed.json()["groups"]]
    dropped = client.put(f"{base}/heroes", json={"name": "slower", "heroes": []})
    assert "slower" not in [g["name"] for g in dropped.json()["groups"]]
    assert client.post(base, json={"name": "x", "heroes": []}).status_code == 422


def test_a_suggestion_is_previewed_then_applied(client: TestClient, deck: int) -> None:
    key = next(
        s["offers"][0]["key"]
        for s in _page(client, deck)["suggestions"]
        if "take out" in s["text"][0]["text"]
    )
    shown = client.post(f"/api/decks/{deck}/suggestions/preview", json={"key": key})
    assert shown.status_code == 200
    preview = shown.json()
    assert preview["title"].startswith("Make it one rule: -1 Filler 0")
    assert {e["plan"]["hero"] for e in preview["entries"]} <= set(HEROES)
    applied = client.post(
        f"/api/decks/{deck}/suggestions/apply",
        json={"draft": preview["draft"], "keep": []},
    )
    assert applied.status_code == 200
    page = applied.json()
    assert any(
        r["is_swap"] and sorted(r["heroes"]) == sorted(HEROES) for r in page["rules"]
    )
    assert not [o for o in _offers(page) if o["key"] == key]
    again = client.post(
        f"/api/decks/{deck}/suggestions/apply",
        json={"draft": preview["draft"], "keep": []},
    )
    assert again.status_code == 404


def test_a_gone_suggestion_and_a_foreign_preview(client: TestClient, deck: int) -> None:
    gone = client.post(f"/api/decks/{deck}/suggestions/preview", json={"key": "nope"})
    assert (gone.status_code, gone.json()["error"]["code"]) == (409, "not_suggested")
    page = _page(client, deck)
    key = _take_out_key(page)
    preview = client.post(
        f"/api/decks/{deck}/suggestions/preview", json={"key": key}
    ).json()
    other = client.post(
        f"/api/decks/{deck + 1}/suggestions/apply",
        json={"draft": preview["draft"], "keep": []},
    )
    assert other.status_code == 404


def test_a_stale_preview_is_a_conflict(client: TestClient, deck: int) -> None:
    key = _take_out_key(_page(client, deck))
    preview = client.post(
        f"/api/decks/{deck}/suggestions/preview", json={"key": key}
    ).json()
    save_rule(deck, filler_tag_draft("C"), None)
    found = client.post(
        f"/api/decks/{deck}/suggestions/apply",
        json={"draft": preview["draft"], "keep": []},
    )
    assert found.status_code == 409


def _take_out_key(page: dict) -> str:
    return next(
        s["offers"][0]["key"]
        for s in page["suggestions"]
        if "take out" in s["text"][0]["text"]
    )


HERO_RULE = "00000000-0000-4000-8000-000000000001"
EDIT = {"heroes": [], "opponent_tags": ["aggro"], "classes_talents": [], "counts": []}


def test_a_hero_rule_is_no_shared_rule(client: TestClient, deck: int) -> None:
    plan = {"hero": BRAVO_NAME, "kind": "plain", "name": ""}
    assert client.put(_url(deck, f"/{HERO_RULE}"), json=EDIT).status_code == 404
    assert client.delete(_url(deck, f"/{HERO_RULE}")).status_code == 404
    on = client.put(_url(deck, f"/{HERO_RULE}/plans"), json={"plan": plan, "on": False})
    assert on.status_code == 404
    assert len(general_rules(deck)) == 2  # still there, and the hero rule too


def test_unknown_rules_are_404_on_every_edit(client: TestClient, deck: int) -> None:
    plan = {"hero": BRAVO_NAME, "kind": "plain", "name": ""}
    assert client.put(_url(deck, f"/{MISSING}"), json=EDIT).status_code == 404
    assert (
        client.post(_url(deck, f"/{MISSING}/move"), json={"step": 1}).status_code == 404
    )
    on = client.put(_url(deck, f"/{MISSING}/plans"), json={"plan": plan, "on": True})
    assert on.status_code == 404


def test_a_plan_without_a_matchup_is_404(client: TestClient, deck: int) -> None:
    rule = _page(client, deck)["rules"][0]["rule_id"]
    plan = {"hero": "Nobody", "kind": "plain", "name": ""}
    found = client.put(_url(deck, f"/{rule}/plans"), json={"plan": plan, "on": False})
    assert found.status_code == 404


def test_a_count_on_a_missing_line_is_refused(client: TestClient, deck: int) -> None:
    rule = _page(client, deck)["rules"][0]["rule_id"]
    body = {**EDIT, "counts": [{"index": 7, "count": 2}]}
    found = client.put(_url(deck, f"/{rule}"), json=body)
    assert found.status_code == 422
    assert _page(client, deck)["rules"][0]["lines"][0]["count"] == 1


def test_groups_refuse_blank_and_built_in_names(client: TestClient, deck: int) -> None:
    base = f"/api/decks/{deck}/groups"
    for name, new_name in (("aggro", "  "), ("nothing", "x"), ("", "x")):
        body = {"name": name, "new_name": new_name}
        assert client.put(f"{base}/name", json=body).status_code == 422


def test_a_group_name_may_hold_a_slash(client: TestClient, deck: int) -> None:
    base = f"/api/decks/{deck}/groups"
    client.post(base, json={"name": "wizard/runeblade", "heroes": [DORI_NAME]})
    body = {"name": "wizard/runeblade", "heroes": [KAYO_NAME]}
    changed = client.put(f"{base}/heroes", json=body)
    assert {"name": "wizard/runeblade", "heroes": [KAYO_NAME]} in changed.json()[
        "groups"
    ]
    names = {"name": "wizard/runeblade", "new_name": "arcane/any"}
    renamed = client.put(f"{base}/name", json=names)
    assert {"name": "arcane/any", "heroes": [KAYO_NAME]} in renamed.json()["groups"]
