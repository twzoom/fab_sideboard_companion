"""Download the card data and build its legality lists.

Run it with ``uv run python scripts/fetch_cards.py`` or ``fab-sideboard fetch-cards``, or
in process through ``run`` (the app's "Update card data"). One run fetches:

* ``public_card_data.csv``, the "Download Card Data" file of Legend Story
  Studios' official card vault (https://cardvault.fabtcg.com), with a plain
  client User-Agent;
* LSS's card legality policy and special use promos pages on fabtcg.com, with
  a browser User-Agent (fabtcg.com answers 403 to plain clients; owner
  decision);
* the vault's products list (release dates), page by page, one request per
  second, with a plain client User-Agent. With the products cache of an earlier
  run (``data/cards/products.json``) only the pages of the products changed
  since are fetched and merged into it; without a usable cache, whenever that
  shortcut can't be trusted (a notice says why) and with ``--full-products``
  the whole list is fetched. A product the current version dates as released
  never turns unreleased or undated.

It writes ``data/cards/<version>/public_card_data.csv`` (as downloaded),
``legality.json`` (the parsed lists and the release dates of the products the
CSV names, never the HTML) and a local ``SHA256SUMS`` covering both, and
records the version in ``data/cards/VERSION``, then writes the products cache
(not part of a version). The URLs always serve the latest data, so nothing is
pinned: the version is ``vault-YYYY-MM-DD-<first 8 hex of the SHA-256 of
SHA256SUMS>`` (download date, content). Data identical to a version already on
disk keeps that version; earlier version folders are kept. Everything
downloaded is untrusted data: it is only parsed (CSV, HTML text, JSON), never
executed, and it must load as a card database before anything is written.

The local legality override file (``cards/overrides.py``) is read before any
download and applied whenever the data is loaded: a malformed file, or one that
doesn't fit the new data, fails the fetch.

Bold terms, type words and rarities the owner has not reviewed yet (``cards/review.py``)
load with optimistic defaults; they are printed after the fetch (five cards per term)
and written in full to ``data/cards/unreviewed_terms.txt``.

After a successful fetch the data is applied to every deck of the deck library
(``--db PATH``, else the app's database; ``--no-apply`` skips it) and the update
summary is printed. The hero art (``fetch/hero_art.py``) comes last. Exit status: 0, 1 when the fetch failed (nothing changed),
3 when the data was fetched but the decks were not updated. See
``docs/card_data.md``.
"""

import argparse
import datetime as dt
import hashlib
import sys
import time
from contextvars import ContextVar
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple
from urllib.parse import urlsplit

import httpx
from sqlalchemy.exc import SQLAlchemyError

from fab_sideboard_companion.cards.database import (
    CARD_FILE,
    DEFAULT_DATA_DIR,
    HASH_FILE,
    LEGALITY_FILE,
    VERSION_FILE,
    CardDatabase,
    CardDataError,
    card_data_version,
    check_card_data,
    hash_file_content,
    installed_version,
)
from fab_sideboard_companion.cards.legality import (
    LegalityData,
    LegalityError,
    OverrideError,
    dump_legality_data,
    load_legality_data,
)
from fab_sideboard_companion.cards.overrides import load_default_overrides
from fab_sideboard_companion.cards.policy import (
    POLICY_URL,
    PROMOS_URL,
    PolicyPageError,
    parse_policy,
)
from fab_sideboard_companion.cards.products import (
    CHANGED_URL,
    PRODUCTS_URL,
    Product,
    ProductCache,
    ProductsError,
    dump_product_cache,
    merge_products,
    parse_product_cache,
    parse_products_page,
    release_dates,
    unlisted_products,
)
from fab_sideboard_companion.cards.review import (
    TERMINAL_CARD_LIMIT,
    UnreviewedTerms,
    find_unreviewed,
    format_report,
)
from fab_sideboard_companion.cards.schema import parse_raw_cards
from fab_sideboard_companion.changes.card_update import apply_card_data, summary_lines
from fab_sideboard_companion.domain.hero_focus import heroes_without_focus
from fab_sideboard_companion.fetch.hero_art import ArtReport, fetch_hero_art
from fab_sideboard_companion.store.db import (
    LibraryFileError,
    get_engine,
    get_session,
    open_library,
    resolve_db_path,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from fab_sideboard_companion.cards.overrides import LegalityOverrides
    from fab_sideboard_companion.cards.schema import RawCard

URL = "https://d1pn9y8e99aays.cloudfront.net/public_card_data.csv"
"""The card vault's "Download Card Data" file (about 34 MB)."""

USER_AGENT = "fab-sideboard-companion (card data fetch)"
"""A plain client name, for the card vault."""

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml",
}
"""Headers for fabtcg.com, which refuses plain clients (owner allowed it)."""

BROWSER_HOSTS = frozenset({"fabtcg.com", "www.fabtcg.com"})
"""Hosts fetched with ``BROWSER_HEADERS``."""

PRODUCT_PAGE_DELAY = 1.0
"""Seconds between two products pages (be polite: ~67 pages)."""

MAX_PRODUCT_PAGES = 300
"""Stop following ``next`` links after this many pages."""

FOCUS_LIST_LIMIT = 5
"""How many heroes without a focal point the fetch names."""

PRODUCTS_CACHE_FILE = "products.json"
"""The products cache in ``data/cards/``: an input to the next fetch only."""

CACHE_OVERLAP = dt.timedelta(days=1)
"""How far behind the cache's newest change the changed products are read."""

RETRIES = 3
"""Extra attempts after a timeout, a connection error, 429 or a 5xx answer."""

BACKOFF = 2.0
"""Seconds before the first retry; doubled before each further one."""

CARDS_DIR = DEFAULT_DATA_DIR
TIMEOUT = httpx.Timeout(30.0, read=120.0)
_TOO_MANY_REQUESTS = 429
_SERVER_ERROR = 500
_FORBIDDEN = 403
_NOT_APPLIED = 3
"""Exit status when the data was fetched but the decks were not updated."""


@dataclass(frozen=True)
class Output:
    """Where a run's messages go: the console, or whoever started it in process.

    ``progress`` gets the stage's text and, when known, the step and its total.
    """

    out: Callable[[str], None]
    err: Callable[[str], None]
    progress: Callable[[str, int | None, int | None], None]


def _console() -> Output:
    def out(text: str) -> None:
        sys.stdout.write(text)

    def err(text: str) -> None:
        sys.stderr.write(text)

    return Output(out=out, err=err, progress=lambda *_args: None)


_OUTPUT: ContextVar[Output | None] = ContextVar("fetch_output", default=None)
"""The sink of the run in this thread; ``None``: the console (looked up per message)."""


def _sink() -> Output:
    return _OUTPUT.get() or _console()


def _err(text: str) -> None:
    _sink().err(text)


def _out(text: str) -> None:
    _sink().out(text)


def _progress(stage: str, step: int | None = None, total: int | None = None) -> None:
    _sink().progress(stage, step, total)


class FetchError(Exception):
    """A download failed or is not usable card data."""


class FullFetchNeededError(Exception):
    """The changed products can't be trusted: fetch the whole list instead."""


@dataclass(frozen=True)
class KnownDates:
    """The day of the fetch and the release dates of the version in use."""

    today: dt.date
    earlier: Mapping[str, dt.date | None]


REPORT_FILE = "unreviewed_terms.txt"
"""The report of unreviewed terms in the cards folder (replaced by each fetch)."""


class FetchResult(NamedTuple):
    """What ``fetch`` installed, as parsed once: later steps never read the CSV again."""

    version: str
    database: CardDatabase
    """The cards of ``version``, as ``CardDatabase.load`` gives them."""
    raws: list[RawCard]
    unreviewed: UnreviewedTerms


@dataclass(frozen=True)
class FetchOptions:
    """What a run may be told besides where and how to download.

    ``overrides`` defaults to the local override file, read before any
    download; ``full_products`` ignores the products cache and fetches the
    whole list.
    """

    overrides: LegalityOverrides | None = None
    full_products: bool = False


def headers_for(url: str) -> dict[str, str]:
    """Return the request headers for ``url``: a browser's for fabtcg.com."""
    if urlsplit(url).hostname in BROWSER_HOSTS:
        return dict(BROWSER_HEADERS)
    return {"User-Agent": USER_AGENT}


def _retryable(error: httpx.HTTPError) -> bool:
    if isinstance(error, httpx.HTTPStatusError):
        status = error.response.status_code
        return status == _TOO_MANY_REQUESTS or status >= _SERVER_ERROR
    return isinstance(error, httpx.TransportError)


def _failure(url: str, error: httpx.HTTPError) -> str:
    msg = f"could not download {url}: {error}"
    if (
        isinstance(error, httpx.HTTPStatusError)
        and error.response.status_code == _FORBIDDEN
        and urlsplit(url).hostname in BROWSER_HOSTS
    ):
        msg += (
            " (fabtcg.com refused the request: it blocks some clients and"
            " networks, e.g. cloud or CI machines; the legality lists can't be"
            " built without it)"
        )
    return msg


def download(url: str, *, sleep: Callable[[float], None] = time.sleep) -> bytes:
    """Return the body of ``url``; raise ``FetchError`` on any HTTP failure.

    Timeouts, connection errors, 429 and 5xx answers are retried
    ``RETRIES`` times with a doubling ``BACKOFF``.
    """
    delay = BACKOFF
    attempts = 0
    while True:
        try:
            with httpx.Client(
                timeout=TIMEOUT, follow_redirects=True, headers=headers_for(url)
            ) as client:
                response = client.get(url)
                response.raise_for_status()
        except httpx.HTTPError as error:
            if attempts >= RETRIES or not _retryable(error):
                raise FetchError(_failure(url, error)) from error
            attempts += 1
            sleep(delay)
            delay *= 2
        else:
            return response.content


def fetch_products(
    get: Callable[[str], bytes], sleep: Callable[[float], None] = time.sleep
) -> list[Product]:
    """Download every page of the vault's products list.

    Follows each page's ``next`` link (only to ``PRODUCTS_URL`` itself),
    ``PRODUCT_PAGE_DELAY`` seconds apart.

    Raises:
        FetchError: if a page is malformed, a link leads elsewhere or back,
            there are too many pages, or the total is not the stated count.

    """
    products: list[Product] = []
    url: str | None = PRODUCTS_URL
    seen: set[str] = set()
    count = 0
    while url is not None:
        if len(seen) >= MAX_PRODUCT_PAGES:
            msg = f"the products list has more than {MAX_PRODUCT_PAGES} pages"
            raise FetchError(msg)
        if not url.startswith(PRODUCTS_URL) or url in seen:
            msg = f"the products list links to an unexpected page: {url}"
            raise FetchError(msg)
        if seen:
            sleep(PRODUCT_PAGE_DELAY)
        seen.add(url)
        try:
            page = parse_products_page(get(url), url)
        except ProductsError as error:
            raise FetchError(str(error)) from error
        products.extend(page.results)
        _progress("Reading the products list (release dates)", len(seen))
        count = page.count
        url = page.next
    if len(products) != count:
        msg = f"the products list says {count} products but has {len(products)}"
        raise FetchError(msg)
    return products


def _text(content: bytes, url: str) -> str:
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError as error:
        msg = f"{url} is not UTF-8: {error}"
        raise FetchError(msg) from error


def read_cards(content: bytes) -> list[RawCard]:
    """Parse the downloaded card data CSV.

    Raises:
        FetchError: if it is not UTF-8 or not the expected CSV.

    """
    try:
        return parse_raw_cards(content.decode("utf-8"))
    except UnicodeDecodeError as error:
        msg = f"the card data is not UTF-8: {error}"
        raise FetchError(msg) from error
    except CardDataError as error:
        msg = f"the card data does not load: {error}"
        raise FetchError(msg) from error


def _notice(message: str) -> None:
    _err(f"fetch_cards: notice: {' '.join(message.split())}\n")


def _changed_page(get: Callable[[str], bytes], url: str) -> bytes:
    try:
        return get(url)
    except FetchError as error:
        cause = error.__cause__
        if isinstance(cause, httpx.HTTPStatusError) and not _retryable(cause):
            raise FullFetchNeededError(str(error)) from error
        raise


def _check_newest_first(products: list[Product]) -> None:
    for newer, older in pairwise(products):
        if older.updated_at > newer.updated_at:
            msg = "the products list is not ordered by last change"
            raise FullFetchNeededError(msg)


def fetch_changed_products(
    get: Callable[[str], bytes],
    cached: ProductCache,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[Product, ...]:
    """Return the cached products list brought up to date.

    Reads ``CHANGED_URL`` (newest change first), following each page's
    ``next`` link ``PRODUCT_PAGE_DELAY`` seconds apart, up to the first page
    holding a product changed more than ``CACHE_OVERLAP`` before the cache's
    newest change (or the last page), and merges what it read into the cache.

    Raises:
        FetchError: if a page is malformed or can't be downloaded.
        FullFetchNeededError: if the result can't be trusted: an empty cache,
            a refused request, pages not newest first, a link that leads
            elsewhere or back, too many pages, or a merged total that is not
            the stated count.

    """
    if not cached.products:
        msg = "the products cache is empty"
        raise FullFetchNeededError(msg)
    cutoff = max(product.updated_at for product in cached.products) - CACHE_OVERLAP
    fetched: list[Product] = []
    url: str | None = CHANGED_URL
    seen: set[str] = set()
    count = 0
    while url is not None:
        if len(seen) >= MAX_PRODUCT_PAGES:
            msg = f"the changed products have more than {MAX_PRODUCT_PAGES} pages"
            raise FullFetchNeededError(msg)
        if not url.startswith(PRODUCTS_URL) or url in seen:
            msg = f"the changed products link to an unexpected page: {url}"
            raise FullFetchNeededError(msg)
        if seen:
            sleep(PRODUCT_PAGE_DELAY)
        seen.add(url)
        try:
            page = parse_products_page(_changed_page(get, url), url)
        except ProductsError as error:
            raise FetchError(str(error)) from error
        fetched.extend(page.results)
        _progress("Reading the changed products (release dates)", len(seen))
        _check_newest_first(fetched)
        count = page.count
        url = page.next
        if any(product.updated_at < cutoff for product in page.results):
            break
    merged = merge_products(cached.products, fetched)
    if len(merged) != count:
        msg = f"the products list says {count} products but the cache has {len(merged)}"
        raise FullFetchNeededError(msg)
    return merged


def _read_product_cache(path: Path) -> ProductCache:
    try:
        return parse_product_cache(path.read_bytes())
    except FileNotFoundError as error:
        msg = "there is no products cache yet"
        raise FullFetchNeededError(msg) from error
    except (OSError, ProductsError) as error:
        msg = f"the products cache {path} can't be used: {error}"
        raise FullFetchNeededError(msg) from error


def _products_and_dates(
    get: Callable[[str], bytes],
    wanted: set[str],
    cache: Path | None,
    sleep: Callable[[float], None],
) -> tuple[tuple[Product, ...], dict[str, dt.date | None]]:
    """Return the products list and the release dates of the ``wanted`` names.

    From the ``cache`` file and the changes since, else (or when ``cache`` is
    ``None``) from the whole list.
    """
    if cache is not None:
        requested = False
        try:
            cached = _read_product_cache(cache)
            requested = True
            listed = fetch_changed_products(get, cached, sleep)
            return listed, release_dates(listed, wanted)
        except (FullFetchNeededError, ProductsError) as error:
            _notice(f"downloading the whole products list: {error}")
            if requested:
                sleep(PRODUCT_PAGE_DELAY)
    listed = tuple(fetch_products(get, sleep))
    return listed, release_dates(listed, wanted)


def _earlier_release_dates(cards_dir: Path) -> dict[str, dt.date | None]:
    """Return the release dates of the version in use; empty if unreadable."""
    try:
        folder = cards_dir / installed_version(cards_dir)
        return load_legality_data(folder / LEGALITY_FILE).release_dates
    except CardDataError, LegalityError, OSError, UnicodeDecodeError:
        return {}


def build_legality(
    get: Callable[[str], bytes],
    products: Iterable[str],
    known: KnownDates,
    sleep: Callable[[float], None] = time.sleep,
    cache: Path | None = None,
) -> tuple[LegalityData, tuple[Product, ...]]:
    """Download and parse the policy pages and the products list.

    Only the release dates of ``products`` (those the card data names) are
    kept, so an unrelated new product leaves ``legality.json`` unchanged. A
    product ``known.earlier`` dates on or before ``known.today`` keeps that date
    when the list now gives none or one after today (a notice names it).
    ``cache`` is the products cache file to start from (``None``: fetch the
    whole list).

    Returns:
        The legality data and the whole products list (for the next cache).

    Raises:
        FetchError: if a download fails or a page or list can't be read.

    """
    wanted = set(products)
    try:
        policy = parse_policy(
            _text(get(POLICY_URL), POLICY_URL), _text(get(PROMOS_URL), PROMOS_URL)
        )
        listed, dates = _products_and_dates(get, wanted, cache, sleep)
    except (PolicyPageError, ProductsError) as error:
        raise FetchError(str(error)) from error
    kept: dict[str, dt.date] = {}
    for name, date in dates.items():
        old = known.earlier.get(name)
        if (
            old is not None
            and old <= known.today
            and (date is None or date > known.today)
        ):
            kept[name] = old
    unlisted = unlisted_products(listed, wanted)
    if kept:
        message = (
            f"kept the earlier release date of {len(kept)} released products that "
            "the vault's products list now shows as unreleased or undated: "
            f"{', '.join(kept)}"
        )
        gone = [name for name in unlisted if name in kept]
        if gone:
            message += f" (the list no longer names: {', '.join(gone)})"
        _notice(message)
    legality = LegalityData(
        policy=policy,
        release_dates=dates | kept,
        unlisted_products=tuple(name for name in unlisted if name not in kept),
    )
    return legality, listed


def read_overrides() -> LegalityOverrides:
    """Load the local legality override file.

    Raises:
        FetchError: if it is malformed.

    """
    try:
        return load_default_overrides()
    except OverrideError as error:
        raise FetchError(str(error)) from error


def verify(
    raws: list[RawCard],
    legality: LegalityData,
    overrides: LegalityOverrides,
    version: str,
) -> CardDatabase:
    """Load the parsed data as the card database of ``version``, with overrides."""
    try:
        return CardDatabase.from_raw(
            raws, legality, version=version, overrides=overrides
        )
    except (CardDataError, LegalityError) as error:
        msg = f"the card data does not load: {error}"
        raise FetchError(msg) from error


def _write_atomic(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp")
    tmp.write_bytes(content)
    tmp.replace(path)


def _existing_version(cards_dir: Path, digest: str) -> str | None:
    """Return a version on disk holding exactly this data, if any."""
    for folder in sorted(cards_dir.glob(f"vault-*-{digest[:8]}")):
        try:
            check_card_data(cards_dir, folder.name)
        except CardDataError, FileNotFoundError:
            continue
        if hashlib.sha256((folder / HASH_FILE).read_bytes()).hexdigest() == digest:
            return folder.name
    return None


def fetch(
    cards_dir: Path = CARDS_DIR,
    get: Callable[[str], bytes] = download,
    today: dt.date | None = None,
    sleep: Callable[[float], None] = time.sleep,
    options: FetchOptions | None = None,
) -> FetchResult:
    """Download, check and install the card data; return what was installed.

    ``unreviewed`` are the terms the owner has not reviewed yet, also written in
    full to ``REPORT_FILE``.
    ``today`` defaults to the local date; ``sleep`` waits between products
    pages. The products cache is written only when everything else succeeded.
    """
    options = options or FetchOptions()
    overrides = options.overrides
    if overrides is None:
        overrides = read_overrides()
    today = today or dt.datetime.now().astimezone().date()
    cache = cards_dir / PRODUCTS_CACHE_FILE
    _progress("Downloading the card data")
    content = get(URL)
    raws = read_cards(content)
    names = {product for raw in raws for product in raw.product_names}
    _progress("Reading the legality lists")
    legality, listed = build_legality(
        get,
        names,
        KnownDates(today, _earlier_release_dates(cards_dir)),
        sleep,
        None if options.full_products else cache,
    )
    _progress("Checking the card data")
    files = {CARD_FILE: content, LEGALITY_FILE: dump_legality_data(legality)}
    sums = hash_file_content(files)
    digest = hashlib.sha256(sums).hexdigest()
    existing = _existing_version(cards_dir, digest)
    version = existing or card_data_version(today, digest)
    database = verify(raws, legality, overrides, version)
    if legality.unlisted_products:
        _err(
            "fetch_cards: notice: the vault's products list doesn't name "
            f"{len(legality.unlisted_products)} products of the card data; their "
            "cards get no release date (unreleased, date unknown): "
            f"{', '.join(legality.unlisted_products)}\n"
        )
    if existing is None:
        folder = cards_dir / version
        for name, data in files.items():
            _write_atomic(folder / name, data)
        _write_atomic(folder / HASH_FILE, sums)
    try:
        check_card_data(cards_dir, version)
    except CardDataError as error:
        raise FetchError(str(error)) from error
    _write_atomic(cards_dir / VERSION_FILE, f"{version}\n".encode())
    try:
        _write_atomic(cache, dump_product_cache(ProductCache(products=listed)))
    except OSError as error:
        _notice(
            f"the products cache {cache} could not be written, so the next update "
            f"may take longer: {error}"
        )
    unreviewed = find_unreviewed(raws, database)
    _write_report(cards_dir / REPORT_FILE, unreviewed)
    return FetchResult(version, database, raws, unreviewed)


def art_summary(report: ArtReport) -> str:
    """Return the text about the hero art: what was saved and what is missing.

    The art is decoration, so a hero without it is only listed (each with its
    reason) and never fails the fetch.
    """
    lines = []
    if report.saved:
        lines.append(f"Hero art: {report.saved} new")
    if report.failed:
        lines.append(f"Hero art missing for {len(report.failed)} heroes:")
        lines.extend(f"  {hero}: {reason}" for hero, reason in report.failed)
    if report.not_tried:
        lines.append(
            f"The image host does not answer: {report.not_tried} more heroes were "
            "not tried. The next update fetches their art."
        )
    unset = heroes_without_focus(report.heroes)
    if unset:
        shown = ", ".join(unset[:FOCUS_LIST_LIMIT])
        more = (
            f" and {len(unset) - FOCUS_LIST_LIMIT} more"
            if len(unset) > FOCUS_LIST_LIMIT
            else ""
        )
        lines.append(
            f"{len(unset)} heroes have no focal point yet ({shown}{more}): set them "
            "with scripts/hero_focus_review.py"
        )
    return "".join(f"{line}\n" for line in lines)


def _write_report(path: Path, unreviewed: UnreviewedTerms) -> None:
    """Replace the report file, or remove it when nothing is unreviewed."""
    try:
        if unreviewed:
            _write_atomic(path, format_report(unreviewed).encode())
        else:
            path.unlink(missing_ok=True)
    except OSError as error:
        _notice(f"the report of unreviewed terms {path} could not be updated: {error}")


def print_report(unreviewed: UnreviewedTerms) -> None:
    """Print the unreviewed terms (capped), saying where the full list is."""
    if not unreviewed:
        return
    _out(
        "\nTerms of this card data you have not reviewed yet (they get the "
        "optimistic defaults; add each to the code vocabularies, see "
        f"docs/card_data.md; the full list is {CARDS_DIR / REPORT_FILE}):\n"
        + format_report(unreviewed, TERMINAL_CARD_LIMIT)
    )


def apply_to_library(
    database: CardDatabase, cards_dir: Path, db_path: Path, overrides: LegalityOverrides
) -> int:
    """Move the decks in ``db_path`` to ``database``; return a process exit code.

    A missing database file is never created.
    """
    if not db_path.is_file():
        _out(f"No deck library at {db_path}; nothing to apply.\n")
        return 0
    version = database.version
    try:
        _progress("Updating your decks")
        open_library(db_path)
        with get_session(get_engine(db_path)) as session:
            summary = apply_card_data(
                session,
                database,
                load_old=lambda old: CardDatabase.load(
                    old, cards_dir, overrides=overrides
                ),
                today=dt.datetime.now().astimezone().date(),
            )
            session.commit()
    except LibraryFileError as error:
        # The app refuses the file too, so it won't apply the card data later.
        _err(
            f"fetch_cards: the card data {version} was fetched, but the decks were "
            f"not updated. {error}\n"
        )
        return _NOT_APPLIED
    except (SQLAlchemyError, OSError) as error:
        _err(
            f"fetch_cards: the card data {version} was fetched, but the decks were "
            f"not updated: {error}. The app applies it at its next start.\n"
        )
        return _NOT_APPLIED
    lines = (
        [f"The decks are already on {version}."]
        if summary is None
        else summary_lines(summary)
    )
    _out("".join(f"{line}\n" for line in lines))
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Download the card data and apply it to the deck library."
    )
    parser.add_argument(
        "--db", type=Path, help="the deck library to update (default: the app's)"
    )
    parser.add_argument(
        "--no-apply", action="store_true", help="only download, leave the decks"
    )
    parser.add_argument(
        "--full-products",
        action="store_true",
        help="download the whole products list (release dates), ignoring the cache",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Fetch the card data and apply it; return a process exit code."""
    args = _parser().parse_args(argv)
    try:
        overrides = read_overrides()
        version, database, raws, unreviewed = fetch(
            options=FetchOptions(overrides, full_products=args.full_products)
        )
    except (FetchError, OSError) as error:
        _err(f"fetch_cards: {error}\n")
        return 1
    _out(f"{version}: {len(database)} cards in {CARDS_DIR / version}\n")
    status = 0
    if not args.no_apply:
        db_path = resolve_db_path(args.db)
        status = apply_to_library(database, CARDS_DIR, db_path, overrides)
    print_report(unreviewed)
    # Last: the art is decoration, and a slow image host must not hold up the decks.
    _progress("Downloading the hero art")
    _out(art_summary(fetch_hero_art(CARDS_DIR, database, raws)))
    return status


def run(argv: list[str] | None, output: Output) -> int:
    """Run ``main`` in this thread with its messages sent to ``output``."""
    token = _OUTPUT.set(output)
    try:
        return main(argv)
    finally:
        _OUTPUT.reset(token)
