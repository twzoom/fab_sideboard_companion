"""Tests for the card data fetch script (no network: downloads are faked)."""

import datetime as dt
import functools
import hashlib
import importlib.util
import json
from pathlib import Path
from typing import TYPE_CHECKING

import httpx
import pytest

from fab_sideboard_companion.cards.database import (
    CARD_FILE,
    HASH_FILE,
    LEGALITY_FILE,
    CardDatabase,
    hash_file_content,
    installed_version,
)
from fab_sideboard_companion.cards.policy import POLICY_URL, PROMOS_URL
from fab_sideboard_companion.cards.products import PRODUCTS_URL
from fab_sideboard_companion.domain.enums import Format

if TYPE_CHECKING:
    from collections.abc import Callable

SCRIPT = Path(__file__).parents[2] / "scripts" / "fetch_cards.py"
_spec = importlib.util.spec_from_file_location("fetch_cards", SCRIPT)
assert _spec is not None
assert _spec.loader is not None
fetch_cards = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fetch_cards)

FIXTURES = Path(__file__).parents[1] / "fixtures"
CONTENT = (FIXTURES / "cards_sample.csv").read_bytes()
LEGALITY = (FIXTURES / "legality_sample.json").read_bytes()
POLICY_HTML = (FIXTURES / "policy" / "card_legality_policy.html").read_bytes()
PROMOS_HTML = (FIXTURES / "policy" / "special_use_promos.html").read_bytes()
SUMS = hash_file_content({CARD_FILE: CONTENT, LEGALITY_FILE: LEGALITY})
DIGEST = hashlib.sha256(SUMS).hexdigest()
TODAY = dt.date(2026, 11, 15)
VERSION = f"vault-2026-11-15-{DIGEST[:8]}"
PAGE_2 = f"{PRODUCTS_URL}?page=2&page_size=1000"


def _products_pages(*extra: dict[str, str | None]) -> dict[str, bytes]:
    """Return the sample's release dates as two products pages.

    Plus a French product without a date and the ``extra`` products.
    """
    dates = json.loads(LEGALITY)["release_dates"]
    products = [
        {"product_name": name, "printed_language": "en", "release_date": date}
        for name, date in dates.items()
    ]
    products.append(
        {"product_name": "Dynasty [FR]", "printed_language": "fr", "release_date": None}
    )
    products.extend(extra)
    half = len(products) // 2
    count = len(products)
    first = {"count": count, "next": PAGE_2, "results": products[:half]}
    second = {"count": count, "next": None, "results": products[half:]}
    return {
        PRODUCTS_URL: json.dumps(first).encode(),
        PAGE_2: json.dumps(second).encode(),
    }


class FakeGet:
    """Stands in for ``download``; records the URLs it was asked for."""

    def __init__(self, **changes: bytes) -> None:
        """Serve the sample files; ``changes`` replace some by URL name."""
        self.pages = {
            fetch_cards.URL: CONTENT,
            POLICY_URL: POLICY_HTML,
            PROMOS_URL: PROMOS_HTML,
            **_products_pages(),
        }
        names = {"csv": fetch_cards.URL, "policy": POLICY_URL, "promos": PROMOS_URL}
        names |= {"products": PRODUCTS_URL, "products_2": PAGE_2}
        for name, content in changes.items():
            self.pages[names[name]] = content
        self.urls: list[str] = []

    def __call__(self, url: str) -> bytes:
        """Record ``url`` and return its canned content."""
        self.urls.append(url)
        return self.pages[url]


class Sleeps:
    """Records the waits instead of sleeping."""

    def __init__(self) -> None:
        """Start with no waits."""
        self.seconds: list[float] = []

    def __call__(self, seconds: float) -> None:
        """Record one wait."""
        self.seconds.append(seconds)


def _fetch(
    cards_dir: Path, get: FakeGet | None = None, today: dt.date = TODAY
) -> tuple[str, int]:
    return fetch_cards.fetch(cards_dir, get or FakeGet(), today, Sleeps())


def test_urls() -> None:
    assert fetch_cards.URL.startswith("https://")
    assert fetch_cards.URL.endswith("/public_card_data.csv")
    assert POLICY_URL.startswith("https://fabtcg.com/")
    assert PROMOS_URL.startswith("https://fabtcg.com/")
    assert PRODUCTS_URL.startswith("https://api.cardvault.fabtcg.com/")


def test_fetch_writes_data_legality_hash_and_version(tmp_path: Path) -> None:
    get = FakeGet()
    sleeps = Sleeps()
    version, count = fetch_cards.fetch(tmp_path, get, TODAY, sleeps)
    assert get.urls == [fetch_cards.URL, POLICY_URL, PROMOS_URL, PRODUCTS_URL, PAGE_2]
    assert sleeps.seconds == [fetch_cards.PRODUCT_PAGE_DELAY]
    assert version == VERSION
    assert (tmp_path / VERSION / CARD_FILE).read_bytes() == CONTENT
    # The parsed lists, not the HTML: what the sample pages and dates say.
    assert (tmp_path / VERSION / LEGALITY_FILE).read_bytes() == LEGALITY
    assert (tmp_path / VERSION / HASH_FILE).read_bytes() == SUMS
    assert installed_version(tmp_path) == VERSION
    database = CardDatabase.load(VERSION, base_dir=tmp_path)
    assert count == len(database) > 60


def test_same_data_keeps_its_version(tmp_path: Path) -> None:
    _fetch(tmp_path)
    version, _ = _fetch(tmp_path, today=dt.date(2026, 12, 1))
    assert version == VERSION
    assert [path.name for path in tmp_path.glob("vault-*")] == [VERSION]


def test_new_data_gets_a_new_version_and_keeps_the_old(tmp_path: Path) -> None:
    _fetch(tmp_path)
    newer = CONTENT + CONTENT.split(b"\n", 2)[1] + b"\n"  # one printing more
    version, _ = _fetch(tmp_path, FakeGet(csv=newer), dt.date(2026, 12, 1))
    assert version.startswith("vault-2026-12-01-")
    assert version != VERSION.replace("2026-11-15", "2026-12-01")
    assert installed_version(tmp_path) == version
    assert (tmp_path / VERSION / CARD_FILE).is_file()


def test_a_new_ban_alone_gets_a_new_version(tmp_path: Path) -> None:
    """Same CSV, changed policy page: the version hash covers legality too."""
    _fetch(tmp_path)
    banned = POLICY_HTML.replace(
        b"<li>Ball Lightning</li>", b"<li>Ball Lightning</li><li>Sink Below</li>", 1
    )
    version, _ = _fetch(tmp_path, FakeGet(policy=banned))
    assert version != VERSION
    db = CardDatabase.load(version, base_dir=tmp_path)
    assert db.by_name("Sink Below")[0].banned[Format.CC]
    assert (tmp_path / version / CARD_FILE).read_bytes() == CONTENT


def test_an_unrelated_new_product_keeps_the_version(tmp_path: Path) -> None:
    """Only products the card data names go into ``legality.json``."""
    _fetch(tmp_path)
    new = {"product_name": "Set 99", "printed_language": "en", "release_date": None}
    pages = _products_pages(new)
    get = FakeGet(products=pages[PRODUCTS_URL], products_2=pages[PAGE_2])
    version, _ = _fetch(tmp_path, get, dt.date(2026, 12, 1))
    assert version == VERSION
    assert [path.name for path in tmp_path.glob("vault-*")] == [VERSION]


@pytest.mark.parametrize("listed", [True, False])
def test_a_product_without_a_date_makes_its_cards_unreleased(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], *, listed: bool
) -> None:
    """Owner 2026-11-17: never a fetch failure; the card's date is unknown.

    A product the list names without a date is quiet; one it doesn't name at
    all is reported and kept apart in ``unlisted_products``.
    """
    renamed = CONTENT.replace(b",Dynasty,", b",Dynasty II,")
    undated = {"product_name": "Dynasty II", "printed_language": "en"}
    pages = _products_pages(undated | {"release_date": None}) if listed else {}
    get = FakeGet(csv=renamed)
    get.pages |= pages
    version, _ = _fetch(tmp_path, get)
    legality = json.loads((tmp_path / version / LEGALITY_FILE).read_bytes())
    assert legality["release_dates"]["Dynasty II"] is None
    assert "Dynasty" not in legality["release_dates"]
    assert legality["unlisted_products"] == ([] if listed else ["Dynasty II"])
    notice = capsys.readouterr().err
    assert ("notice" in notice) is not listed
    assert listed or "doesn't name 1 products of the card data" in notice
    assert listed or notice.rstrip().endswith(": Dynasty II")
    db = CardDatabase.load(version, base_dir=tmp_path)
    undated_cards = [card for card in db if card.release_date is None]
    assert undated_cards  # cards printed only in Dynasty
    assert not any(card.released_by(dt.date.max) for card in undated_cards)


def test_corrupt_earlier_copy_is_not_reused(tmp_path: Path) -> None:
    _fetch(tmp_path)
    (tmp_path / VERSION / CARD_FILE).write_bytes(CONTENT[:-5])
    version, _ = _fetch(tmp_path)
    assert version == VERSION
    assert (tmp_path / VERSION / CARD_FILE).read_bytes() == CONTENT


def _products_page(count: int, next_url: str | None) -> bytes:
    return json.dumps({"count": count, "next": next_url, "results": []}).encode()


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"csv": b"name,pitch\nSink Below,1\n"}, "header"),
        ({"csv": b"\xff\xfe"}, "not UTF-8"),
        ({"policy": b"\xff\xfe"}, "card-legality-policy/ is not UTF-8"),
        (
            {"policy": POLICY_HTML.replace(b">Silver Age</h1>", b">Silver</h1>")},
            "card legality policy page: no 'Silver Age' section",
        ),
        (
            {"promos": PROMOS_HTML.replace(b"Fabric of Spring", b"Fabric of Nothing")},
            "does not load: special use promos page: 'Fabric of Nothing' matches no",
        ),
        ({"products": b"{}"}, "products page .* is not in the expected format"),
        ({"products_2": _products_page(3, None)}, "says 3 products but has"),
        (
            {"products_2": _products_page(1, "https://example.invalid/products/")},
            "links to an unexpected page: https://example.invalid",
        ),
        ({"products_2": _products_page(1, PRODUCTS_URL)}, "unexpected page"),
    ],
)
def test_unusable_data_writes_nothing(
    tmp_path: Path, changes: dict[str, bytes], message: str
) -> None:
    with pytest.raises(fetch_cards.FetchError, match=message):
        _fetch(tmp_path, FakeGet(**changes))
    assert not list(tmp_path.glob("vault-*"))
    assert not (tmp_path / "VERSION").exists()


def test_too_many_products_pages_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fetch_cards, "MAX_PRODUCT_PAGES", 1)
    with pytest.raises(fetch_cards.FetchError, match="more than 1 pages"):
        fetch_cards.fetch_products(FakeGet(), Sleeps())


def _mock_client(
    handler: Callable[[httpx.Request], httpx.Response],
) -> functools.partial[httpx.Client]:
    return functools.partial(httpx.Client, transport=httpx.MockTransport(handler))


def test_download_headers_per_site() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"data")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "Client", _mock_client(handler))
        assert fetch_cards.download(fetch_cards.URL) == b"data"
        assert fetch_cards.download(PRODUCTS_URL) == b"data"
        assert fetch_cards.download(POLICY_URL) == b"data"
    assert seen[0].headers["User-Agent"] == fetch_cards.USER_AGENT
    assert "Mozilla" not in fetch_cards.USER_AGENT
    assert seen[1].headers["User-Agent"] == fetch_cards.USER_AGENT
    # fabtcg.com answers 403 to plain clients (owner allowed a browser's).
    assert seen[2].headers["User-Agent"].startswith("Mozilla/5.0")
    assert seen[2].headers["Accept"].startswith("text/html")


def test_download_retries_with_backoff() -> None:
    answers = [503, 429, 200]
    sleeps = Sleeps()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(answers.pop(0), content=b"data", request=request)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "Client", _mock_client(handler))
        assert fetch_cards.download(PRODUCTS_URL, sleep=sleeps) == b"data"
    assert sleeps.seconds == [fetch_cards.BACKOFF, 2 * fetch_cards.BACKOFF]


def test_download_gives_up_after_the_retries() -> None:
    sleeps = Sleeps()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, request=request)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "Client", _mock_client(handler))
        with pytest.raises(fetch_cards.FetchError, match="could not download"):
            fetch_cards.download(PRODUCTS_URL, sleep=sleeps)
    assert len(sleeps.seconds) == fetch_cards.RETRIES


def test_download_does_not_retry_a_refusal() -> None:
    sleeps = Sleeps()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, request=request)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "Client", _mock_client(handler))
        with pytest.raises(fetch_cards.FetchError, match=r"fabtcg.com refused"):
            fetch_cards.download(POLICY_URL, sleep=sleeps)
        with pytest.raises(fetch_cards.FetchError) as info:
            fetch_cards.download(PRODUCTS_URL, sleep=sleeps)
    assert "fabtcg.com refused" not in str(info.value)
    assert sleeps.seconds == []


def test_download_wraps_connection_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(_client: httpx.Client, url: str) -> httpx.Response:
        msg = "offline"
        raise httpx.ConnectError(msg, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.Client, "get", fail)
    sleeps = Sleeps()
    with pytest.raises(fetch_cards.FetchError, match="could not download"):
        fetch_cards.download(fetch_cards.URL, sleep=sleeps)
    assert len(sleeps.seconds) == fetch_cards.RETRIES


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
