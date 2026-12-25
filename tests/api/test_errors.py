"""Tests of the one error shape."""

from typing import Annotated

import pytest
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.testclient import TestClient

from fab_sideboard_companion import services
from fab_sideboard_companion.api.app import create_app
from fab_sideboard_companion.api.errors import INTERNAL_MESSAGE
from fab_sideboard_companion.api.routes import MAX_ID, drafts
from fab_sideboard_companion.services.drafts import DraftStore
from fab_sideboard_companion.store.repo import NoDeckVersionError
from tests.api.conftest import BASE_URL
from tests.services.services_helpers import (
    BRAVO_NAME,
    DORINTHEA,
    SINK,
    create_matchup,
    lose_cards,
)

# Module level: ruff sees the route's annotations as read at runtime (``pyproject.toml``).
drafts_router = APIRouter()


@drafts_router.get("/api/drafts/{draft_id}")
def read_draft(draft_id: str, store: Annotated[DraftStore, Depends(drafts)]) -> str:
    """Return a text draft (no route of the app keeps drafts yet)."""
    return store.get(draft_id, str)


@drafts_router.get("/api/conflict")
def conflict() -> None:
    """Raise an ``HTTPException`` whose detail is not text."""
    raise HTTPException(status.HTTP_409_CONFLICT, detail={"why": "taken"})


def _error(body: dict[str, dict[str, object]]) -> dict[str, object]:
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message"}
    assert isinstance(body["error"]["message"], str)
    return body["error"]


@pytest.mark.parametrize(
    ("method", "path", "expected", "code"),
    [
        ("get", "/api/decks/99", 404, "deck_not_found"),
        ("get", "/api/decks/abc", 422, "invalid_request"),
        ("get", f"/api/decks/{MAX_ID + 1}", 422, "invalid_request"),
        ("get", "/api/nothing", 404, "http_404"),
        ("post", "/api/decks", 405, "http_405"),
    ],
)
@pytest.mark.usefixtures("library")
def test_every_error_has_the_same_shape(
    client: TestClient,
    method: str,
    path: str,
    expected: int,
    code: str,
) -> None:
    answer = client.request(method.upper(), path)
    assert answer.status_code == expected
    assert _error(answer.json())["code"] == code
    if expected == 405:
        assert answer.headers["allow"] == "GET"


def test_unknown_error_hides_its_details(
    monkeypatch: pytest.MonkeyPatch,
    library: services.core.Library,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def fail() -> None:
        msg = "secret detail"
        raise RuntimeError(msg)

    monkeypatch.setattr(services, "list_decks", fail)
    with TestClient(
        create_app(), base_url=BASE_URL, raise_server_exceptions=False
    ) as client:
        answer = client.get("/api/decks")
    assert answer.status_code == 500
    assert _error(answer.json()) == {
        "code": "internal_error",
        "message": INTERNAL_MESSAGE,
    }
    assert "secret detail" not in answer.text
    assert "secret detail" in caplog.text


def test_invalid_request_does_not_echo_the_input(
    client: TestClient, library: services.core.Library
) -> None:
    answer = client.get("/api/decks/not-an-id-SECRET")
    assert answer.status_code == 422
    error = _error(answer.json())
    assert "SECRET" not in answer.text
    assert "deck_id" in str(error["message"])


def test_missing_draft_is_a_404() -> None:
    app = create_app()
    app.include_router(drafts_router)
    with TestClient(app, base_url=BASE_URL) as client:
        answer = client.get("/api/drafts/nope")
    assert answer.status_code == 404
    assert _error(answer.json())["code"] == "draft_not_found"


def test_http_error_detail_is_sent_as_text() -> None:
    app = create_app()
    app.include_router(drafts_router)
    with TestClient(app, base_url=BASE_URL) as client:
        answer = client.get("/api/conflict")
    assert answer.status_code == 409
    assert _error(answer.json()) == {"code": "http_409", "message": "{'why': 'taken'}"}


def test_a_deck_without_its_hero_in_the_card_data_is_unreadable(
    monkeypatch: pytest.MonkeyPatch,
    library: services.core.Library,
    client: TestClient,
    matchup_deck: int,
) -> None:
    create_matchup(matchup_deck, BRAVO_NAME)
    lose_cards(monkeypatch, library, DORINTHEA)
    base = f"/api/decks/{matchup_deck}"
    plan = {"hero": BRAVO_NAME, "kind": "plain", "name": ""}
    sink = {"card": SINK.name, "pitch": SINK.pitch.value}
    locked = {"name": SINK.name, "pitch": SINK.pitch.value, "locked": True}
    calls = {
        "tags/core": ("PUT", locked),
        "groups": ("POST", {"name": "slow", "heroes": [BRAVO_NAME]}),
        "matchup/copies": ("PUT", {**sink, "plan": plan, "count": 1}),
        "shared-swaps": ("POST", {**sink, "plans": [plan], "change": 1}),
    }
    for tail, (method, body) in calls.items():
        answer = client.request(method, f"{base}/{tail}", json=body)
        error = _error(answer.json())
        assert (answer.status_code, error["code"]) == (409, "deck_unreadable"), tail
        assert "Deck page" in str(error["message"])


def test_a_deck_without_a_version_is_unreadable(
    monkeypatch: pytest.MonkeyPatch, library: services.core.Library, client: TestClient
) -> None:
    def fail() -> None:
        msg = "Deck 1 has no saved version"
        raise NoDeckVersionError(msg)

    monkeypatch.setattr(services, "list_decks", fail)
    answer = client.get("/api/decks")
    assert answer.status_code == 409
    assert _error(answer.json())["code"] == "deck_unreadable"
