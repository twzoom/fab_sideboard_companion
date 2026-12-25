"""Tests of the origin check of the writing calls."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

DISMISS = "/api/card-data/dismiss"


@pytest.mark.parametrize("origin", ["https://evil.example", "null", "http://[broken"])
def test_a_post_without_a_body_from_another_site_is_refused(
    monkeypatch: pytest.MonkeyPatch, client: TestClient, origin: str
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(services, "dismiss_card_update", lambda: calls.append("x"))

    answer = client.post(DISMISS, headers={"Origin": origin})

    assert answer.status_code == 403
    assert answer.json()["error"]["code"] == "foreign_origin"
    assert calls == []


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Origin": "http://127.0.0.1"},
        {"Origin": "http://localhost:5173"},  # the Vite dev server
    ],
)
@pytest.mark.usefixtures("library")
def test_the_app_itself_may_write(client: TestClient, headers: dict[str, str]) -> None:
    assert client.post(DISMISS, headers=headers).is_success


@pytest.mark.usefixtures("library")
def test_every_writing_route_checks_the_origin(client: TestClient) -> None:
    paths = client.get("/api/openapi.json").json()["paths"]
    writing = [
        (method, path)
        for path, methods in paths.items()
        for method in methods
        if method in {"post", "put", "patch", "delete"}
    ]
    assert writing
    for method, path in writing:
        address = path.replace("{deck_id}", "1").replace("{rule_id}", "x")
        answer = client.request(
            method.upper(), address, headers={"Origin": "https://evil.example"}
        )
        assert answer.status_code == 403, (method, path)


@pytest.mark.usefixtures("library")
def test_reading_is_not_checked(client: TestClient) -> None:
    # A foreign page can't read the answer: there are no CORS headers.
    answer = client.get("/api/decks", headers={"Origin": "https://evil.example"})
    assert answer.status_code == 200
    assert "access-control-allow-origin" not in answer.headers
