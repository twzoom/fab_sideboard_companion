"""Tests of the heroes' art routes."""

import io
from typing import TYPE_CHECKING
from urllib.parse import quote

from PIL import Image

from fab_sideboard_companion import services
from fab_sideboard_companion.cards.database import CardDataMissingError
from fab_sideboard_companion.domain import hero_focus
from fab_sideboard_companion.fetch.hero_art import art_file_name
from fab_sideboard_companion.services import hero_art

if TYPE_CHECKING:
    from pathlib import Path

    import pytest
    from fastapi.testclient import TestClient

DORINTHEA = "Dorinthea Ironsong"
GRAVY = "Gravy Bones, Shipwrecked Looter"


def _art_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *heroes: str) -> Path:
    folder = tmp_path / "hero-art"
    folder.mkdir()
    for hero in heroes:
        out = io.BytesIO()
        Image.new("RGB", (8, 6), "red").save(out, "WEBP")
        (folder / art_file_name(hero)).write_bytes(out.getvalue())
    monkeypatch.setattr(hero_art, "_folder", lambda: folder)
    return folder


def test_list_has_only_heroes_with_art(
    client: TestClient,
    library: services.core.Library,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(hero_focus.HERO_FOCUS, GRAVY, (0.2, 0.4))
    monkeypatch.delitem(hero_focus.HERO_FOCUS, DORINTHEA, raising=False)
    _art_folder(tmp_path, monkeypatch, DORINTHEA, GRAVY, "Not A Hero At All")
    found = client.get("/api/heroes/art").json()
    assert found == [
        {
            "hero": DORINTHEA,
            "x": hero_focus.DEFAULT_FOCUS[0],
            "y": hero_focus.DEFAULT_FOCUS[1],
        },
        {"hero": GRAVY, "x": 0.2, "y": 0.4},
    ]


def test_list_is_empty_without_art(
    client: TestClient,
    library: services.core.Library,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(hero_art, "_folder", lambda: tmp_path / "missing")
    assert client.get("/api/heroes/art").json() == []


def test_image(
    client: TestClient,
    library: services.core.Library,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = _art_folder(tmp_path, monkeypatch, DORINTHEA)
    found = client.get(f"/api/heroes/art/{quote(DORINTHEA)}")
    assert found.status_code == 200
    assert found.headers["content-type"] == "image/webp"
    assert "max-age" in found.headers["cache-control"]
    assert found.content == (folder / art_file_name(DORINTHEA)).read_bytes()


def test_name_with_comma(
    client: TestClient,
    library: services.core.Library,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _art_folder(tmp_path, monkeypatch, GRAVY)
    assert client.get(f"/api/heroes/art/{quote(GRAVY)}").status_code == 200


def test_unknown_is_404(
    client: TestClient,
    library: services.core.Library,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _art_folder(tmp_path, monkeypatch, DORINTHEA)  # Kano has none
    for hero in ("Kano", "Nobody At All", "dorinthea ironsong", "Sink Below"):
        found = client.get(f"/api/heroes/art/{quote(hero)}")
        assert found.status_code == 404, hero
        assert found.json()["error"]["code"] == "http_404"


def test_name_is_not_a_path(
    client: TestClient,
    library: services.core.Library,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = _art_folder(tmp_path, monkeypatch, DORINTHEA)
    (tmp_path / "secret.webp").write_bytes(b"secret")
    for hero in ("..%2Fsecret.webp", "%2e%2e/secret", f"..%5C{folder.name}"):
        found = client.get(f"/api/heroes/art/{hero}")
        assert found.status_code == 404, hero
        assert found.content != b"secret"  # the file next to the art folder


def test_routes_during_a_startup_problem(
    client: TestClient,
    library: services.core.Library,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing() -> None:
        msg = "No card data: run the fetch command"
        raise CardDataMissingError(msg)

    monkeypatch.setattr(services.core, "load_card_data", missing)
    assert client.get("/api/heroes/art").status_code == 503
    assert client.get(f"/api/heroes/art/{quote(DORINTHEA)}").status_code == 503


def test_name_with_a_slash(
    client: TestClient,
    library: services.core.Library,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``Dash I/O`` is a hero: the server decodes ``%2F`` before it routes."""
    art = tmp_path / "art.webp"
    art.write_bytes(b"art")
    asked: list[str] = []

    def found(hero: str) -> Path:
        asked.append(hero)
        return art

    monkeypatch.setattr(services, "hero_art_file", found)
    assert client.get("/api/heroes/art/Dash%20I%2FO").content == b"art"
    assert asked == ["Dash I/O"]
