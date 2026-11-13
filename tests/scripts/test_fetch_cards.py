"""Tests for the card-database fetch script (no network: downloads are faked)."""

import hashlib
import importlib.util
import json
from pathlib import Path

import httpx
import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "fetch_cards.py"
_spec = importlib.util.spec_from_file_location("fetch_cards", SCRIPT)
assert _spec is not None
assert _spec.loader is not None
fetch_cards = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fetch_cards)

CONTENT = json.dumps([{"name": "Sink Below", "pitch": "1"}]).encode()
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


def test_url_pins_english_card_json_at_version() -> None:
    assert fetch_cards.URL.endswith(f"/{fetch_cards.VERSION}/json/english/card.json")


def test_fetch_writes_card_json_and_version(tmp_path: Path) -> None:
    get = FakeGet()
    target = fetch_cards.fetch(tmp_path, get, CONTENT_SHA)
    assert target == tmp_path / fetch_cards.VERSION / "card.json"
    assert target.read_bytes() == CONTENT
    version = (tmp_path / "VERSION").read_text(encoding="utf-8")
    assert version == f"{fetch_cards.VERSION}\n"
    assert get.urls == [fetch_cards.URL]


def test_fetch_skips_download_when_file_is_current(tmp_path: Path) -> None:
    fetch_cards.fetch(tmp_path, FakeGet(), CONTENT_SHA)
    get = FakeGet()
    fetch_cards.fetch(tmp_path, get, CONTENT_SHA)
    assert get.urls == []


def test_fetch_replaces_corrupt_file(tmp_path: Path) -> None:
    target = tmp_path / fetch_cards.VERSION / "card.json"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"[]")
    get = FakeGet()
    fetch_cards.fetch(tmp_path, get, CONTENT_SHA)
    assert get.urls == [fetch_cards.URL]
    assert target.read_bytes() == CONTENT


def test_hash_mismatch_writes_nothing(tmp_path: Path) -> None:
    with pytest.raises(fetch_cards.FetchError, match="SHA-256 mismatch"):
        fetch_cards.fetch(tmp_path, FakeGet(b"[]"), CONTENT_SHA)
    assert not any(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"not json", "not valid JSON"),
        (b'{"name": "x"}', "not a list"),
        (b"[1, 2]", "not a list"),
        (b'[{"pitch": "1"}]', "not a list"),
    ],
)
def test_verify_rejects_bad_shape(content: bytes, message: str) -> None:
    sha = hashlib.sha256(content).hexdigest()
    with pytest.raises(fetch_cards.FetchError, match=message):
        fetch_cards.verify(content, sha)


def test_verify_returns_card_count() -> None:
    assert fetch_cards.verify(CONTENT, CONTENT_SHA) == 1


def test_download_wraps_http_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(_client: httpx.Client, url: str) -> httpx.Response:
        msg = "offline"
        raise httpx.ConnectError(msg, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.Client, "get", fail)
    with pytest.raises(fetch_cards.FetchError, match="could not download"):
        fetch_cards.download("https://example.invalid/card.json")


@pytest.mark.parametrize("pin", [None, "garbage\n"])
def test_missing_or_bad_pin_is_a_fetch_error(tmp_path: Path, pin: str | None) -> None:
    """Without a usable card.sha256 the fetch fails cleanly, downloading nothing."""
    if pin is not None:
        (tmp_path / "card.sha256").write_text(pin)
    get = FakeGet()
    with pytest.raises(fetch_cards.FetchError, match=r"card\.sha256"):
        fetch_cards.fetch(tmp_path, get)
    assert get.urls == []


def test_fetch_reads_pin_from_cards_dir(tmp_path: Path) -> None:
    pin = f"{CONTENT_SHA}  {fetch_cards.VERSION}/card.json\n"
    (tmp_path / "card.sha256").write_text(pin)
    target = fetch_cards.fetch(tmp_path, FakeGet())
    assert target.read_bytes() == CONTENT


def test_pinned_sha256_reads_the_tracked_pin() -> None:
    sha = fetch_cards.pinned_sha256()
    assert len(sha) == len(CONTENT_SHA)
    assert int(sha, 16) >= 0


def test_main_reports_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail() -> Path:
        msg = "boom"
        raise fetch_cards.FetchError(msg)

    monkeypatch.setattr(fetch_cards, "fetch", fail)
    assert fetch_cards.main() == 1
    assert "fetch_cards: boom" in capsys.readouterr().err


def test_main_reports_card_count(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    target = tmp_path / "card.json"
    target.write_bytes(CONTENT)
    monkeypatch.setattr(fetch_cards, "fetch", lambda: target)
    assert fetch_cards.main() == 0
    assert "1 cards" in capsys.readouterr().out
