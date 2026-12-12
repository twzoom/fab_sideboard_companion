"""Tests of the print routes: settings, preview, counts and the statistics list."""

from typing import TYPE_CHECKING

from fab_sideboard_companion import services
from fab_sideboard_companion.pdf.render import SheetPdf
from fab_sideboard_companion.pdf.settings import PdfPitch, PdfSettings
from fab_sideboard_companion.services.core import PDF_UNAVAILABLE_MESSAGE
from tests.services.services_helpers import create_matchup

if TYPE_CHECKING:
    import pytest
    from fastapi.testclient import TestClient

BRAVO = "Bravo, Star of the Show"


def _fake_pdf(
    monkeypatch: pytest.MonkeyPatch, seen: list[PdfSettings] | None = None
) -> None:
    def fake_make(_sheets: object, settings: PdfSettings, _info: object) -> SheetPdf:
        if seen is not None:
            seen.append(settings)
        return SheetPdf(b"%PDF fake", 1)

    monkeypatch.setattr(services.pdf_export, "load_weasyprint", lambda: None)
    monkeypatch.setattr(services.pdf_export, "make_pdf", fake_make)


def test_settings_default_save_and_reset(
    client: TestClient, library: services.core.Library
) -> None:
    found = client.get("/api/pdf-settings").json()
    assert found["font_pt"] == 8
    assert found["pitch"] == "text"
    assert found["needs_attention"] is True
    changed = found | {"columns": 2, "pitch": "number", "needs_attention": False}
    saved = client.put("/api/pdf-settings", json=changed)
    assert saved.status_code == 200
    assert saved.json() == changed
    assert services.pdf_settings().pitch is PdfPitch.NUMBER
    assert client.get("/api/pdf-settings").json() == changed
    reset = client.delete("/api/pdf-settings")
    assert reset.json() == found
    assert services.pdf_settings() == PdfSettings.defaults()


def test_settings_out_of_range_is_refused(
    client: TestClient, library: services.core.Library
) -> None:
    good = client.get("/api/pdf-settings").json()
    for bad in ({"columns": 9}, {"font_pt": 2}, {"pitch": "blobs"}, {"extra": 1}):
        found = client.put("/api/pdf-settings", json=good | bad)
        assert found.status_code == 422, bad
    assert services.pdf_settings() == PdfSettings.defaults()


def test_preview_uses_body_settings(
    client: TestClient,
    library: services.core.Library,
    matchup_deck: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[PdfSettings] = []
    _fake_pdf(monkeypatch, seen)
    create_matchup(matchup_deck, BRAVO)
    body = client.get("/api/pdf-settings").json() | {"columns": 1, "pitch": "dots"}
    found = client.post(f"/api/decks/{matchup_deck}/pdf-preview", json=body)
    assert found.status_code == 200
    assert found.headers["content-type"] == "application/pdf"
    assert found.headers["content-disposition"] == "inline"
    assert found.content == b"%PDF fake"
    assert [(s.columns, s.pitch) for s in seen] == [(1, PdfPitch.DOTS)]
    # Nothing is saved.
    assert services.pdf_settings() == PdfSettings.defaults()


def test_preview_invalid_settings_and_nothing_to_print(
    client: TestClient,
    library: services.core.Library,
    matchup_deck: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_pdf(monkeypatch)
    good = client.get("/api/pdf-settings").json()
    url = f"/api/decks/{matchup_deck}/pdf-preview"
    assert client.post(url, json=good | {"columns": 0}).status_code == 422
    empty = client.post(url, json=good)
    assert (empty.status_code, empty.json()["error"]["code"]) == (
        422,
        "nothing_to_print",
    )


def test_preview_reports_missing_libraries(
    client: TestClient,
    library: services.core.Library,
    matchup_deck: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse() -> None:
        raise OSError

    monkeypatch.setattr(services.pdf_export, "load_weasyprint", refuse)
    create_matchup(matchup_deck, BRAVO)
    body = client.get("/api/pdf-settings").json()
    found = client.post(f"/api/decks/{matchup_deck}/pdf-preview", json=body)
    assert (found.status_code, found.json()["error"]["code"]) == (
        503,
        "pdf_unavailable",
    )


def test_print_view_counts_and_libraries(
    client: TestClient,
    library: services.core.Library,
    matchup_deck: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_pdf(monkeypatch)
    create_matchup(matchup_deck, BRAVO)
    found = client.get(f"/api/decks/{matchup_deck}/print").json()
    assert (found["matchups"], found["archived"]) == (1, 0)
    assert found["message"] is None
    assert found["unavailable"] is None

    def refuse() -> None:
        raise OSError

    monkeypatch.setattr(services.pdf_export, "load_weasyprint", refuse)
    missing = client.get(f"/api/decks/{matchup_deck}/print").json()
    assert missing["unavailable"] == PDF_UNAVAILABLE_MESSAGE


def test_print_view_unknown_deck(
    client: TestClient, library: services.core.Library
) -> None:
    assert client.get("/api/decks/999/print").status_code == 404


def test_stat_tags_add_move_remove(
    client: TestClient, library: services.core.Library, matchup_deck: int
) -> None:
    url = f"/api/decks/{matchup_deck}/pdf-stats"
    start = client.get(url).json()
    assert start["rows"] == []
    tags = [option["tag"] for option in start["options"]][:2]
    assert len(tags) == 2
    for tag in tags:
        assert client.post(url, json={"tag": tag}).status_code == 200
    rows = client.get(url).json()["rows"]
    assert [row["tag"] for row in rows] == tags
    moved = client.put(f"{url}/order", json={"tag": tags[1], "index": 0}).json()
    assert [row["tag"] for row in moved["rows"]] == [tags[1], tags[0]]
    removed = client.delete(url, params={"tag": tags[1]}).json()
    assert [row["tag"] for row in removed["rows"]] == [tags[0]]


def test_stat_tag_errors_are_refused(
    client: TestClient, library: services.core.Library, matchup_deck: int
) -> None:
    url = f"/api/decks/{matchup_deck}/pdf-stats"
    unknown = client.post(url, json={"tag": "no such tag"})
    assert (unknown.status_code, unknown.json()["error"]["code"]) == (422, "refused")
    missing = client.put(f"{url}/order", json={"tag": "no such tag", "index": 0})
    assert missing.status_code == 422


def test_stat_tag_index_out_of_range_is_refused(
    client: TestClient, library: services.core.Library, matchup_deck: int
) -> None:
    url = f"/api/decks/{matchup_deck}/pdf-stats"
    tag = client.get(url).json()["options"][0]["tag"]
    client.post(url, json={"tag": tag})
    found = client.put(f"{url}/order", json={"tag": tag, "index": 5})
    assert (found.status_code, found.json()["error"]["code"]) == (422, "refused")
