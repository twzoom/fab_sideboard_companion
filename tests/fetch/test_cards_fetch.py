"""Tests for the card data fetch script (no network: downloads are faked)."""

import datetime as dt
import functools
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING

import httpx
import pytest
from sqlalchemy.exc import OperationalError

from fab_sideboard_companion.cards import overrides as overrides_module, schema
from fab_sideboard_companion.cards.database import (
    CARD_FILE,
    HASH_FILE,
    LEGALITY_FILE,
    CardDatabase,
    hash_file_content,
    installed_version,
)
from fab_sideboard_companion.cards.legality import load_legality_data
from fab_sideboard_companion.cards.overrides import LegalityOverrides
from fab_sideboard_companion.cards.policy import POLICY_URL, PROMOS_URL
from fab_sideboard_companion.cards.products import (
    CHANGED_URL,
    PRODUCTS_URL,
    Product,
    ProductCache,
    merge_products,
    parse_product_cache,
)
from fab_sideboard_companion.cards.review import UnreviewedTerms
from fab_sideboard_companion.cards.schema import RawCard, parse_raw_cards
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Format, Pitch
from fab_sideboard_companion.fetch import cards_fetch as fetch_cards, hero_art
from fab_sideboard_companion.store import repo
from fab_sideboard_companion.store.db import (
    get_engine,
    get_session,
    open_library,
    resolve_db_path,
)
from tests.factories import NEW_TERMS_CARD, csv_with_new_terms

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping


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
CHANGED_2 = f"{CHANGED_URL}&page=2"
NEWEST = dt.datetime(2026, 11, 1, tzinfo=dt.UTC)
"""The last change of the sample's newest product."""


def _entry(
    product_id: str,
    name: str,
    date: str | None,
    updated: dt.datetime,
    language: str = "en",
) -> dict[str, str | None]:
    """Return one product as the API sends it."""
    return {
        "id": product_id,
        "updated_at": updated.isoformat(),
        "product_name": name,
        "printed_language": language,
        "release_date": date,
    }


def _sample_products() -> list[dict[str, str | None]]:
    """Return the sample's products, newest change first, ten days apart.

    The release dates of the sample plus a French product without a date.
    """
    dates = json.loads(LEGALITY)["release_dates"]
    named = [(name, date, "en") for name, date in dates.items()]
    named.append(("Dynasty [FR]", None, "fr"))
    return [
        _entry(f"id-{n}", name, date, NEWEST - dt.timedelta(days=10 * n), language)
        for n, (name, date, language) in enumerate(named)
    ]


def _page(
    products: list[dict[str, str | None]], count: int, next_url: str | None = None
) -> bytes:
    page = {"count": count, "next": next_url, "results": products}
    return json.dumps(page).encode()


def _two_pages(
    products: list[dict[str, str | None]], first: str, second: str
) -> dict[str, bytes]:
    half = len(products) // 2
    count = len(products)
    return {
        first: _page(products[:half], count, second),
        second: _page(products[half:], count),
    }


def _products_pages(*extra: dict[str, str | None]) -> dict[str, bytes]:
    """Return the sample products and ``extra`` ones as two pages of the list."""
    return _two_pages([*_sample_products(), *extra], PRODUCTS_URL, PAGE_2)


class FakeGet:
    """Stands in for ``download``; records the URLs it was asked for."""

    def __init__(self, **changes: bytes) -> None:
        """Serve the sample files; ``changes`` replace some by URL name."""
        self.pages = {
            fetch_cards.URL: CONTENT,
            POLICY_URL: POLICY_HTML,
            PROMOS_URL: PROMOS_HTML,
            **_products_pages(),
            **_two_pages(_sample_products(), CHANGED_URL, CHANGED_2),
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
) -> fetch_cards.FetchResult:
    return fetch_cards.fetch(cards_dir, get or FakeGet(), today, Sleeps())


def _result(database: CardDatabase | None = None) -> fetch_cards.FetchResult:
    """Return what a fetch of ``database`` (default: no cards) gives."""
    if database is None:
        database = CardDatabase({}, version=VERSION)
    return fetch_cards.FetchResult(VERSION, database, [], UnreviewedTerms())


def test_fetch_writes_data_legality_hash_and_version(tmp_path: Path) -> None:
    get = FakeGet()
    sleeps = Sleeps()
    version, fetched, raws, _ = fetch_cards.fetch(tmp_path, get, TODAY, sleeps)
    assert get.urls == [fetch_cards.URL, POLICY_URL, PROMOS_URL, PRODUCTS_URL, PAGE_2]
    assert sleeps.seconds == [fetch_cards.PRODUCT_PAGE_DELAY]
    assert version == VERSION
    assert (tmp_path / VERSION / CARD_FILE).read_bytes() == CONTENT
    # The parsed lists, not the HTML: what the sample pages and dates say.
    assert (tmp_path / VERSION / LEGALITY_FILE).read_bytes() == LEGALITY
    assert (tmp_path / VERSION / HASH_FILE).read_bytes() == SUMS
    assert installed_version(tmp_path) == VERSION
    # What the later steps use is what loading the installed files gives.
    database = CardDatabase.load(VERSION, base_dir=tmp_path)
    assert fetched.version == database.version
    assert list(fetched) == list(database)
    assert len(raws) > 60


def test_fetch_writes_the_living_legend_lists(tmp_path: Path) -> None:
    version = _fetch(tmp_path).version
    policy = load_legality_data(tmp_path / version / LEGALITY_FILE).policy
    assert [entry.name for entry in policy.ll_banned] == [
        "Aether Bindings of the Third Age",
        "Alluvion Constellas",
    ]
    assert [entry.name for entry in policy.ll_restricted] == [
        "Blood on Her Hands",
        "Fyendal\N{RIGHT SINGLE QUOTATION MARK}s Spring Tunic",
    ]
    db = CardDatabase.load(version, base_dir=tmp_path)
    assert db.by_name("Alluvion Constellas")[0].banned[Format.LL]
    assert db.by_name("Blood on Her Hands")[0].restricted[Format.LL]


def test_same_data_keeps_its_version(tmp_path: Path) -> None:
    _fetch(tmp_path)
    version = _fetch(tmp_path, today=dt.date(2026, 12, 1)).version
    assert version == VERSION
    assert [path.name for path in tmp_path.glob("vault-*")] == [VERSION]


def test_new_data_gets_a_new_version_and_keeps_the_old(tmp_path: Path) -> None:
    _fetch(tmp_path)
    newer = CONTENT + CONTENT.split(b"\n", 2)[1] + b"\n"  # one printing more
    version = _fetch(tmp_path, FakeGet(csv=newer), dt.date(2026, 12, 1)).version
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
    version = _fetch(tmp_path, FakeGet(policy=banned)).version
    assert version != VERSION
    db = CardDatabase.load(version, base_dir=tmp_path)
    assert db.by_name("Sink Below")[0].banned[Format.CC]
    assert (tmp_path / version / CARD_FILE).read_bytes() == CONTENT


def test_an_unrelated_new_product_keeps_the_version(tmp_path: Path) -> None:
    """Only products the card data names go into ``legality.json``."""
    _fetch(tmp_path)
    new = _entry("id-99", "Set 99", None, NEWEST)
    pages = _products_pages(new)
    get = FakeGet(products=pages[PRODUCTS_URL], products_2=pages[PAGE_2])
    version = _fetch(tmp_path, get, dt.date(2026, 12, 1)).version
    assert version == VERSION
    assert [path.name for path in tmp_path.glob("vault-*")] == [VERSION]


@pytest.mark.parametrize("listed", [True, False])
def test_a_product_without_a_date_makes_its_cards_unreleased(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], *, listed: bool
) -> None:
    """Owner decision: never a fetch failure; the card's date is unknown.

    A product the list names without a date is quiet; one it doesn't name at
    all is reported and kept apart in ``unlisted_products``.
    """
    renamed = CONTENT.replace(b",Dynasty,", b",Dynasty II,")
    undated = _entry("id-99", "Dynasty II", None, NEWEST)
    pages = _products_pages(undated) if listed else {}
    get = FakeGet(csv=renamed)
    get.pages |= pages
    version = _fetch(tmp_path, get).version
    legality = json.loads((tmp_path / version / LEGALITY_FILE).read_bytes())
    assert legality["release_dates"]["Dynasty II"] is None
    assert "Dynasty" not in legality["release_dates"]
    assert legality["unlisted_products"] == ([] if listed else ["Dynasty II"])
    notice = capsys.readouterr().err
    assert ("doesn't name" in notice) is not listed
    assert listed or "doesn't name 1 products of the card data" in notice
    assert listed or notice.rstrip().endswith(": Dynasty II")
    db = CardDatabase.load(version, base_dir=tmp_path)
    undated_cards = [card for card in db if card.release_date is None]
    assert undated_cards  # cards printed only in Dynasty
    assert not any(card.released_by(dt.date.max) for card in undated_cards)


def test_corrupt_earlier_copy_is_not_reused(tmp_path: Path) -> None:
    _fetch(tmp_path)
    (tmp_path / VERSION / CARD_FILE).write_bytes(CONTENT[:-5])
    version = _fetch(tmp_path).version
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


# --- Changed products and the cache ------------------------------------------


def _cache(products: list[dict[str, str | None]]) -> ProductCache:
    return parse_product_cache(json.dumps({"products": products}).encode())


def _names_and_dates(products: tuple[Product, ...]) -> dict[str, dt.date | None]:
    return {product.product_name: product.release_date for product in products}


def _day(days: int) -> dt.datetime:
    return NEWEST + dt.timedelta(days=days)


_OLD = [
    _entry("a", "Alpha", "2020-01-01", _day(0)),
    _entry("b", "Beta", "2021-01-01", _day(-10)),
    _entry("c", "Gamma", None, _day(-20)),
]
"""A small cache, newest change first."""


class ProductsGet:
    """Serves canned products pages; an exception value is raised."""

    def __init__(self, pages: Mapping[str, bytes | Exception]) -> None:
        """Serve ``pages``."""
        self.pages = pages
        self.urls: list[str] = []

    def __call__(self, url: str) -> bytes:
        """Record ``url`` and return or raise its canned answer."""
        self.urls.append(url)
        answer = self.pages[url]
        if isinstance(answer, Exception):
            raise answer
        return answer


def _refusal(status: int) -> Exception:
    """Return the ``FetchError`` ``download`` raises for an HTTP status."""
    request = httpx.Request("GET", CHANGED_URL)
    cause = httpx.HTTPStatusError(
        "refused", request=request, response=httpx.Response(status, request=request)
    )
    error = fetch_cards.FetchError("could not download the changes")
    error.__cause__ = cause
    return error


def test_changed_products_stop_at_the_cache() -> None:
    """The first page with an older product is the last one requested."""
    get = ProductsGet({CHANGED_URL: _page(_OLD[:2], 3, CHANGED_2)})
    sleeps = Sleeps()
    merged = fetch_cards.fetch_changed_products(get, _cache(_OLD), sleeps)
    assert get.urls == [CHANGED_URL]
    assert sleeps.seconds == []
    assert merged == _cache(_OLD).products


def test_changed_products_add_a_new_product() -> None:
    new = _entry("d", "Delta", "2027-01-01", _day(5))
    get = ProductsGet(
        {
            CHANGED_URL: _page([new, _OLD[0]], 4, CHANGED_2),
            CHANGED_2: _page(_OLD[1:2], 4, f"{CHANGED_URL}&page=3"),
        }
    )
    sleeps = Sleeps()
    merged = fetch_cards.fetch_changed_products(get, _cache(_OLD), sleeps)
    assert get.urls == [CHANGED_URL, CHANGED_2]
    assert sleeps.seconds == [fetch_cards.PRODUCT_PAGE_DELAY]
    assert _names_and_dates(merged)["Delta"] == dt.date(2027, 1, 1)
    assert len(merged) == 4


def test_changed_products_update_a_date() -> None:
    changed = _entry("c", "Gamma", "2027-02-01", _day(5))
    get = ProductsGet({CHANGED_URL: _page([changed, *_OLD[:2]], 3, CHANGED_2)})
    merged = fetch_cards.fetch_changed_products(get, _cache(_OLD), Sleeps())
    assert _names_and_dates(merged) == {
        "Alpha": dt.date(2020, 1, 1),
        "Beta": dt.date(2021, 1, 1),
        "Gamma": dt.date(2027, 2, 1),
    }


def test_changed_products_read_past_the_newest_cached_change() -> None:
    """A change just older than the cache's newest one, on page 2, is merged."""
    within = _day(0) - dt.timedelta(hours=12)
    late = _day(0) - dt.timedelta(hours=18)
    get = ProductsGet(
        {
            CHANGED_URL: _page(
                [_OLD[0], _entry("b", "Beta", "2021-01-01", within)], 3, CHANGED_2
            ),
            CHANGED_2: _page([_entry("c", "Gamma", "2027-03-01", late)], 3),
        }
    )
    merged = fetch_cards.fetch_changed_products(get, _cache(_OLD), Sleeps())
    assert get.urls == [CHANGED_URL, CHANGED_2]
    assert _names_and_dates(merged)["Gamma"] == dt.date(2027, 3, 1)


@pytest.mark.parametrize(
    "pages",
    [
        {CHANGED_URL: _page([_OLD[1], _OLD[0]], 3)},  # within a page
        {  # across pages
            CHANGED_URL: _page(_OLD[:1], 3, CHANGED_2),
            CHANGED_2: _page([_entry("b", "Beta", None, _day(1))], 3),
        },
    ],
)
def test_unsorted_changes_fall_back_to_full(pages: dict[str, bytes]) -> None:
    with pytest.raises(fetch_cards.FullFetchNeededError, match="not ordered"):
        fetch_cards.fetch_changed_products(ProductsGet(pages), _cache(_OLD), Sleeps())


@pytest.mark.parametrize("count", [2, 4])
def test_count_mismatch_falls_back_to_full(count: int) -> None:
    get = ProductsGet({CHANGED_URL: _page(_OLD[:2], count)})
    with pytest.raises(fetch_cards.FullFetchNeededError, match=f"says {count}"):
        fetch_cards.fetch_changed_products(get, _cache(_OLD), Sleeps())


def test_bad_next_link_falls_back_to_full() -> None:
    link = "https://example.invalid/products/"
    get = ProductsGet({CHANGED_URL: _page(_OLD[:1], 3, link)})
    with pytest.raises(fetch_cards.FullFetchNeededError, match="unexpected page"):
        fetch_cards.fetch_changed_products(get, _cache(_OLD), Sleeps())
    assert get.urls == [CHANGED_URL]


def test_repeated_page_falls_back_to_full() -> None:
    get = ProductsGet({CHANGED_URL: _page(_OLD[:1], 3, CHANGED_URL)})
    with pytest.raises(fetch_cards.FullFetchNeededError, match="unexpected page"):
        fetch_cards.fetch_changed_products(get, _cache(_OLD), Sleeps())
    assert get.urls == [CHANGED_URL]


def test_page_limit_falls_back_to_full(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fetch_cards, "MAX_PRODUCT_PAGES", 1)
    get = ProductsGet({CHANGED_URL: _page(_OLD[:1], 3, CHANGED_2)})
    with pytest.raises(fetch_cards.FullFetchNeededError, match="more than 1 pages"):
        fetch_cards.fetch_changed_products(get, _cache(_OLD), Sleeps())


@pytest.mark.parametrize("status", [400, 403, 404])
def test_refused_ordering_falls_back_to_full(status: int) -> None:
    get = ProductsGet({CHANGED_URL: _refusal(status)})
    with pytest.raises(fetch_cards.FullFetchNeededError, match="could not download"):
        fetch_cards.fetch_changed_products(get, _cache(_OLD), Sleeps())


@pytest.mark.parametrize("status", [429, 503])
def test_a_retryable_failure_fails_the_walk(status: int) -> None:
    get = ProductsGet({CHANGED_URL: _refusal(status)})
    with pytest.raises(fetch_cards.FetchError, match="could not download"):
        fetch_cards.fetch_changed_products(get, _cache(_OLD), Sleeps())


def test_an_empty_cache_falls_back_to_full() -> None:
    get = ProductsGet({})
    with pytest.raises(fetch_cards.FullFetchNeededError, match="empty"):
        fetch_cards.fetch_changed_products(get, _cache([]), Sleeps())


def test_last_page_without_older_product_finishes() -> None:
    """No older product before the last page: finish, then check the count."""
    new = _entry("d", "Delta", None, _day(5))
    get = ProductsGet({CHANGED_URL: _page([new, _OLD[0]], 4)})
    merged = fetch_cards.fetch_changed_products(get, _cache(_OLD), Sleeps())
    assert len(merged) == 4


def _write_cache(cards_dir: Path, products: list[dict[str, str | None]]) -> Path:
    path = cards_dir / fetch_cards.PRODUCTS_CACHE_FILE
    path.write_text(json.dumps({"products": products}), encoding="utf-8")
    return path


def _product_requests(get: FakeGet) -> list[str]:
    return [url for url in get.urls if url.startswith(PRODUCTS_URL)]


def test_conflicting_merged_dates_fall_back_to_full(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A stale cache entry gives a product two dates: only the full list counts."""
    products = _sample_products()
    dynasty = next(p for p in products if p["product_name"] == "Dynasty")
    stale = dynasty | {"release_date": "2000-01-01", "id": "id-stale"}
    _write_cache(tmp_path, [*products, stale])
    get = FakeGet()
    get.pages[CHANGED_URL] = _page(products[:2], len(products) + 1)
    version = _fetch(tmp_path, get).version
    assert _product_requests(get) == [CHANGED_URL, PRODUCTS_URL, PAGE_2]
    assert version == VERSION
    assert "two release dates" in capsys.readouterr().err


def test_update_with_cache_fetches_one_page(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cards_dir = tmp_path / "cards"
    _fetch(cards_dir)
    capsys.readouterr()
    # Since then: one new product, and one date moved.
    products = _sample_products()
    new = _entry("id-99", "Set 99", None, _day(6))
    moved = products[3] | {
        "release_date": "2019-01-01",
        "updated_at": _day(5).isoformat(),
    }
    rest = [p for p in products if p["id"] != moved["id"]]
    latest = [new, moved, *rest]
    changed = FakeGet()
    changed.pages |= _two_pages(latest, CHANGED_URL, CHANGED_2)
    changed.pages |= _two_pages(latest, PRODUCTS_URL, PAGE_2)
    version = _fetch(cards_dir, changed).version
    assert _product_requests(changed) == [CHANGED_URL]
    assert capsys.readouterr().err == ""
    full_dir = tmp_path / "full"
    full_version = _fetch(full_dir, changed).version
    assert version == full_version != VERSION
    legality = (cards_dir / version / LEGALITY_FILE).read_bytes()
    assert legality == (full_dir / version / LEGALITY_FILE).read_bytes()
    name = fetch_cards.PRODUCTS_CACHE_FILE
    cache = parse_product_cache((cards_dir / name).read_bytes())
    full = parse_product_cache((full_dir / name).read_bytes())
    assert merge_products(cache.products, []) == merge_products(full.products, [])


def test_missing_cache_fetches_everything_and_writes_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    get = FakeGet()
    _fetch(tmp_path, get)
    assert _product_requests(get) == [PRODUCTS_URL, PAGE_2]
    err = capsys.readouterr().err
    assert err.startswith("fetch_cards: notice: downloading the whole products list")
    assert "no products cache yet" in err
    path = tmp_path / fetch_cards.PRODUCTS_CACHE_FILE
    cache = parse_product_cache(path.read_bytes())
    assert cache == _cache(_sample_products())  # in the list's order
    assert not path.with_name(f"{path.name}.tmp").exists()


@pytest.mark.parametrize("content", ["not json", '{"products": []}', None])
def test_invalid_cache_falls_back_with_notice(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], content: str | None
) -> None:
    path = tmp_path / fetch_cards.PRODUCTS_CACHE_FILE
    if content is None:
        path.mkdir()  # unreadable, and unwritable afterwards
    else:
        path.write_text(content, encoding="utf-8")
    get = FakeGet()
    version = _fetch(tmp_path, get).version
    assert version == VERSION
    assert _product_requests(get) == [PRODUCTS_URL, PAGE_2]
    err = capsys.readouterr().err
    assert "notice: downloading the whole products list: the products cache" in err
    assert all(line.startswith("fetch_cards: notice: ") for line in err.splitlines())


def test_full_products_flag_ignores_the_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fetch(tmp_path)
    get = FakeGet()
    _replace_fetch(monkeypatch, tmp_path, get, TODAY)
    assert fetch_cards.main(["--no-apply", "--full-products"]) == 0
    assert _product_requests(get) == [PRODUCTS_URL, PAGE_2]


def test_failed_fetch_keeps_the_old_cache(tmp_path: Path) -> None:
    path = _write_cache(tmp_path, _sample_products()[:1])
    before = path.read_bytes()
    get = FakeGet(promos=PROMOS_HTML.replace(b"Fabric of Spring", b"Fabric of No"))
    with pytest.raises(fetch_cards.FetchError, match="does not load"):
        _fetch(tmp_path, get)
    assert path.read_bytes() == before


def test_cache_write_error_is_a_notice(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write = fetch_cards._write_atomic

    def fail_on_cache(path: Path, content: bytes) -> None:
        if path.name == fetch_cards.PRODUCTS_CACHE_FILE:
            msg = "disk full"
            raise OSError(msg)
        write(path, content)

    monkeypatch.setattr(fetch_cards, "_write_atomic", fail_on_cache)
    version = _fetch(tmp_path).version
    assert installed_version(tmp_path) == version == VERSION
    err = capsys.readouterr().err
    assert "notice: the products cache" in err
    assert "disk full" in err


def test_malformed_changed_page_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _fetch(tmp_path)
    get = FakeGet()
    get.pages[CHANGED_URL] = b"{}"
    _replace_fetch(monkeypatch, tmp_path, get, TODAY)
    assert fetch_cards.main(["--no-apply"]) == 1
    err = capsys.readouterr().err
    assert f"products page {CHANGED_URL} is not in the expected format" in err
    assert _product_requests(get) == [CHANGED_URL]


# --- Released dates stay released ---------------------------------------------


def _listing(name: str, date: str | None) -> FakeGet:
    """Serve the sample list with ``name`` dated ``date``."""
    products = [
        p | {"release_date": date} if p["product_name"] == name else p
        for p in _sample_products()
    ]
    get = FakeGet()
    get.pages |= _two_pages(products, PRODUCTS_URL, PAGE_2)
    return get


def _refetch(cards_dir: Path, get: FakeGet, today: dt.date = TODAY) -> dict:
    """Fetch the whole list; return the installed legality data as JSON."""
    options = fetch_cards.FetchOptions(full_products=True)
    version = fetch_cards.fetch(cards_dir, get, today, Sleeps(), options).version
    data = load_legality_data(cards_dir / version / LEGALITY_FILE)
    return data.model_dump(mode="json")


_RELEASED = json.loads(LEGALITY)["release_dates"]["Dynasty"]


def test_released_date_never_turns_unknown(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _fetch(tmp_path)
    capsys.readouterr()
    legality = _refetch(tmp_path, _listing("Dynasty", None))
    assert legality["release_dates"]["Dynasty"] == _RELEASED
    err = capsys.readouterr().err
    assert "notice: kept the earlier release date of 1 released products" in err
    assert err.rstrip().endswith(": Dynasty")


def test_released_date_never_moves_to_the_future(tmp_path: Path) -> None:
    _fetch(tmp_path)
    legality = _refetch(tmp_path, _listing("Dynasty", "2030-01-01"))
    assert legality["release_dates"]["Dynasty"] == _RELEASED
    # On its release day a product counts as released.
    day = dt.date.fromisoformat(_RELEASED)
    legality = _refetch(tmp_path, _listing("Dynasty", "2030-01-01"), day)
    assert legality["release_dates"]["Dynasty"] == _RELEASED
    # A correction that stays in the past is taken.
    legality = _refetch(tmp_path, _listing("Dynasty", "2020-02-02"))
    assert legality["release_dates"]["Dynasty"] == "2020-02-02"


def test_unreleased_date_may_change(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _refetch(tmp_path, _listing("Dynasty", "2030-01-01"))
    capsys.readouterr()
    legality = _refetch(tmp_path, _listing("Dynasty", "2031-01-01"))
    assert legality["release_dates"]["Dynasty"] == "2031-01-01"
    legality = _refetch(tmp_path, _listing("Dynasty", None))
    assert legality["release_dates"]["Dynasty"] is None
    assert "kept the earlier" not in capsys.readouterr().err


def test_released_product_gone_from_the_list_keeps_its_date(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _fetch(tmp_path)
    capsys.readouterr()
    products = [p for p in _sample_products() if p["product_name"] != "Dynasty"]
    get = FakeGet()
    get.pages |= _two_pages(products, PRODUCTS_URL, PAGE_2)
    legality = _refetch(tmp_path, get)
    assert legality["release_dates"]["Dynasty"] == _RELEASED
    assert legality["unlisted_products"] == []
    err = capsys.readouterr().err
    assert "(the list no longer names: Dynasty)" in err
    assert "doesn't name" not in err


def test_unreadable_earlier_legality_is_no_guard(tmp_path: Path) -> None:
    _fetch(tmp_path)
    (tmp_path / VERSION / LEGALITY_FILE).write_bytes(b"{}")
    legality = _refetch(tmp_path, _listing("Dynasty", None))
    assert legality["release_dates"]["Dynasty"] is None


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
    def fail(**_kwargs: object) -> fetch_cards.FetchResult:
        msg = "boom"
        raise fetch_cards.FetchError(msg)

    monkeypatch.setattr(fetch_cards, "fetch", fail)
    assert fetch_cards.main([]) == 1
    assert "fetch_cards: boom" in capsys.readouterr().err


def test_main_reports_version_and_card_count(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    card_db: CardDatabase,
) -> None:
    monkeypatch.setattr(fetch_cards, "fetch", lambda **_: _result(card_db))
    assert fetch_cards.main([]) == 0
    assert f"{VERSION}: {len(card_db)} cards" in capsys.readouterr().out


# --- Applying the data to the deck library ------------------------------------

_BANNED = POLICY_HTML.replace(
    b"<li>Ball Lightning</li>", b"<li>Ball Lightning</li><li>Sink Below</li>", 1
)
"""A policy page that also bans Sink Below in CC."""


def _library(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Fetch the sample data and save one deck on it; return the database file."""
    cards_dir = tmp_path / "cards"
    monkeypatch.setattr(fetch_cards, "CARDS_DIR", cards_dir)
    version = _fetch(cards_dir).version
    cards = CardDatabase.load(version, cards_dir)
    db_file = tmp_path / "decks.db"
    open_library(db_file)
    with get_session(get_engine(db_file)) as session:
        decklist = DeckList(
            cards.heroes(Format.CC)[0].key,
            cards,
            main={CardKey("Sink Below", Pitch.RED): 3},
        )
        repo.create_deck(
            session,
            name="Practice",
            deck_format=Format.CC,
            decklist=decklist,
            card_db_version=version,
        )
        session.commit()
    return db_file


def _replace_fetch(
    monkeypatch: pytest.MonkeyPatch, cards_dir: Path, get: FakeGet, today: dt.date
) -> None:
    """Make ``main``'s zero-argument fetch run on fake downloads."""
    run = functools.partial(fetch_cards.fetch, cards_dir, get, today, Sleeps())
    monkeypatch.setattr(fetch_cards, "fetch", run)


def _fetch_newer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make ``main``'s fetch install a version that bans one more card."""
    get = FakeGet(policy=_BANNED)
    _replace_fetch(monkeypatch, tmp_path / "cards", get, dt.date(2026, 12, 1))


def _deck_versions(db_file: Path) -> list[str]:
    with get_session(get_engine(db_file)) as session:
        return [deck.card_db_version for deck in repo.list_decks(session)]


def test_fetch_applies_to_the_deck_library(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_file = _library(tmp_path, monkeypatch)
    _fetch_newer(tmp_path, monkeypatch)
    assert fetch_cards.main(["--db", str(db_file)]) == 0
    version = installed_version(tmp_path / "cards")
    assert version != VERSION
    assert _deck_versions(db_file) == [version]
    out = capsys.readouterr().out
    assert f"Card data {VERSION} -> {version}, applied to 1 deck" in out
    assert "CC: banned Sink Below (red)" in out
    assert "  Practice: " in out
    with get_session(get_engine(db_file)) as session:
        assert repo.get_card_update_summary(session) is not None


def test_an_update_parses_the_new_csv_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = _library(tmp_path, monkeypatch)
    newer = CONTENT + CONTENT.split(b"\n", 2)[1] + b"\n"  # one printing more
    get = FakeGet(csv=newer)
    _replace_fetch(monkeypatch, tmp_path / "cards", get, dt.date(2026, 12, 1))
    parsed: list[str] = []

    def parse(text: str) -> list[RawCard]:
        parsed.append(text)
        return parse_raw_cards(text)

    def offline(_url: str) -> bytes:
        msg = "offline"
        raise hero_art.ArtError(msg)

    monkeypatch.setattr(schema, "parse_raw_cards", parse)
    monkeypatch.setattr(fetch_cards, "parse_raw_cards", parse)
    art = functools.partial(hero_art.fetch_hero_art, get=offline)
    monkeypatch.setattr(fetch_cards, "fetch_hero_art", art)
    assert fetch_cards.main(["--db", str(db_file)]) == 0
    # The old version's own file is read too: the decks are compared with it.
    texts = sorted((text.replace("\r\n", "\n") for text in parsed), key=len)
    assert texts == [c.decode().replace("\r\n", "\n") for c in (CONTENT, newer)]


def test_fetch_without_a_library_applies_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(fetch_cards, "fetch", lambda **_: _result())
    assert fetch_cards.main([]) == 0
    path = resolve_db_path()
    assert f"No deck library at {path}; nothing to apply." in capsys.readouterr().out
    assert not path.exists()


def test_no_apply_leaves_the_decks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = _library(tmp_path, monkeypatch)
    _fetch_newer(tmp_path, monkeypatch)
    assert fetch_cards.main(["--db", str(db_file), "--no-apply"]) == 0
    assert installed_version(tmp_path / "cards") != VERSION
    assert _deck_versions(db_file) == [VERSION]


def test_failed_fetch_keeps_data_and_decks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_file = _library(tmp_path, monkeypatch)
    cards_dir = tmp_path / "cards"
    folders = sorted(path.name for path in cards_dir.iterdir())
    _replace_fetch(monkeypatch, cards_dir, FakeGet(csv=b"not,card,data\n"), TODAY)
    assert fetch_cards.main(["--db", str(db_file)]) == 1
    assert "fetch_cards: the card data does not load" in capsys.readouterr().err
    assert installed_version(cards_dir) == VERSION
    assert sorted(path.name for path in cards_dir.iterdir()) == folders
    assert _deck_versions(db_file) == [VERSION]


def test_fetch_os_error_exits_1_with_a_message(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail(**_kwargs: object) -> fetch_cards.FetchResult:
        msg = "disk full"
        raise OSError(msg)

    monkeypatch.setattr(fetch_cards, "fetch", fail)
    assert fetch_cards.main([]) == 1
    assert "fetch_cards: disk full" in capsys.readouterr().err


@pytest.mark.parametrize(
    "error",
    [OSError("locked"), OperationalError("UPDATE", {}, Exception("locked"))],
)
def test_apply_failure_exits_3_with_a_message(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    error: Exception,
) -> None:
    db_file = _library(tmp_path, monkeypatch)
    _fetch_newer(tmp_path, monkeypatch)

    def fail(*_args: object, **_kwargs: object) -> None:
        raise error

    monkeypatch.setattr(fetch_cards, "apply_card_data", fail)
    assert fetch_cards.main(["--db", str(db_file)]) == 3
    version = installed_version(tmp_path / "cards")
    err = capsys.readouterr().err
    assert (
        f"fetch_cards: the card data {version} was fetched, but the decks were not "
        "updated: " in err
    )
    assert "locked" in err
    assert err.rstrip().endswith("The app applies it at its next start.")
    assert _deck_versions(db_file) == [VERSION]


def test_apply_to_a_refused_library_exits_3_and_leaves_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_file = tmp_path / "other.db"
    with closing(sqlite3.connect(db_file)) as connection:
        connection.execute("CREATE TABLE marker (x)")
        connection.commit()
    before = db_file.read_bytes()
    _fetch_newer(tmp_path, monkeypatch)
    assert fetch_cards.main(["--db", str(db_file)]) == 3
    err = capsys.readouterr().err
    assert "but the decks were not updated. The database " in err
    assert "it lacks " in err
    assert err.rstrip().endswith("to another file.")
    assert db_file.read_bytes() == before


def test_apply_with_nothing_to_move_prints_already_on(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_file = _library(tmp_path, monkeypatch)
    with get_session(get_engine(db_file)) as session:
        repo.set_card_data_applied(session, VERSION)
        session.commit()
    monkeypatch.setattr(fetch_cards, "fetch", lambda **_: _result())
    assert fetch_cards.main(["--db", str(db_file)]) == 0
    assert f"The decks are already on {VERSION}." in capsys.readouterr().out


# --- Legality overrides -------------------------------------------------------

_SINK_BELOW = '[[card]]\nname = "Sink Below"\ncc = "not legal"\n'
_NO_SUCH_CARD = '[[card]]\nname = "Nope"\ncc = "legal"\n'


def _write_overrides(content: str) -> None:
    """Write the override file where the autouse fixture points."""
    path = overrides_module.DEFAULT_OVERRIDES_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_fetch_fails_on_override_matching_no_card(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_file = _library(tmp_path, monkeypatch)
    cards_dir = tmp_path / "cards"
    folders = sorted(path.name for path in cards_dir.iterdir())
    _fetch_newer(tmp_path, monkeypatch)
    _write_overrides(_NO_SUCH_CARD)
    assert fetch_cards.main(["--db", str(db_file)]) == 1
    err = capsys.readouterr().err
    assert "entry 1: 'Nope' matches no card" in err
    assert str(overrides_module.DEFAULT_OVERRIDES_FILE) in err
    assert installed_version(cards_dir) == VERSION
    assert sorted(path.name for path in cards_dir.iterdir()) == folders
    assert _deck_versions(db_file) == [VERSION]


def test_fetch_fails_on_malformed_override_before_downloading(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    get = FakeGet()
    _write_overrides("[[card]\n")
    with pytest.raises(fetch_cards.FetchError, match="fix or remove it"):
        _fetch(tmp_path, get)
    _replace_fetch(monkeypatch, tmp_path, get, TODAY)
    assert fetch_cards.main(["--no-apply"]) == 1
    assert "fix or remove it" in capsys.readouterr().err
    assert get.urls == []
    assert not list(tmp_path.glob("vault-*"))


def test_apply_to_library_loads_with_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = _library(tmp_path, monkeypatch)
    _fetch_newer(tmp_path, monkeypatch)
    _write_overrides(_SINK_BELOW)
    loaded: list[CardDatabase] = []

    def spy(
        _session: object,
        new: CardDatabase,
        *,
        load_old: Callable[[str], CardDatabase],
        **_kwargs: object,
    ) -> None:
        loaded.extend([new, load_old(VERSION)])

    monkeypatch.setattr(fetch_cards, "apply_card_data", spy)
    assert fetch_cards.main(["--db", str(db_file)]) == 0
    new, old = loaded
    assert new.version != old.version == VERSION
    key = CardKey("Sink Below", Pitch.RED)
    assert not new.get(key).legality[Format.CC]
    assert not old.get(key).legality[Format.CC]


def test_main_loads_overrides_once(monkeypatch: pytest.MonkeyPatch) -> None:
    loaded: list[LegalityOverrides] = []
    used: list[object] = []

    def load() -> LegalityOverrides:
        loaded.append(LegalityOverrides.empty())
        return loaded[-1]

    def fetch(*, options: object) -> fetch_cards.FetchResult:
        assert isinstance(options, fetch_cards.FetchOptions)
        assert not options.full_products
        used.append(options.overrides)
        return _result()

    def apply(*args: object) -> int:
        used.append(args[-1])
        return 0

    monkeypatch.setattr(fetch_cards, "load_default_overrides", load)
    monkeypatch.setattr(fetch_cards, "fetch", fetch)
    monkeypatch.setattr(fetch_cards, "apply_to_library", apply)
    assert fetch_cards.main([]) == 0
    assert len(loaded) == 1
    assert len(used) == 2
    assert all(item is loaded[0] for item in used)


def _new_terms_csv(tmp_path: Path) -> bytes:
    return csv_with_new_terms(tmp_path / "new_terms.csv").read_bytes()


def test_fetch_writes_and_removes_the_report(tmp_path: Path) -> None:
    cards_dir = tmp_path / "cards"
    unreviewed = _fetch(cards_dir, FakeGet(csv=_new_terms_csv(tmp_path))).unreviewed
    assert unreviewed.keywords == {"frobnicate": (NEW_TERMS_CARD,)}
    report = (cards_dir / fetch_cards.REPORT_FILE).read_text(encoding="utf-8")
    assert "frobnicate" in report
    assert "zorkword" in report
    assert "zzz-rarity" in report
    unreviewed = _fetch(cards_dir).unreviewed
    assert not unreviewed
    assert not (cards_dir / fetch_cards.REPORT_FILE).exists()


@pytest.mark.parametrize("args", [["--no-apply"], ["--db", "missing.db"]])
def test_main_prints_the_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    args: list[str],
) -> None:
    get = FakeGet(csv=_new_terms_csv(tmp_path))
    _replace_fetch(monkeypatch, tmp_path / "cards", get, TODAY)
    monkeypatch.chdir(tmp_path)
    assert fetch_cards.main(args) == 0
    out = capsys.readouterr().out
    assert "not reviewed yet" in out
    assert f"frobnicate: {NEW_TERMS_CARD}" in out


def test_main_prints_the_report_when_the_apply_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_file = _library(tmp_path, monkeypatch)
    get = FakeGet(csv=_new_terms_csv(tmp_path))
    _replace_fetch(monkeypatch, tmp_path / "cards", get, dt.date(2026, 12, 1))

    def fail(*_args: object, **_kwargs: object) -> None:
        msg = "locked"
        raise OSError(msg)

    monkeypatch.setattr(fetch_cards, "apply_card_data", fail)
    assert fetch_cards.main(["--db", str(db_file)]) == 3
    assert f"frobnicate: {NEW_TERMS_CARD}" in capsys.readouterr().out


def test_main_prints_nothing_when_all_is_reviewed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _replace_fetch(monkeypatch, tmp_path / "cards", FakeGet(), TODAY)
    assert fetch_cards.main(["--no-apply"]) == 0
    assert "not reviewed yet" not in capsys.readouterr().out


def test_run_sends_messages_to_the_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        msg = "the vault is down"
        raise fetch_cards.FetchError(msg)

    monkeypatch.setattr(fetch_cards, "fetch", fail)
    out: list[str] = []
    err: list[str] = []
    output = fetch_cards.Output(
        out=out.append, err=err.append, progress=lambda *_args: None
    )
    assert fetch_cards.run(["--no-apply"], output) == 1
    assert err == ["fetch_cards: the vault is down\n"]
    assert not out


def test_a_full_fetch_reports_every_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stages: list[tuple[str, int | None]] = []
    output = fetch_cards.Output(
        out=lambda _text: None,
        err=lambda _text: None,
        progress=lambda stage, step, _total: stages.append((stage, step)),
    )
    token = fetch_cards._OUTPUT.set(output)
    try:
        _fetch(tmp_path)
    finally:
        fetch_cards._OUTPUT.reset(token)
    names = [stage for stage, _ in stages]
    assert names[0] == "Downloading the card data"
    assert "Reading the legality lists" in names
    assert "Checking the card data" in names
    pages = [step for stage, step in stages if stage.startswith("Reading the products")]
    assert pages == [1, 2]
