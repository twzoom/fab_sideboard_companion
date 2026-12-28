"""Tests of the Deck screen's routes: the edit draft, tags and settings."""

from typing import TYPE_CHECKING

from fastapi.testclient import TestClient
from pydantic import ValidationError

from fab_sideboard_companion import services
from fab_sideboard_companion.api.app import create_app
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from tests.api.conftest import BASE_URL
from tests.services.services_helpers import import_new, lose_cards

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import pytest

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
    assert [set(metric) for metric in view["metrics"]] == [
        {"label", "value", "caption"}
    ] * 3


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
    save = client.post(f"/api/decks/{deck_id}/edit/save", json={"draft": "unknown"})
    assert save.status_code == 404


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
    moved = client.put(
        f"/api/decks/{deck_id}/tags/order",
        json={"tag": "defense", **SINK, "index": 0},
    )
    assert moved.status_code == 204
    after = client.get(f"/api/decks/{deck_id}/tags").json()
    ranking = next(r for r in after["rankings"] if r["tag"] == "defense")
    assert ranking["rows"][0]["key"]["name"] == "Sink Below"


def _formula(*parts: str, op: str = "all") -> dict:
    return {"op": op, "parts": list(parts)}


def test_combined_tags_save_at_once(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = _deck(text_export)
    url = f"/api/decks/{deck_id}/tags/combined"
    group = _formula("type:defense-reaction", "pitch:2", op="any")
    made = client.post(
        url,
        json={
            "name": " Red / DR ",
            "formula": {"op": "all", "parts": ["pitch:1", group]},
        },
    )
    nested = client.post(url, json={"name": "Outer", "formula": _formula("Red / DR")})
    assert (made.status_code, nested.status_code) == (204, 204)

    def cards(tag: str) -> list[str]:
        tags = client.get(f"/api/decks/{deck_id}/tags").json()
        found = [r["rows"] for r in tags["rankings"] if r["tag"] == tag]
        return [row["key"]["name"] for rows in found for row in rows]

    assert "Sink Below" in cards("Red / DR")
    assert cards("Outer") == cards("Red / DR")
    edited = client.put(
        url,
        json={"name": "Red / DR", "new_name": "Red", "formula": _formula("pitch:1")},
    )
    assert edited.status_code == 204
    assert cards("Red / DR") == []
    assert cards("Outer") == cards("Red") == cards("pitch:1")
    for name in ("Outer", "Red"):
        assert client.delete(url, params={"name": name}).status_code == 204
    assert cards("Red") == []


def test_combined_tag_refusals(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = _deck(text_export)
    url = f"/api/decks/{deck_id}/tags/combined"
    client.put(f"/api/decks/{deck_id}/tags/roles", json={**SINK, "tags": ["slow"]})
    client.post(url, json={"name": "A", "formula": _formula("slow")})
    client.post(url, json={"name": "B", "formula": _formula("A")})
    before = client.get(f"/api/decks/{deck_id}/tags").json()

    def edit(name: str, new_name: str, *parts: str) -> dict:
        return {"name": name, "new_name": new_name, "formula": _formula(*parts)}

    refused = [
        (
            client.post(url, json={"name": "A", "formula": _formula("pitch:1")}),
            "already",
        ),
        (client.post(url, json={"name": "slow", "formula": _formula("A")}), "role tag"),
        (client.post(url, json={"name": "C", "formula": _formula("typo")}), "'typo'"),
        (
            client.post(url, json={"name": "C", "formula": _formula("core")}),
            "core lock",
        ),
        (client.put(url, json=edit("A", "A", "B")), "can't contain itself"),
        # Neither the new name nor the formula is kept.
        (client.put(url, json=edit("A", "Z", "typo")), "'typo'"),
        (client.put(url, json=edit("A", "B", "slow")), "already in use"),
        (client.put(url, json=edit("nope", "C", "slow")), "not a combined tag"),
        (client.delete(url, params={"name": "A"}), "used by the formula of B"),
    ]
    for answer, words in refused:
        assert answer.status_code == 422, words
        assert answer.json()["error"]["code"] == "refused"
        assert words in answer.json()["error"]["message"]
    empty = client.post(url, json={"name": "C", "formula": _formula()})
    assert empty.json()["error"]["code"] == "invalid_request"
    assert client.get(f"/api/decks/{deck_id}/tags").json() == before

    # A role tag taken off its last card stays in the formula, and may be saved.
    client.put(f"/api/decks/{deck_id}/tags/roles", json={**SINK, "tags": []})
    shown = client.get(f"/api/decks/{deck_id}/tags").json()["combined"]
    assert [(c["name"], c["formula"]) for c in shown] == [
        ("A", _formula("slow")),
        ("B", _formula("A")),
    ]
    assert shown[0]["missing"] == [{"tag": "slow", "kind": "role", "label": "slow"}]
    assert client.put(url, json=edit("A", "A", "slow", "pitch:1")).status_code == 204
    # The name it frees can be its own new one.
    assert client.put(url, json=edit("A", "slow", "pitch:1")).status_code == 204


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


def test_save_of_a_deck_with_unreadable_cards_needs_no_draft(
    client: TestClient,
    library: services.core.Library,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deck_id = _deck(text_export)
    lose_cards(monkeypatch, library, CardKey("Sink Below", Pitch.RED))
    view = client.get(f"/api/decks/{deck_id}/edit").json()
    assert (view["draft"], view["can_save"]) == (None, True)
    saved = client.post(f"/api/decks/{deck_id}/edit/save", json={})
    assert saved.status_code == 200
    assert client.get(f"/api/decks/{deck_id}/edit").json()["left_out"] == []


def test_a_refused_save_keeps_the_draft(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = _deck(text_export)
    draft = _move(client, deck_id, None, side=True)["draft"]
    other = _move(client, deck_id, None, side=True)["draft"]
    client.post(f"/api/decks/{deck_id}/edit/save", json={"draft": other})
    late = client.post(f"/api/decks/{deck_id}/edit/save", json={"draft": draft})
    assert late.status_code == 422
    kept = client.get(f"/api/decks/{deck_id}/edit", params={"draft": draft})
    assert kept.status_code == 200


def test_save_of_a_locked_deck_is_refused(
    client: TestClient, pending_deck: int
) -> None:
    saved = client.post(f"/api/decks/{pending_deck}/edit/save", json={})
    assert (saved.status_code, saved.json()["error"]["code"]) == (422, "review_pending")


def test_reset_items_and_leave_empty(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(
        text_export(arena="1x Talishar, the Lost Prince\n1x Parry Blade")
    )
    moved = _move(client, deck_id, None, side=True)
    reset = client.post(
        f"/api/decks/{deck_id}/edit/reset", json={**SINK, "draft": moved["draft"]}
    ).json()
    assert (reset["draft"], reset["dirty"]) == (None, False)
    hands = moved["equipment"]["rows"][0]
    parry = next(c for c in hands["chips"] if c["key"]["name"] == "Parry Blade")
    clicked = client.post(
        f"/api/decks/{deck_id}/edit/items",
        json={"row": hands["group"], **parry["key"], "number": parry["number"]},
    ).json()
    assert clicked["dirty"] is True
    assert clicked["draft"]
    nothing = client.post(
        f"/api/decks/{deck_id}/edit/leave-empty",
        json={"draft": clicked["draft"], "subject": "nope"},
    )
    assert nothing.status_code == 422


def test_an_unexpected_value_error_stays_a_500(
    library: services.core.Library,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    deck_id = _deck(text_export)

    def boom(_deck_id: int) -> None:
        title = "DeckOut"
        raise ValidationError.from_exception_data(title, [])  # a bug of ours

    monkeypatch.setattr(services, "deck_view", boom)
    app = create_app(tmp_path / "no-web")
    with TestClient(app, base_url=BASE_URL, raise_server_exceptions=False) as quiet:
        found = quiet.get(f"/api/decks/{deck_id}")
    assert (found.status_code, found.json()["error"]["code"]) == (500, "internal_error")
