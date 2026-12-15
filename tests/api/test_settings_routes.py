"""Tests of the settings routes: settings, aliases, card data and About."""

import subprocess
from typing import TYPE_CHECKING

from fab_sideboard_companion import services
from fab_sideboard_companion.cards.database import CardDataMissingError
from fab_sideboard_companion.domain.pitch_warning import PitchWarningSettings
from fab_sideboard_companion.services import JobProgress, fetch_runner
from fab_sideboard_companion.services.about import LSS_NOTICE
from fab_sideboard_companion.services.views.card_update_views import (
    CappedList,
    CardUpdateView,
    FlaggedDeckView,
)

if TYPE_CHECKING:
    import pytest
    from fastapi.testclient import TestClient


def test_settings_roundtrip(client: TestClient, library: services.core.Library) -> None:
    found = client.get("/api/settings").json()
    assert found["show_unreleased"] is True
    assert found["auto_archive"] is False
    assert found["blue"] == {"enabled": True, "threshold": 1}
    changed = found | {
        "show_unreleased": False,
        "auto_archive": True,
        "pitch_warning_enabled": False,
        "red": {"enabled": True, "threshold": 3},
    }
    saved = client.put("/api/settings", json=changed)
    assert saved.status_code == 200
    assert saved.json() == changed
    assert client.get("/api/settings").json() == changed
    assert services.show_unreleased() is False
    assert services.auto_archive() is True
    warning = services.pitch_warning()
    assert warning != PitchWarningSettings()
    assert warning.red.threshold == 3
    assert warning.enabled is False


def test_settings_refuses_a_bad_threshold(
    client: TestClient, library: services.core.Library
) -> None:
    good = client.get("/api/settings").json()
    for bad in (
        {"red": {"enabled": True, "threshold": 0}},
        {"blue": {"enabled": True, "threshold": "x"}},
        {"extra": 1},
    ):
        assert client.put("/api/settings", json=good | bad).status_code == 422, bad
    assert client.get("/api/settings").json() == good


def test_aliases(client: TestClient, library: services.core.Library) -> None:
    found = client.get("/api/aliases").json()
    assert found["options"]
    hero = found["options"][0]
    saved = client.post("/api/aliases", json={"hero": hero, "alias": "Nick"})
    assert saved.status_code == 200
    row = {"hero": hero, "aliases": ["Nick"], "selected": None, "in_card_data": True}
    assert row in saved.json()["rows"]
    chosen = client.put("/api/aliases/selected", json={"hero": hero, "alias": "Nick"})
    assert {**row, "selected": "Nick"} in chosen.json()["rows"]
    unknown = client.put("/api/aliases/selected", json={"hero": hero, "alias": "No"})
    assert unknown.status_code == 422
    gone = client.delete("/api/aliases", params={"hero": hero, "alias": "Nick"})
    assert gone.json() == found


def test_alias_refused_is_422(
    client: TestClient, library: services.core.Library
) -> None:
    before = client.get("/api/aliases").json()
    hero = before["options"][0]
    refused = client.post("/api/aliases", json={"hero": hero, "alias": "  "})
    assert refused.status_code == 422
    assert client.get("/api/aliases").json() == before


def _fake_fetch(monkeypatch: pytest.MonkeyPatch, code: int, after: str) -> None:
    installed = iter(("v1", after))
    monkeypatch.setattr(services.core, "installed_version", lambda: next(installed))
    monkeypatch.setattr(
        services.core,
        "run_fetch",
        lambda command: subprocess.CompletedProcess(
            command, code, "", "fetch_cards: x"
        ),
    )


def test_card_data_update_outcomes(
    client: TestClient,
    library: services.core.Library,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_fetch(monkeypatch, 0, "v2")
    done = client.post("/api/card-data/update").json()
    assert done["status"] == "updated"
    assert done["version"] == "v2"
    _fake_fetch(monkeypatch, 1, "v1")
    failed = client.post("/api/card-data/update").json()
    assert failed["status"] == "failed"
    assert failed["message"]


def test_card_data_update_refused_while_running(
    client: TestClient, library: services.core.Library
) -> None:
    assert services.core._FETCHING.acquire(blocking=False)
    try:
        busy = client.post("/api/card-data/update")
    finally:
        services.core._FETCHING.release()
    assert busy.status_code == 409
    assert busy.json()["error"]["code"] == "update_running"


def test_card_data_summary_dismiss_and_quiet(
    client: TestClient,
    library: services.core.Library,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert client.get("/api/card-data").json()["summary"] is None
    view = CardUpdateView(
        heading="Card data updated",
        caption="v1 → v2",
        new_heroes=CappedList(("Azalea",)),
        changes=CappedList(),
        flagged=(FlaggedDeckView(3, "Deck", CappedList(("Error: x",))),),
        unflagged=None,
        notes=(),
    )
    monkeypatch.setattr(services.core, "pending_card_update", lambda: view)
    monkeypatch.setattr(services, "pending_card_update", lambda: view)
    found = client.get("/api/card-data").json()
    assert found["version"]
    summary = found["summary"]
    assert summary["new_heroes"] == {"shown": ["Azalea"], "rest": []}
    assert summary["flagged"][0]["deck_id"] == 3
    assert client.post("/api/card-data/quiet").json() == {"lines": None}
    assert client.post("/api/card-data/dismiss").status_code == 204


def test_about_notice(client: TestClient) -> None:
    found = client.get("/api/about").json()
    assert found["notice"] == LSS_NOTICE
    assert found["notice"].startswith(
        "FaB Sideboard Companion is in no way affiliated with Legend Story Studios."
    )
    assert "game-icons.net" in found["credit"]
    assert found["art_credit"] == (
        "Hero art \N{COPYRIGHT SIGN} Legend Story Studios and its artists."
    )


def _missing() -> None:
    msg = "No card data: run the fetch command"
    raise CardDataMissingError(msg)


def test_routes_during_a_startup_problem(
    client: TestClient,
    library: services.core.Library,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(services.core, "load_card_data", _missing)
    assert client.get("/api/about").status_code == 200
    found = client.get("/api/card-data")
    assert found.status_code == 200
    assert found.json()["summary"] is None
    for method, path in (
        ("get", "/api/settings"),
        ("get", "/api/aliases"),
        ("post", "/api/card-data/dismiss"),
        ("post", "/api/card-data/quiet"),
    ):
        assert client.request(method, path).status_code == 503, path


def test_quiet_update_returns_its_lines(
    client: TestClient,
    library: services.core.Library,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lines = ("Card data updated", "now v2", "1 new hero")
    monkeypatch.setattr(services, "take_quiet_card_update", lambda: lines)
    assert client.post("/api/card-data/quiet").json() == {"lines": list(lines)}


def test_card_data_progress_is_idle_then_reports_the_running_job(
    client: TestClient,
) -> None:
    idle = client.get("/api/card-data/progress").json()
    assert idle == {
        "running": False,
        "job": None,
        "stage": None,
        "step": None,
        "total": None,
    }
    fetch_runner.set_progress(JobProgress("card_data", "Reading", 2, 9))
    try:
        busy = client.get("/api/card-data/progress").json()
    finally:
        fetch_runner.set_progress(None)
    assert busy == {
        "running": True,
        "job": "card_data",
        "stage": "Reading",
        "step": 2,
        "total": 9,
    }


def test_first_start_reports_missing_card_data_and_progress_while_fetching(
    client: TestClient,
    library: services.core.Library,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def never() -> None:
        msg = "no card data"
        raise CardDataMissingError(msg)

    monkeypatch.setattr(services.core, "load_card_data", never)
    assert client.get("/api/status").json()["problem"]["missing"] is True
    seen: list[dict[str, object]] = []

    def run(command: list[str]) -> subprocess.CompletedProcess[str]:
        fetch_runner.set_progress(JobProgress("card_data", "Downloading", None, None))
        seen.append(client.get("/api/card-data/progress").json())
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(services.core, "run_fetch", run)
    monkeypatch.setattr(services.core, "installed_version", iter(("", "v1")).__next__)
    assert client.post("/api/card-data/update").json()["status"] == "updated"
    assert seen[0]["stage"] == "Downloading"
    fetch_runner.set_progress(None)


def test_pdf_support_install_outcome_and_refusal(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    outcome = services.PdfSupportOutcome(installed=False, message="Restart the app.")
    monkeypatch.setattr(services, "install_pdf_support", lambda: outcome)
    done = client.post("/api/pdf-support/install")
    assert done.json() == {"installed": False, "message": "Restart the app."}

    def busy() -> services.PdfSupportOutcome:
        msg = "A download is already running."
        raise services.CardUpdateRunningError(msg)

    monkeypatch.setattr(services, "install_pdf_support", busy)
    refused = client.post("/api/pdf-support/install")
    assert refused.status_code == 409
