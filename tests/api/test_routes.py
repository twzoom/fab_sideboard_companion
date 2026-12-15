"""Tests of the routes: status, the deck list and one deck."""

from typing import TYPE_CHECKING

from fab_sideboard_companion import services
from fab_sideboard_companion.cards.database import CardDatabase, CardDataMissingError
from fab_sideboard_companion.services import review_db
from fab_sideboard_companion.services.core import db_path
from fab_sideboard_companion.services.options import AppOptions
from tests.services.services_helpers import import_new

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import pytest
    from fastapi.testclient import TestClient

DORINTHEA = "Dorinthea Ironsong"


def test_decks_lists_the_saved_decks(
    client: TestClient,
    library: services.core.Library,
    text_export: Callable[..., str],
) -> None:
    first = import_new(text_export(name="First"))
    second = import_new(text_export(name="Second"))
    found = client.get("/api/decks")
    assert found.status_code == 200
    rows = found.json()
    assert {row["deck_id"] for row in rows} == {first, second}
    assert {row["name"] for row in rows} == {"First", "Second"}
    assert set(rows[0]) == {
        "deck_id",
        "name",
        "hero",
        "format",
        "modified",
        "review_pending",
        "pitch_counts",
    }
    assert rows[0]["hero"] == DORINTHEA
    assert rows[0]["format"] == "CC"
    assert rows[0]["review_pending"] is False


def test_decks_is_empty_without_decks(
    client: TestClient, library: services.core.Library
) -> None:
    found = client.get("/api/decks")
    assert (found.status_code, found.json()) == (200, [])


def test_deck_shows_the_view(
    client: TestClient,
    library: services.core.Library,
    text_export: Callable[..., str],
) -> None:
    deck_id = import_new(text_export())
    found = client.get(f"/api/decks/{deck_id}")
    assert found.status_code == 200
    deck = found.json()
    assert (deck["deck_id"], deck["name"], deck["problem"]) == (
        deck_id,
        "Test deck",
        None,
    )
    assert deck["card_db_version"] == "sample-1"
    assert deck["metrics"]
    assert all(set(m) == {"label", "value", "caption"} for m in deck["metrics"])
    assert deck["flags"]
    assert {"level", "code", "message", "subject", "fingerprint"} == set(
        deck["flags"][0]
    )
    lines = [line for zone in deck["zones"] for line in zone["lines"]]
    keys = {(line["key"]["name"], line["key"]["pitch"]) for line in lines}
    assert ("Talishar, the Lost Prince", 0) in keys  # pitch 0 is sent, not dropped
    assert ("Sink Below", 1) in keys
    assert {"label", "total", "lines"} == set(deck["zones"][0])


def test_unreadable_deck_has_its_problem(
    client: TestClient,
    library: services.core.Library,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    text_export: Callable[..., str],
) -> None:
    deck_id = import_new(text_export())
    fewer = CardDatabase(
        {c.key: c for c in db if c.key.name != DORINTHEA}, version="v2"
    )
    monkeypatch.setattr(
        services.core, "library", lambda: services.core.Library(library.engine, fewer)
    )
    monkeypatch.setattr(services.core, "apply_card_data", lambda: None)
    found = client.get(f"/api/decks/{deck_id}")
    assert found.status_code == 200
    assert "can't be read with the card data v2" in found.json()["problem"]
    assert found.json()["zones"] == []


def test_status_names_the_test_database(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, library: services.core.Library
) -> None:
    services.core.use_options(AppOptions(test_db=True))
    found = client.get("/api/status")
    assert found.status_code == 200
    status = found.json()
    assert status["database"] == review_db.TEST
    assert status["path"] == str(db_path())
    assert (status["note"], status["backup"], status["problem"]) == (None, None, None)
    assert status["card_data"] == "sample-1"


def test_status_names_the_copy_and_its_note(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    library: services.core.Library,
) -> None:
    copy = tmp_path / "copy.db"
    monkeypatch.setattr(
        services.core,
        "test_db_choice",
        lambda: review_db.Choice(review_db.COPY, copy, "a note"),
    )
    status = client.get("/api/status").json()
    assert (status["database"], status["path"], status["note"]) == (
        review_db.COPY,
        str(copy),
        "a note",
    )


def _missing() -> None:
    msg = "No card data: run the fetch command"
    raise CardDataMissingError(msg)


def test_status_reports_a_problem(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, library: services.core.Library
) -> None:
    monkeypatch.setattr(services.core, "load_card_data", _missing)
    found = client.get("/api/status")
    assert found.status_code == 200
    problem = found.json()["problem"]
    assert problem["code"] == "card_data"
    assert problem["message"] == "No card data: run the fetch command"
    assert set(problem) == {"code", "title", "message", "hint", "backup", "missing"}


def test_decks_answer_503_with_the_problem(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, library: services.core.Library
) -> None:
    monkeypatch.setattr(services.core, "load_card_data", _missing)
    for path in ("/api/decks", "/api/decks/1"):
        found = client.get(path)
        assert found.status_code == 503
        assert found.json() == {
            "error": {
                "code": "card_data",
                "message": "The card data can't be loaded.",
            }
        }


def test_icons_need_no_database(client: TestClient) -> None:
    found = client.get("/api/icons")
    assert found.status_code == 200
    body = found.json()
    assert body["view_box"] == "0 0 512 512"
    assert body["fallback"] in body["paths"]
    assert {"head", "sword", "hands"} <= set(body["paths"])
    assert all(body["paths"].values())
