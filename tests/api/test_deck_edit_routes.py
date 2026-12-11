"""Tests of the Deck screen's routes: the edit draft, tags and settings."""

from typing import TYPE_CHECKING

from tests.services.services_helpers import import_new

if TYPE_CHECKING:
    from collections.abc import Callable

    from fastapi.testclient import TestClient

    from fab_sideboard_companion import services

SINK = {"name": "Sink Below", "pitch": 1}


def _deck(text_export: Callable[..., str]) -> int:
    return import_new(text_export())


def _move(client: TestClient, deck_id: int, draft: str | None, *, side: bool) -> dict:
    body = {**SINK, "draft": draft, "to_sideboard": side}
    return client.post(f"/api/decks/{deck_id}/edit/moves", json=body).json()


def _sink(view: dict) -> int:
    return next(r["side"] for r in view["rows"] if r["key"]["name"] == "Sink Below")


def test_the_saved_deck_has_no_draft(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = _deck(text_export)
    view = client.get(f"/api/decks/{deck_id}/edit").json()
    assert (view["draft"], view["dirty"], view["locked"]) == (None, False, False)


def test_a_move_makes_a_draft_and_undo_drops_it(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = _deck(text_export)
    moved = _move(client, deck_id, None, side=True)
    assert (_sink(moved), moved["dirty"], moved["can_save"]) == (1, True, True)
    draft = moved["draft"]
    assert draft
    shown = client.get(f"/api/decks/{deck_id}/edit", params={"draft": draft}).json()
    assert _sink(shown) == 1
    back = _move(client, deck_id, draft, side=False)
    assert (back["draft"], back["dirty"]) == (None, False)
    gone = client.get(f"/api/decks/{deck_id}/edit", params={"draft": draft})
    assert gone.status_code == 404


def test_save_writes_and_drops_the_draft(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = _deck(text_export)
    draft = _move(client, deck_id, None, side=True)["draft"]
    saved = client.post(f"/api/decks/{deck_id}/edit/save", json={"draft": draft})
    assert saved.status_code == 200
    assert saved.json()["version_added"] is True
    assert (
        client.get(f"/api/decks/{deck_id}/edit", params={"draft": draft}).status_code
        == 404
    )
    assert _sink(client.get(f"/api/decks/{deck_id}/edit").json()) == 1


def test_expired_draft(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = _deck(text_export)
    found = client.post(
        f"/api/decks/{deck_id}/edit/moves",
        json={**SINK, "draft": "unknown", "to_sideboard": True},
    )
    assert (found.status_code, found.json()["error"]["code"]) == (
        404,
        "draft_not_found",
    )
    nothing = client.post(f"/api/decks/{deck_id}/edit/save", json={})
    assert nothing.status_code == 404


def test_a_draft_of_another_deck_is_not_found(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    first = _deck(text_export)
    second = import_new(text_export(name="Other"))
    draft = _move(client, first, None, side=True)["draft"]
    other = client.get(f"/api/decks/{second}/edit", params={"draft": draft})
    assert other.status_code == 404


def test_value_error_is_422(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = _deck(text_export)
    found = _move(client, deck_id, None, side=False)
    assert found["error"]["code"] == "refused"
    blank = client.put(f"/api/decks/{deck_id}/name", json={"name": " "})
    assert (blank.status_code, blank.json()["error"]["code"]) == (422, "refused")


def test_stale_save(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = _deck(text_export)
    draft = _move(client, deck_id, None, side=True)["draft"]
    other = _move(client, deck_id, None, side=True)["draft"]
    client.post(f"/api/decks/{deck_id}/edit/save", json={"draft": other})
    late = client.post(f"/api/decks/{deck_id}/edit/save", json={"draft": draft})
    assert (late.status_code, late.json()["error"]["code"]) == (422, "deck_changed")


def test_a_locked_deck_refuses_edits(client: TestClient, pending_deck: int) -> None:
    view = client.get(f"/api/decks/{pending_deck}/edit").json()
    assert (view["locked"], view["can_save"]) == (True, False)
    found = _move(client, pending_deck, None, side=True)
    assert found["error"]["code"] == "review_pending"


def test_cancel_drops_the_draft(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = _deck(text_export)
    draft = _move(client, deck_id, None, side=True)["draft"]
    assert client.delete("/api/edits", params={"draft": draft}).status_code == 204
    assert client.delete("/api/edits", params={"draft": draft}).status_code == 204
    shown = client.get(f"/api/decks/{deck_id}/edit", params={"draft": draft})
    assert shown.status_code == 404


def test_tags_save_at_once(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = _deck(text_export)
    roles = client.put(
        f"/api/decks/{deck_id}/tags/roles", json={**SINK, "tags": ["defense"]}
    )
    core = client.put(f"/api/decks/{deck_id}/tags/core", json={**SINK, "locked": True})
    assert (roles.status_code, core.status_code) == (204, 204)
    tags = client.get(f"/api/decks/{deck_id}/tags").json()
    row = next(r for r in tags["rows"] if r["key"]["name"] == "Sink Below")
    assert (row["roles"], row["core"]) == (["defense"], True)
    assert "defense" in tags["role_options"]
    moved = client.put(
        f"/api/decks/{deck_id}/tags/order",
        json={"tag": "defense", **SINK, "index": 0},
    )
    assert moved.status_code == 204
    after = client.get(f"/api/decks/{deck_id}/tags").json()
    ranking = next(r for r in after["rankings"] if r["tag"] == "defense")
    assert ranking["rows"][0]["key"]["name"] == "Sink Below"


def test_settings_one_field(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = _deck(text_export)
    put = client.put
    assert put(f"/api/decks/{deck_id}/name", json={"name": "Mine"}).status_code == 204
    turn = put(f"/api/decks/{deck_id}/turn-order", json={"turn_order": "first"})
    split = put(f"/api/decks/{deck_id}/split-mode", json={"split_mode": "keep"})
    assert (turn.status_code, split.status_code) == (204, 204)
    deck = client.get(f"/api/decks/{deck_id}").json()
    assert (deck["name"], deck["turn_order"], deck["split_mode"]) == (
        "Mine",
        "first",
        "keep",
    )
