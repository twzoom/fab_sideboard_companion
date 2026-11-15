"""Tests for the card data fetch script (no network: downloads are faked)."""

import datetime as dt
import functools
import hashlib
import importlib.util
from pathlib import Path

import httpx
import pytest

from fab_sideboard_companion.cards.database import (
    CARD_FILE,
    HASH_FILE,
    CardDatabase,
    installed_version,
)

SCRIPT = Path(__file__).parents[2] / "scripts" / "fetch_cards.py"
_spec = importlib.util.spec_from_file_location("fetch_cards", SCRIPT)
assert _spec is not None
assert _spec.loader is not None
fetch_cards = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fetch_cards)

FIXTURES = Path(__file__).parents[1] / "fixtures"
CONTENT = (FIXTURES / "cards_sample.csv").read_bytes()
DIGEST = hashlib.sha256(CONTENT).hexdigest()
TODAY = dt.date(2026, 11, 15)
VERSION = f"vault-2026-11-15-{DIGEST[:8]}"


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


@pytest.fixture
def cards_dir(tmp_path: Path) -> Path:
    """Return a ``data/cards`` folder holding the sample legality snapshot."""
    snapshot = (FIXTURES / "legality_sample.json").read_bytes()
    (tmp_path / "legality").mkdir()
    (tmp_path / "legality" / "vault.json").write_bytes(snapshot)
    digest = hashlib.sha256(snapshot).hexdigest()
    pointer = f"{digest}  legality/vault.json\n"
    (tmp_path / "legality.sha256").write_text(pointer, encoding="utf-8")
    return tmp_path


def test_url_is_the_vault_download() -> None:
    assert fetch_cards.URL.startswith("https://")
    assert fetch_cards.URL.endswith("/public_card_data.csv")


def test_fetch_writes_data_hash_and_version(cards_dir: Path) -> None:
    get = FakeGet()
    version, count = fetch_cards.fetch(cards_dir, get, TODAY)
    assert get.urls == [fetch_cards.URL]
    assert version == VERSION
    assert (cards_dir / VERSION / CARD_FILE).read_bytes() == CONTENT
    hashes = (cards_dir / VERSION / HASH_FILE).read_text(encoding="utf-8")
    assert hashes == f"{DIGEST}  {CARD_FILE}\n"
    assert installed_version(cards_dir) == VERSION
    database = CardDatabase.load(VERSION, base_dir=cards_dir)
    assert count == len(database) > 60


def test_same_data_keeps_its_version(cards_dir: Path) -> None:
    fetch_cards.fetch(cards_dir, FakeGet(), TODAY)
    version, _ = fetch_cards.fetch(cards_dir, FakeGet(), dt.date(2026, 12, 1))
    assert version == VERSION
    assert [path.name for path in cards_dir.glob("vault-*")] == [VERSION]


def test_new_data_gets_a_new_version_and_keeps_the_old(cards_dir: Path) -> None:
    fetch_cards.fetch(cards_dir, FakeGet(), TODAY)
    newer = CONTENT + CONTENT.split(b"\n", 2)[1] + b"\n"  # one printing more
    version, _ = fetch_cards.fetch(cards_dir, FakeGet(newer), dt.date(2026, 12, 1))
    digest = hashlib.sha256(newer).hexdigest()
    assert version == f"vault-2026-12-01-{digest[:8]}"
    assert installed_version(cards_dir) == version
    assert (cards_dir / VERSION / CARD_FILE).is_file()


def test_corrupt_earlier_copy_is_not_reused(cards_dir: Path) -> None:
    fetch_cards.fetch(cards_dir, FakeGet(), TODAY)
    (cards_dir / VERSION / CARD_FILE).write_bytes(CONTENT[:-5])
    version, _ = fetch_cards.fetch(cards_dir, FakeGet(), TODAY)
    assert version == VERSION
    assert (cards_dir / VERSION / CARD_FILE).read_bytes() == CONTENT


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"name,pitch\nSink Below,1\n", "header"),
        (b"\xff\xfe", "not UTF-8"),
        (CONTENT.replace(b",kano,en,", b",kano-2,en,"), "not in the legality"),
    ],
)
def test_unusable_data_writes_nothing(
    cards_dir: Path, content: bytes, message: str
) -> None:
    with pytest.raises(fetch_cards.FetchError, match=message):
        fetch_cards.fetch(cards_dir, FakeGet(content), TODAY)
    assert not list(cards_dir.glob("vault-*"))
    assert not (cards_dir / "VERSION").exists()


def test_download_sends_a_plain_user_agent() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"data")

    client = functools.partial(httpx.Client, transport=httpx.MockTransport(handler))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "Client", client)
        assert fetch_cards.download("https://example.invalid/x.csv") == b"data"
    assert seen[0].headers["User-Agent"] == fetch_cards.USER_AGENT
    assert "Mozilla" not in fetch_cards.USER_AGENT


def test_download_wraps_http_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(_client: httpx.Client, url: str) -> httpx.Response:
        msg = "offline"
        raise httpx.ConnectError(msg, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.Client, "get", fail)
    with pytest.raises(fetch_cards.FetchError, match="could not download"):
        fetch_cards.download("https://example.invalid/public_card_data.csv")


def test_main_reports_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail() -> tuple[str, int]:
        msg = "boom"
        raise fetch_cards.FetchError(msg)

    monkeypatch.setattr(fetch_cards, "fetch", fail)
    assert fetch_cards.main() == 1
    assert "fetch_cards: boom" in capsys.readouterr().err


def test_main_reports_version_and_card_count(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(fetch_cards, "fetch", lambda: (VERSION, 71))
    assert fetch_cards.main() == 0
    assert f"{VERSION}: 71 cards" in capsys.readouterr().out
