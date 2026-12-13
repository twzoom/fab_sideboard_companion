"""Tests of the update routes: the update draft, the change review and its errors."""

import base64
from typing import TYPE_CHECKING

from fastapi.testclient import TestClient

from fab_sideboard_companion import services
from fab_sideboard_companion.api.app import create_app
from fab_sideboard_companion.changes.review import PendingUnreadableError
from fab_sideboard_companion.changes.review_apply import ReviewIncompleteError
from tests.api.conftest import BASE_URL
from tests.services.services_helpers import create_matchup, import_new

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import pytest


def _entry(text: str) -> dict[str, object]:
    return {"text": text, "size": len(text.encode())}


def _fewer(text_export: Callable[..., str]) -> str:
    return text_export().replace("3x Sink Below", "2x Sink Below")


def _stage(client: TestClient, deck_id: int, text: str) -> dict:
    sent = client.post(f"/api/decks/{deck_id}/update", json={"entries": [_entry(text)]})
    assert sent.status_code == 200, sent.text
    return sent.json()


def _pending(text_export: Callable[..., str], client: TestClient) -> int:
    """Return a deck with one matchup and an update waiting for its review."""
    deck_id = import_new(text_export())
    tab = services.matchups_tab(deck_id)
    assert tab is not None
    create_matchup(deck_id, tab.not_started[0].hero)
    staged = _stage(client, deck_id, _fewer(text_export))
    done = client.post(
        f"/api/decks/{deck_id}/update/confirm", json={"draft": staged["draft"]}
    ).json()
    assert done["pending"]
    return deck_id


def test_staging_shows_the_changes(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    staged = _stage(client, deck_id, _fewer(text_export))
    view = staged["view"]
    assert view["no_changes"] is False
    assert [group["title"] for group in view["groups"]] == ["Count changes"]
    assert view["splits"] == []
    again = client.post(
        f"/api/decks/{deck_id}/update/split",
        json={"draft": staged["draft"], "split_mode": "infer"},
    )
    assert again.status_code == 200
    assert again.json()["draft"] == staged["draft"]


def test_another_hero_is_refused(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    other = text_export().replace("Dorinthea Ironsong", "Kayo, Armed and Dangerous")
    sent = client.post(
        f"/api/decks/{deck_id}/update", json={"entries": [_entry(other)]}
    )
    assert sent.status_code == 422
    error = sent.json()["error"]
    assert error["code"] == "import_failed"
    assert "can't change a deck's hero" in error["message"]


def test_a_pdf_name_that_is_not_a_pdf_is_refused(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    data = base64.b64encode(b"hello").decode()
    sent = client.post(
        f"/api/decks/{deck_id}/update",
        json={"entries": [{"name": "x.pdf", "size": 5, "data": data}]},
    )
    assert sent.status_code == 422


def test_the_draft_of_another_deck_is_not_found(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    other = import_new(text_export(name="Other"))
    staged = _stage(client, deck_id, _fewer(text_export))
    sent = client.post(
        f"/api/decks/{other}/update/confirm", json={"draft": staged["draft"]}
    )
    assert sent.status_code == 404
    assert (
        client.post(
            f"/api/decks/{deck_id}/update/confirm", json={"draft": "gone"}
        ).status_code
        == 404
    )


def test_a_deck_without_matchups_saves_at_once(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    staged = _stage(client, deck_id, _fewer(text_export))
    done = client.post(
        f"/api/decks/{deck_id}/update/confirm", json={"draft": staged["draft"]}
    ).json()
    assert (done["pending"], done["version_added"]) == (False, True)
    assert client.get(f"/api/decks/{deck_id}/review").json()["error"]["code"] == (
        "no_review"
    )


def test_cancel_drops_the_draft(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    staged = _stage(client, deck_id, _fewer(text_export))
    assert (
        client.delete("/api/updates", params={"draft": staged["draft"]}).status_code
        == 204
    )
    gone = client.post(
        f"/api/decks/{deck_id}/update/confirm", json={"draft": staged["draft"]}
    )
    assert gone.status_code == 404


def test_replacing_a_draft_drops_the_old_one(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    first = _stage(client, deck_id, _fewer(text_export))
    body = {"entries": [_entry(_fewer(text_export))], "replace": first["draft"]}
    second = client.post(f"/api/decks/{deck_id}/update", json=body).json()
    assert second["draft"] != first["draft"]
    old = client.post(
        f"/api/decks/{deck_id}/update/confirm", json={"draft": first["draft"]}
    )
    assert old.status_code == 404


def test_a_changed_matchup_waits_for_its_review(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = _pending(text_export, client)
    assert client.get(f"/api/decks/{deck_id}").json()["review_pending"] is True
    sent = client.post(
        f"/api/decks/{deck_id}/update", json={"entries": [_entry(text_export())]}
    )
    assert sent.status_code == 422
    assert sent.json()["error"]["code"] == "review_pending"
    review = client.get(f"/api/decks/{deck_id}/review").json()
    assert review["state"] == "review"
    assert review["matchups"] == 1


def test_review_survives_restart(
    client: TestClient,
    library: services.core.Library,
    text_export: Callable[..., str],
    tmp_path: Path,
) -> None:
    deck_id = _pending(text_export, client)
    with TestClient(create_app(tmp_path / "no-web"), base_url=BASE_URL) as again:
        review = again.get(f"/api/decks/{deck_id}/review").json()
    assert review["state"] == "review"
    assert len(review["causes"]) >= 1


def test_choose_all_and_apply(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = _pending(text_export, client)
    review = client.get(f"/api/decks/{deck_id}/review").json()
    cause = review["causes"][0]
    row = cause["rows"][0]
    chosen = client.put(
        f"/api/decks/{deck_id}/review/choice",
        json={"ref": cause["ref"], "plan": row["plan"], "choice": "follow"},
    ).json()
    assert chosen["causes"][0]["rows"][0]["chosen"] == "follow"
    every = client.put(
        f"/api/decks/{deck_id}/review/choice-all",
        json={"ref": cause["ref"], "choice": "follow"},
    )
    assert every.status_code == 200
    done = client.post(f"/api/decks/{deck_id}/review/apply").json()
    assert done["pending"] is False
    assert client.get(f"/api/decks/{deck_id}").json()["review_pending"] is False


def test_discard_drops_the_review(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = _pending(text_export, client)
    assert client.delete(f"/api/decks/{deck_id}/review").status_code == 204
    assert client.get(f"/api/decks/{deck_id}").json()["review_pending"] is False
    assert client.get(f"/api/decks/{deck_id}/review").status_code == 404


def test_no_review_is_not_found(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    assert client.get(f"/api/decks/{deck_id}/review").status_code == 404


def test_a_sync_waiting_for_a_loadout_pick_says_so(
    client: TestClient,
    library: services.core.Library,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deck_id = import_new(text_export())
    monkeypatch.setattr(services, "review_view", lambda _deck_id: None)
    monkeypatch.setattr(services, "pending_pick", lambda _deck_id: object())
    review = client.get(f"/api/decks/{deck_id}/review").json()
    assert review["state"] == "needs_pick"
    assert review["can_apply"] is False


def test_review_errors_have_their_own_codes(
    client: TestClient,
    library: services.core.Library,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deck_id = import_new(text_export())

    def incomplete(_deck_id: int) -> None:
        raise ReviewIncompleteError

    def unreadable(_deck_id: int) -> None:
        raise PendingUnreadableError

    monkeypatch.setattr(services, "apply_review", incomplete)
    sent = client.post(f"/api/decks/{deck_id}/review/apply")
    assert (sent.status_code, sent.json()["error"]["code"]) == (
        409,
        "review_incomplete",
    )
    monkeypatch.setattr(services, "review_view", unreadable)
    sent = client.get(f"/api/decks/{deck_id}/review")
    assert (sent.status_code, sent.json()["error"]["code"]) == (
        409,
        "review_unreadable",
    )


def test_clearing_a_fix_round_trips(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = _pending(text_export, client)
    sent = client.put(
        f"/api/decks/{deck_id}/review/fix",
        json={"rule_id": "none", "card": {"name": "Sink Below", "pitch": 1}},
    )
    assert sent.status_code == 200
    assert sent.json()["state"] == "review"


def _gusto(text_export: Callable[..., str]) -> str:
    return text_export().replace(
        "3x Sink Below (red)", "3x Sink Below (red)\n1x Violent Gusto (red)"
    )


def test_core_toggle_in_the_review(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    tab = services.matchups_tab(deck_id)
    assert tab is not None
    create_matchup(deck_id, tab.not_started[0].hero)
    staged = _stage(client, deck_id, _gusto(text_export))
    client.post(f"/api/decks/{deck_id}/update/confirm", json={"draft": staged["draft"]})
    gusto = {"name": "Violent Gusto", "pitch": 1}

    review = client.get(f"/api/decks/{deck_id}/review").json()

    assert [(row["card"], row["core"]) for row in review["core"]] == [(gusto, True)]
    off = client.put(
        f"/api/decks/{deck_id}/review/core", json={"card": gusto, "core": False}
    ).json()
    assert off["core"][0]["core"] is False
    other = client.put(
        f"/api/decks/{deck_id}/review/core",
        json={"card": {"name": "Sink Below", "pitch": 1}, "core": True},
    )
    assert other.status_code == 422
    assert client.post(f"/api/decks/{deck_id}/review/apply").status_code == 200
