"""Tests of deleting a deck and downloading its PDF."""

from typing import TYPE_CHECKING

from fab_sideboard_companion import services
from fab_sideboard_companion.pdf.render import SheetPdf
from tests.services.services_helpers import import_new

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest
    from fastapi.testclient import TestClient


def _fake_pdf(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_make(*_args: object) -> SheetPdf:
        return SheetPdf(b"%PDF fake", 1)

    monkeypatch.setattr(services.pdf_export, "load_weasyprint", lambda: None)
    monkeypatch.setattr(services.pdf_export, "make_pdf", fake_make)


def test_delete_deck(
    client: TestClient, library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    assert client.delete(f"/api/decks/{deck_id}").status_code == 204
    assert client.get("/api/decks").json() == []
    again = client.delete(f"/api/decks/{deck_id}")
    assert (again.status_code, again.json()["error"]["code"]) == (404, "deck_not_found")


def test_pdf_download(
    client: TestClient,
    library: services.core.Library,
    matchup_deck: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_pdf(monkeypatch)
    services.create_matchup(matchup_deck, "Bravo, Star of the Show")
    found = client.get(f"/api/decks/{matchup_deck}/pdf")
    assert found.status_code == 200
    assert found.headers["content-type"] == "application/pdf"
    assert found.content == b"%PDF fake"
    assert "attachment" in found.headers["content-disposition"]


def test_pdf_unicode_file_name(
    client: TestClient,
    library: services.core.Library,
    matchup_deck: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_pdf(monkeypatch)
    services.create_matchup(matchup_deck, "Bravo, Star of the Show")
    services.rename_deck(matchup_deck, "Déjà vu ✓")
    found = client.get(f"/api/decks/{matchup_deck}/pdf")
    assert found.status_code == 200
    assert "filename*=UTF-8''" in found.headers["content-disposition"]


def test_pdf_nothing_to_print(
    client: TestClient,
    library: services.core.Library,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_pdf(monkeypatch)
    deck_id = import_new(text_export())
    found = client.get(f"/api/decks/{deck_id}/pdf")
    assert found.status_code == 422
    assert found.json()["error"]["code"] == "nothing_to_print"


def test_pdf_unavailable(
    client: TestClient,
    library: services.core.Library,
    matchup_deck: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken() -> None:
        raise OSError

    monkeypatch.setattr(services.pdf_export, "load_weasyprint", broken)
    services.create_matchup(matchup_deck, "Bravo, Star of the Show")
    found = client.get(f"/api/decks/{matchup_deck}/pdf")
    assert found.status_code == 503
    assert found.json()["error"]["code"] == "pdf_unavailable"
