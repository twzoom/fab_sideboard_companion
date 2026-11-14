"""Tests for the OCR model fetch script (no network: downloads are faked)."""

import hashlib
import importlib.util
from pathlib import Path

import httpx
import pytest

from fab_sideboard_companion.importers.fabrary.name_images import (
    MODEL_POINTER,
    OCR_DIR,
    pinned_model,
)

SCRIPT = Path(__file__).parents[2] / "scripts" / "fetch_ocr_model.py"
_spec = importlib.util.spec_from_file_location("fetch_ocr_model", SCRIPT)
assert _spec is not None
assert _spec.loader is not None
fetch_ocr_model = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fetch_ocr_model)

CONTENT = b"a tiny stand-in for eng.traineddata"
CONTENT_SHA = hashlib.sha256(CONTENT).hexdigest()


class FakeGet:
    """Stands in for ``download``; records the URLs it was asked for."""

    def __init__(self, content: bytes = CONTENT) -> None:
        """Serve ``content`` for every URL."""
        self.content = content
        self.urls: list[str] = []

    def __call__(self, url: str) -> bytes:
        """Record ``url`` and return the canned content."""
        self.urls.append(url)
        return self.content


def _pinned(directory: Path, sha256: str = CONTENT_SHA) -> Path:
    (directory / MODEL_POINTER).write_text(f"{sha256}  eng.traineddata\n")
    return directory


def test_url_names_the_pinned_commit() -> None:
    assert (
        "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/"
        f"{fetch_ocr_model.COMMIT}/"
    ) == fetch_ocr_model.URL
    assert len(fetch_ocr_model.COMMIT) == 40


def test_fetch_downloads_then_keeps_the_model(tmp_path: Path) -> None:
    get = FakeGet()
    target = fetch_ocr_model.fetch(_pinned(tmp_path), get)
    assert target == tmp_path / "eng.traineddata"
    assert target.read_bytes() == CONTENT
    assert get.urls == [fetch_ocr_model.URL + "eng.traineddata"]
    fetch_ocr_model.fetch(tmp_path, get)
    assert len(get.urls) == 1  # current: not downloaded again


def test_fetch_replaces_a_corrupt_model(tmp_path: Path) -> None:
    (tmp_path / "eng.traineddata").write_bytes(b"corrupt")
    get = FakeGet()
    target = fetch_ocr_model.fetch(_pinned(tmp_path), get)
    assert target.read_bytes() == CONTENT
    assert len(get.urls) == 1


def test_hash_mismatch_writes_nothing(tmp_path: Path) -> None:
    with pytest.raises(fetch_ocr_model.FetchError, match="SHA-256 mismatch"):
        fetch_ocr_model.fetch(_pinned(tmp_path, "0" * 64), FakeGet())
    assert not (tmp_path / "eng.traineddata").exists()


def test_missing_pin_is_a_fetch_error(tmp_path: Path) -> None:
    get = FakeGet()
    with pytest.raises(fetch_ocr_model.FetchError, match=r"model\.sha256"):
        fetch_ocr_model.fetch(tmp_path, get)
    assert get.urls == []


def test_tracked_pin_and_licence() -> None:
    sha256, name = pinned_model()
    assert (len(sha256), name) == (64, "eng.traineddata")
    assert "Apache License" in (OCR_DIR / "LICENSE").read_text(encoding="utf-8")
    assert fetch_ocr_model.RELEASE in (OCR_DIR / "NOTICE").read_text(encoding="utf-8")


def test_download_wraps_http_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(_client: httpx.Client, url: str) -> httpx.Response:
        msg = "offline"
        raise httpx.ConnectError(msg, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.Client, "get", fail)
    with pytest.raises(fetch_ocr_model.FetchError, match="could not download"):
        fetch_ocr_model.download("https://example.invalid/eng.traineddata")


def test_main_reports_failure_and_success(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail() -> Path:
        msg = "boom"
        raise fetch_ocr_model.FetchError(msg)

    monkeypatch.setattr(fetch_ocr_model, "fetch", fail)
    assert fetch_ocr_model.main() == 1
    assert "fetch_ocr_model: boom" in capsys.readouterr().err
    monkeypatch.setattr(fetch_ocr_model, "fetch", lambda: tmp_path / "eng.traineddata")
    assert fetch_ocr_model.main() == 0
    assert "tessdata_fast 4.1.0" in capsys.readouterr().out
