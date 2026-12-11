"""Tests of the import routes: the drop box check and the import of a new deck."""

import base64
from dataclasses import replace
from typing import TYPE_CHECKING

from fab_sideboard_companion import services
from fab_sideboard_companion.domain.enums import Format
from tests.services.services_helpers import SWAP

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest
    from fastapi.testclient import TestClient

    from fab_sideboard_companion.importers import ParsedExports
    from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup

PDF_BYTES = b"%PDF-1.4 not a real one"


def _paste(text: str) -> dict[str, object]:
    return {"text": text, "size": len(text.encode())}


def _file(name: str, data: bytes) -> dict[str, object]:
    return {"name": name, "size": len(data), "data": base64.b64encode(data).decode()}


def _patch_pdf(monkeypatch: pytest.MonkeyPatch, parsed: ParsedExports) -> None:
    """Make the box's text export read as ``parsed`` (a real pdf needs card data)."""
    monkeypatch.setattr(services.importing, "parse_items", lambda _items: parsed)


def test_check_keeps_the_latest_of_a_kind(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    first, second = text_export(name="First"), text_export(name="Second")
    found = client.post(
        "/api/imports/check",
        json={"entries": [_paste(first), _file("deck.txt", second.encode())]},
    )
    assert found.status_code == 200
    body = found.json()
    assert body["problems"] == []
    assert [(i["kind"], i["name"], i["entry"]) for i in body["items"]] == [
        ("text", "deck.txt", 1)
    ]


def test_check_says_what_it_refused(
    client: TestClient, library: services.core.Library
) -> None:
    found = client.post(
        "/api/imports/check", json={"entries": [_file("notes.docx", b"hello")]}
    )
    assert found.status_code == 200
    assert found.json()["items"] == []
    assert "notes.docx" in found.json()["problems"][0]


def test_import_text_creates_a_deck(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    found = client.post(
        "/api/imports", json={"entries": [_paste(text_export(name="Fresh"))]}
    )
    assert found.status_code == 200
    body = found.json()
    assert body["deck_name"] == "Fresh"
    assert body["matchups"] == "none_in_export"
    assert body["matchups_created"] == 0
    decks = client.get("/api/decks").json()
    assert [d["deck_id"] for d in decks] == [body["deck_id"]]


def test_import_twice_makes_two_decks(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    entries = [_paste(text_export())]
    for _ in range(2):
        assert client.post("/api/imports", json={"entries": entries}).status_code == 200
    assert len(client.get("/api/decks").json()) == 2


def test_import_both_inputs(
    client: TestClient,
    library: services.core.Library,
    monkeypatch: pytest.MonkeyPatch,
    text_export: Callable[..., str],
    matchup_pdf: Callable[..., ParsedExports],
) -> None:
    _patch_pdf(monkeypatch, matchup_pdf())
    found = client.post(
        "/api/imports",
        json={
            "entries": [_paste(text_export()), _file("deck list.pdf", PDF_BYTES)],
            "format": "CC",
        },
    )
    assert found.status_code == 200


def test_import_pdf_matchups_imported(
    client: TestClient,
    library: services.core.Library,
    monkeypatch: pytest.MonkeyPatch,
    matchup_pdf: Callable[..., ParsedExports],
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    parsed = matchup_pdf(
        matchup_block("Bravo", *SWAP), matchup_block("Zzz unclear name", *SWAP)
    )
    _patch_pdf(monkeypatch, parsed)
    found = client.post(
        "/api/imports",
        json={"entries": [_file("deck list.pdf", PDF_BYTES)], "format": "CC"},
    )
    assert found.status_code == 200
    body = found.json()
    assert body["matchups"] == "imported"
    assert body["matchups_created"] == 2
    assert body["unclear_names"] == 1
    assert body["unsided_cards"] >= 0


def test_import_without_matchups_in_the_pdf(
    client: TestClient,
    library: services.core.Library,
    monkeypatch: pytest.MonkeyPatch,
    matchup_pdf: Callable[..., ParsedExports],
) -> None:
    _patch_pdf(monkeypatch, matchup_pdf())
    found = client.post(
        "/api/imports",
        json={"entries": [_file("deck list.pdf", PDF_BYTES)], "format": "CC"},
    )
    assert found.json()["matchups"] == "none_in_export"


def test_import_asks_for_the_format(
    client: TestClient,
    library: services.core.Library,
    monkeypatch: pytest.MonkeyPatch,
    matchup_pdf: Callable[..., ParsedExports],
) -> None:
    _patch_pdf(monkeypatch, matchup_pdf())
    entries = [_file("deck list.pdf", PDF_BYTES)]
    asked = client.post("/api/imports", json={"entries": entries})
    assert asked.status_code == 409
    error = asked.json()["error"]
    assert error["code"] == "format_needed"
    assert set(error["options"]) == {Format.CC, Format.LL}
    assert client.get("/api/decks").json() == []
    answered = client.post("/api/imports", json={"entries": entries, "format": "LL"})
    assert answered.status_code == 200
    assert client.get("/api/decks").json()[0]["format"] == "LL"


def test_import_with_a_wrong_format_is_refused(
    client: TestClient,
    library: services.core.Library,
    monkeypatch: pytest.MonkeyPatch,
    matchup_pdf: Callable[..., ParsedExports],
) -> None:
    _patch_pdf(monkeypatch, matchup_pdf())
    found = client.post(
        "/api/imports",
        json={"entries": [_file("deck list.pdf", PDF_BYTES)], "format": "SAGE"},
    )
    assert found.status_code == 422
    assert found.json()["error"]["code"] == "import_failed"
    assert client.get("/api/decks").json() == []


def test_import_refusals_never_echo_the_input(
    client: TestClient, library: services.core.Library
) -> None:
    private = "Name: Secret Person 12345"
    found = client.post("/api/imports", json={"entries": [_paste(private)]})
    assert found.status_code == 422
    assert found.json()["error"]["code"] == "import_failed"
    assert "12345" not in found.text
    bad = client.post(
        "/api/imports", json={"entries": [{"size": "x", "text": private}]}
    )
    assert bad.status_code == 422
    assert "12345" not in bad.text


def test_import_of_an_empty_box_is_refused(
    client: TestClient, library: services.core.Library
) -> None:
    found = client.post("/api/imports", json={"entries": []})
    assert found.status_code == 422
    assert found.json()["error"]["code"] == "import_failed"


def test_import_of_an_unreadable_name_is_refused(
    client: TestClient, library: services.core.Library
) -> None:
    found = client.post(
        "/api/imports", json={"entries": [_file("notes.docx", b"hello")]}
    )
    assert found.status_code == 422
    assert "notes.docx" in found.json()["error"]["message"]


def test_import_pdf_matchups_waiting(
    client: TestClient,
    library: services.core.Library,
    monkeypatch: pytest.MonkeyPatch,
    matchup_pdf: Callable[..., ParsedExports],
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    _patch_pdf(monkeypatch, matchup_pdf(matchup_block("Bravo", *SWAP)))
    real = services.importing.confirm_sync

    def held(*args: object, **kwargs: object) -> object:
        return replace(real(*args, **kwargs), matchups=None)  # type: ignore[arg-type]

    monkeypatch.setattr(services.importing, "confirm_sync", held)
    found = client.post(
        "/api/imports",
        json={"entries": [_file("deck list.pdf", PDF_BYTES)], "format": "CC"},
    )
    assert found.json()["matchups"] == "waiting"
    assert found.json()["matchups_created"] == 0


def test_two_refusals_are_each_said_once(
    client: TestClient, library: services.core.Library
) -> None:
    found = client.post(
        "/api/imports",
        json={"entries": [_file("a.docx", b"x"), _file("b.docx", b"x")]},
    )
    message = found.json()["error"]["message"]
    assert message.count("a.docx") == 1
    assert message.count("b.docx") == 1
