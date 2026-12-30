"""Tests of serving the built web app (``api/web.py``)."""

from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient

from fab_sideboard_companion.api import web
from fab_sideboard_companion.api.app import create_app
from fab_sideboard_companion.api.web import NOT_BUILT

if TYPE_CHECKING:
    from collections.abc import Iterator

PAGE = "<!doctype html><title>App</title>"


@pytest.fixture
def built(tmp_path: Path) -> Iterator[TestClient]:
    """Return a client of an app whose web app is built; a secret lies beside it."""
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(PAGE, encoding="utf-8")
    (dist / "assets" / "app.js").write_text("export {};", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    with TestClient(create_app(dist), base_url="http://127.0.0.1") as client:
        yield client


@pytest.mark.parametrize("path", ["/", "/decks", "/decks/1/matchups", "/index.html"])
def test_every_screen_gets_the_page(built: TestClient, path: str) -> None:
    answer = built.get(path)
    assert answer.status_code == 200
    assert answer.text == PAGE
    assert answer.headers["content-type"].startswith("text/html")


def test_scripts_are_served_as_scripts(built: TestClient) -> None:
    answer = built.get("/assets/app.js")
    assert answer.status_code == 200
    assert answer.headers["content-type"].startswith("text/javascript")


@pytest.mark.parametrize("path", ["/api/nope", "/api", "/assets/nope.js"])
def test_unknown_api_calls_and_assets_are_errors(built: TestClient, path: str) -> None:
    answer = built.get(path)
    assert answer.status_code == 404
    assert answer.json()["error"]["code"] == "http_404"


def test_a_wrong_method_is_still_refused(built: TestClient) -> None:
    answer = built.post("/api/decks")
    assert answer.status_code == 405
    assert answer.headers["allow"] == "GET, HEAD"


def test_files_outside_the_build_are_never_served(built: TestClient) -> None:
    for path in ("/..%2fsecret.txt", "/%2e%2e/secret.txt", "/..%5csecret.txt"):
        assert "secret" not in built.get(path).text


def test_an_app_not_built_says_so(client: TestClient) -> None:
    for path in ("/", "/decks"):
        answer = client.get(path)
        assert answer.status_code == 404
        assert answer.json()["error"]["message"] == NOT_BUILT
    assert client.get("/api/status").status_code == 200


def test_a_checkout_serves_web_dist_and_an_install_the_bundled_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkout = tmp_path / "repo"
    monkeypatch.setattr(web, "checkout_root", lambda: checkout)
    assert web.default_dist() == checkout / "web" / "dist"
    monkeypatch.setattr(web, "checkout_root", lambda: None)
    assert web.default_dist().name == "webapp"
    assert web.default_dist().parent == Path(web.__file__).parent
