"""Tests for the crawl of public Fabrary decks: a fake site, never the real one."""

import contextlib
import datetime as dt
import importlib.util
import itertools
import os
import re
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import paths
from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format, Pitch
from fab_sideboard_companion.importers import ImportFailedError
from fab_sideboard_companion.importers.scoring.folder import load_set
from fab_sideboard_companion.importers.scoring.reading import (
    ReadDeck,
    ScoringImportError,
)
from fab_sideboard_companion.importers.scoring.schema import (
    CardCount,
    ScoringDeck,
    ScoringMatchup,
    SourceKind,
    Split,
    SplitKind,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Self

    from fab_sideboard_companion.importers.scoring.folder import LoadedDeck


ROOT = Path(__file__).parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "fabrary"
_spec = importlib.util.spec_from_file_location(
    "crawl_fabrary", ROOT / "scripts" / "crawl_fabrary.py"
)
assert _spec is not None
assert _spec.loader is not None
script = importlib.util.module_from_spec(_spec)
sys.modules["crawl_fabrary"] = script  # dataclasses look their module up
_spec.loader.exec_module(script)

VERSION = "vault-2026-01-02-0123abcd"
PLACEHOLDER = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
NOW = dt.datetime(2026, 12, 30, 12, tzinfo=dt.UTC)
SINCE = dt.date(2026, 9, 25)
AUTHOR = "11111111-2222-3333-4444-555555555555"
HERO = CardKey("Dorinthea Ironsong")
SINK = CardKey("Sink Below", Pitch.RED)
STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)


def deck_id(number: int, created: dt.date = dt.date(2025, 1, 1)) -> str:
    """Build a deck id (a ULID) made on ``created``."""
    moment = dt.datetime.combine(created, dt.time(12), dt.UTC)
    letters, value = "", int(moment.timestamp() * 1000)
    for _ in range(10):
        value, digit = divmod(value, 32)
        letters = script._CROCKFORD[digit] + letters
    return f"{letters}{number:016d}"


def listed(*decks: tuple[str, str], fmt: str = "Classic Constructed") -> str:
    """Build a list page of deck ids and update words."""
    return "".join(
        f'<div><a href="/decks/{each}"><h3>Secret name</h3></a>'
        f'<a href="/profiles/{AUTHOR}">Jane Doe</a>'
        f'<svg role="img" aria-label="Has matchups"></svg><div>{fmt}</div>'
        f"<span>Updated {words}</span></div>"
        for each, words in decks
    )


class _FakeSite:
    """A site of fixed list pages; a deck's pdf is its id."""

    def __init__(self, *pages: str) -> None:
        self.pages = pages
        self.opened: list[str] = []
        self.failing: set[str] = set()
        self.on_open: Callable[[], None] = lambda: None

    def _open(self, name: str) -> None:
        self.opened.append(name)
        self.on_open()
        if name in self.failing:
            raise script.PageFailedError

    def list_page(self, number: int) -> str:
        self._open(f"page {number}")
        return self.pages[number - 1]

    def registration_pdf(self, deck: str) -> bytes:
        self._open(deck)
        return deck.encode()


class _Clock:
    """The time module's part the pacer uses: sleeping passes the time."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.on_sleep: Callable[[], None] = lambda: None

    def monotonic(self) -> float:
        return self.now

    def time(self) -> float:
        return time.time()  # compared with the times of real files

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        self.on_sleep()


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    fake = _Clock()
    monkeypatch.setattr(script, "time", fake)
    return fake


@pytest.fixture(scope="module")
def database(card_db: CardDatabase) -> CardDatabase:
    """Return the sample cards with a version and 12 more heroes to play against."""
    dorinthea = card_db.get(HERO)
    heroes = [
        dorinthea.model_copy(update={"key": CardKey(f"Rival {number:02}")})
        for number in range(12)
    ]
    cards = {card.key: card for card in (*card_db, *heroes)}
    return CardDatabase(cards, version=VERSION)


def read_deck(
    opponents: int, *, main: int = 60, kind: SplitKind = SplitKind.EXACT
) -> ReadDeck:
    """Build an importer's result with plans against that many heroes."""
    side = (CardCount(card=STEELBLADE, count=2),)
    out = (CardCount(card=SINK, count=2),)
    deck = ScoringDeck(
        version=1,
        split=Split(kind=kind),
        main=(CardCount(card=SINK, count=main),),
        side_cards=side,
        matchups=tuple(
            ScoringMatchup(
                opponent=CardKey(f"Rival {number:02}"),
                deck_size=main,
                cards_in=side,
                cards_out=out,
            )
            for number in range(opponents)
        ),
    )
    notes = ("matchup 'Jane Doe': no clear opponent; left out",)
    return ReadDeck(HERO, Format.CC, dt.date(2026, 12, 1), deck, notes)


type Results = dict[str, ReadDeck | Exception]


@pytest.fixture
def results(monkeypatch: pytest.MonkeyPatch) -> Results:
    """Replace the importer: what each deck id's pdf reads as."""
    found: Results = {}

    def parse(_database: CardDatabase, pdf: bytes) -> bytes:
        return pdf

    def read(_database: CardDatabase, parsed: bytes, **_facts: object) -> ReadDeck:
        result = found[parsed.decode()]
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(script, "parse_exports", parse)
    monkeypatch.setattr(script, "read_exports", read)
    return found


class _Bench:
    """A scoring set, its card data, the fake importer and the fake time."""

    def __init__(self, database: CardDatabase, results: Results, clock: _Clock) -> None:
        self.database = database
        self.results = results
        self.clock = clock
        self.folder = paths.scoring_dir()

    def crawl(
        self,
        site: _FakeSite,
        *,
        limit: int | None = None,
        pacer: script.Pacer | None = None,
    ) -> script.Crawl:
        """Build a crawl with a fresh memory of the set, as a new run has."""
        return script.Crawl(
            site,
            script.Collection(self.database, self.folder),
            self.database,
            pacer or script.Pacer(60),
            SINCE,
            limit,
            now=lambda: NOW,
        )

    def site(self, *opponents: int) -> _FakeSite:
        """List decks with that many opponents, none a copy (``main`` differs)."""
        ids = [deck_id(number) for number in range(len(opponents))]
        for number, count in enumerate(opponents):
            self.results[ids[number]] = read_deck(count, main=50 + number)
        old = (deck_id(99), "8 months ago")
        return _FakeSite(listed(*((each, "2 days ago") for each in ids), old))

    def decks(self) -> tuple[LoadedDeck, ...]:
        """Load the set."""
        return load_set(self.database, self.folder).decks


@pytest.fixture
def bench(database: CardDatabase, results: Results, clock: _Clock) -> _Bench:
    return _Bench(database, results, clock)


# The list page


def test_list_snapshot() -> None:
    html = (FIXTURES / "public_decks.html").read_text(encoding="utf-8")
    decks = script.read_list(html)
    assert len(decks) == 21
    assert {deck.deck_id for deck in decks} == {PLACEHOLDER}
    assert {deck.author for deck in decks} == {"00000000-0000-0000-0000-000000000000"}
    words = [deck.updated for deck in decks]
    assert words[:2] == ["2 hours ago"] * 2  # the second deck's name has "Updated"
    assert words[-1] == "yesterday"
    assert all(script.update_bounds(decks, NOW))
    assert all(deck.is_wanted_format and deck.has_matchups for deck in decks)


def test_list_snapshot_is_redacted() -> None:
    html = (FIXTURES / "public_decks.html").read_text(encoding="utf-8")
    links = set(re.findall(r'href="([^"]*)"', html))
    author = "/profiles/00000000-0000-0000-0000-000000000000"
    assert links == {f"/decks/{PLACEHOLDER}", author}
    names = set(re.findall(r"<h3>\s*<span>([^<]*)", html))
    assert names == {"Deck name", "Updated Deck Tech (Copy)"}
    texts = re.findall(rf'href="{author}">\s*<span>([^<]*)', html)
    assert set(texts) == {"Author"}


def test_list_url_asks_for_cc_decks_with_matchups() -> None:
    url = script.LIST_URL.format(page=3)
    assert "format=Classic+Constructed" in url
    assert "hasMatchups=true" in url
    assert url.endswith("page=3")


# Dates


@pytest.mark.parametrize(
    ("words", "earliest", "latest"),
    [
        ("2 hours ago", "2026-12-30", "2026-12-30"),
        ("yesterday", "2026-12-28", "2026-12-30"),
        ("3 weeks ago", "2026-12-02", "2026-12-16"),
        ("last month", "2026-10-29", "2026-12-30"),
        ("3 months ago", "2026-08-28", "2026-11-04"),
        ("a year ago", "2025-01-01", "2026-12-30"),
    ],
)
def test_update_words(words: str, earliest: str, latest: str) -> None:
    (bounds,) = script.update_bounds([script.ListedDeck(deck_id(1), "", words)], NOW)
    assert (str(bounds.earliest), str(bounds.latest)) == (earliest, latest)


@pytest.mark.parametrize(
    "words", ["", "Deck Tech", "3 moons ago", "99999999 years ago"]
)
def test_unreadable_update_words(words: str) -> None:
    decks = [script.ListedDeck(deck_id(1), "", words)]
    assert script.update_bounds(decks, NOW) == (None,)


def test_a_newer_deck_below_settles_the_date() -> None:
    made = dt.date(2026, 10, 1)
    decks = [
        script.ListedDeck(deck_id(1), "", "3 months ago"),
        script.ListedDeck(deck_id(2, made), "", "3 months ago"),
        script.ListedDeck(deck_id(3), "", "3 months ago"),
    ]
    earliest = [bounds.earliest for bounds in script.update_bounds(decks, NOW)]
    assert earliest == [made, made, dt.date(2026, 8, 28)]


def test_last_set_release() -> None:
    releases = {
        "Old Set": dt.date(2026, 6, 5),
        "Pre-release - Old Set": dt.date(2026, 5, 29),
        "New Set": SINCE,
        "Pre-release - New Set": dt.date(2026, 9, 18),
        "Next Set": dt.date(2027, 2, 5),
        "Pre-release - Next Set": dt.date(2027, 1, 29),
        "Armory Deck - Someone": dt.date(2026, 11, 14),
    }
    assert script.last_set_release(releases, NOW.date()) == SINCE
    with pytest.raises(script.CrawlError, match="--since"):
        script.last_set_release({"Promo": SINCE}, NOW.date())


# What is kept


def test_opponents_are_distinct_heroes_with_a_change() -> None:
    deck = read_deck(3).deck
    first = deck.matchups[0]
    others = (
        first.model_copy(update={"turn_order": None}),
        first.model_copy(update={"opponent": CardKey("@class:Wizard")}),
        first.model_copy(
            update={"opponent": CardKey("Kano"), "cards_in": (), "cards_out": ()}
        ),
    )
    more = deck.model_copy(update={"matchups": (*deck.matchups, *others)})
    assert script.changed_opponents(more) == 3


def test_run_keeps_and_drops(
    bench: _Bench,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ids = [deck_id(number) for number in range(1, 9)]
    unknown = ImportFailedError(
        "no",
        (
            "page 1, line 3: no card named 'New Card'; it is not in the card data",
            "matchup 'Jane Doe': 'Newer Card' is not in the card data",
        ),
    )
    bench.results |= dict(
        zip(
            ids,
            (
                read_deck(10),
                read_deck(10),  # the same deck, copied
                read_deck(9),
                read_deck(4),
                read_deck(12, kind=SplitKind.INFERRED),
                unknown,
                ImportFailedError("Jane Doe's pdf is broken"),
                ScoringImportError(["No matchup"], ["Jane Doe"]),
            ),
            strict=True,
        )
    )
    site = _FakeSite(
        listed(*((each, "2 days ago") for each in ids)),
        listed((deck_id(20), "3 months ago"), (deck_id(21), "8 months ago")),
    )
    run = bench.crawl(site)
    assert run.run()
    assert site.opened == ["page 1", *ids, "page 2"]  # unclear and old: not opened
    assert len(run.unclear) == 1
    (kept,) = bench.decks()
    assert kept.entry.source is SourceKind.CRAWL
    assert kept.entry.author_key
    script._report(run.collection)
    out = capsys.readouterr().out
    for line in (
        "Deck 1: added to the set (Dorinthea Ironsong, 10 opponent heroes)",
        "Deck 2: the same as a deck of the set",
        "Deck 3: waiting: 5 to 9 opponent heroes",
        "Deck 4: dropped: fewer than 5 opponent heroes",
        "Deck 5: dropped: main and sideboard can't be told apart exactly",
        "Deck 6: dropped: a card is not in the card data",
        "  page 1, line 3: no card named 'New Card'\n",
        "Deck 7: dropped: the pdf can't be read",
        "Deck 8: dropped: fewer than 5 opponent heroes",
        "Visited so far: 8 decks",
        "  1 dropped: main and sideboard can't be told apart exactly",
    ):
        assert line in out
    written = [
        each for each in bench.folder.parent.rglob("*") if each.suffix == ".json"
    ]
    assert script.state_file(bench.folder) in written
    stored = "".join(each.read_text(encoding="utf-8") for each in written)
    for private in (*ids, AUTHOR, "Jane", "Secret", "fabrary.net"):
        assert private not in stored + out


@pytest.mark.parametrize(
    ("opponents", "kept"),
    [
        ((10, 6, 9, 5, 8), [10, 9, 8]),
        ((5, 6), [6, 5]),
        ((10, 11, 12, 9), [10, 11, 12]),
        ((10, 11, 12, 10), [10, 11, 12, 10]),
    ],
)
def test_the_bar_drops_for_a_rare_hero(
    bench: _Bench,
    opponents: tuple[int, ...],
    kept: list[int],
) -> None:
    run = bench.crawl(bench.site(*opponents))
    assert run.run()
    run.collection.finish()
    decks = bench.decks() if kept else ()
    assert [script.changed_opponents(each.deck) for each in decks] == kept
    assert script.Collection(bench.database, bench.folder).finish() == 0


# Pace, stop and resume


def test_pages_are_a_minute_apart(bench: _Bench) -> None:
    site = bench.site(10, 10, 10)
    times: list[float] = []
    site.on_open = lambda: times.append(bench.clock.now)
    assert bench.crawl(site).run()
    gaps = [after - before for before, after in itertools.pairwise(times)]
    assert gaps == [60.0] * 3
    assert script._parse(["run"]).pace == 60


@pytest.mark.parametrize(
    "option", [["--pace", "5"], ["--pace", "nan"], ["--limit", "0"]]
)
def test_refused_options(option: list[str]) -> None:
    with pytest.raises(SystemExit):
        script._parse(["run", *option])


def test_stop_and_resume(bench: _Bench) -> None:
    site = bench.site(10, 10, 10)
    pacer = script.Pacer(60)

    def stop_after_the_first_deck() -> None:
        if len(site.opened) == 2:
            pacer.stop()

    bench.clock.on_sleep = stop_after_the_first_deck
    with pytest.raises(script.StopRequestedError):
        bench.crawl(site, pacer=pacer).run()
    assert len(bench.decks()) == 1

    site.opened.clear()
    bench.clock.on_sleep = lambda: None
    assert not bench.crawl(site, limit=1).run()
    assert site.opened == ["page 1", deck_id(1)]
    site.opened.clear()
    assert bench.crawl(site).run()
    assert site.opened == ["page 1", deck_id(2)]
    assert len(bench.decks()) == 3


def test_a_page_that_fails_through_the_stop_is_no_failure(bench: _Bench) -> None:
    site = bench.site(10)
    site.failing = {deck_id(0)}
    pacer = script.Pacer(60)
    site.on_open = lambda: pacer.stop() if len(site.opened) == 2 else None
    run = bench.crawl(site, pacer=pacer)
    with pytest.raises(script.StopRequestedError):
        run.run()
    assert not run.collection.state.visits


def test_failed_pages(bench: _Bench) -> None:
    site = bench.site(10, 10, 10, 10)
    site.failing = {deck_id(0), deck_id(1)}
    run = bench.crawl(site)
    assert run.run()
    assert len(run.collection.state.visits) == 2  # the failed ones are not visited
    site.failing = {"page 1"}
    site.opened.clear()
    with pytest.raises(script.CrawlError, match="3 pages in a row"):
        bench.crawl(site).run()
    assert site.opened == ["page 1"] * 3


def test_decks_that_always_fail_block_no_run(bench: _Bench) -> None:
    site = bench.site(*[10] * 12)
    site.failing = {deck_id(0), deck_id(2), deck_id(4)}
    assert not bench.crawl(site, limit=6).run()
    site.opened.clear()
    run = bench.crawl(site)
    assert run.run()
    assert len(bench.decks()) == 9
    outcomes = [visit.outcome for visit in run.collection.state.visits.values()]
    assert outcomes.count(script.Outcome.FAILED) == 3
    site.opened.clear()
    assert bench.crawl(site).run()
    assert site.opened == ["page 1"]


def test_an_outage_drops_no_deck(bench: _Bench) -> None:
    site = bench.site(*[10] * 12)
    site.failing = {deck_id(number) for number in range(12)}
    for _ in range(3):
        run = bench.crawl(site)
        with pytest.raises(script.CrawlError, match="3 pages in a row"):
            run.run()
        assert not run.collection.state.visits
    site.failing = set()
    assert bench.crawl(site).run()
    assert len(bench.decks()) == 12


def test_neighbors_that_always_fail_block_one_run_only(bench: _Bench) -> None:
    site = bench.site(*[10] * 5)
    site.failing = {deck_id(number) for number in range(3)}
    with pytest.raises(script.CrawlError, match="3 pages in a row"):
        bench.crawl(site).run()
    assert bench.crawl(site).run()
    assert len(bench.decks()) == 2


def test_a_failed_deck_listed_twice_fails_once(bench: _Bench) -> None:
    site = bench.site(10, 10)
    site.failing = {deck_id(0)}
    site.pages = (
        listed((deck_id(0), "2 days ago"), (deck_id(1), "2 days ago")),
        *site.pages,
    )
    run = bench.crawl(site)
    assert run.run()
    assert site.opened.count(deck_id(0)) == 1
    assert len(run.collection.state.visits) == 1


@pytest.mark.parametrize("missing", ["format", "matchups"])
def test_a_list_without_the_filters_is_read_again(bench: _Bench, missing: str) -> None:
    site = bench.site(10)
    wanted = site.pages[0]
    site.pages = (
        listed((deck_id(5), "2 days ago"), fmt="Living Legend")
        if missing == "format"
        else wanted.replace("Has matchups", "Has a guide"),
    )

    def apply_the_filters() -> None:
        if len(site.opened) == 2:
            site.pages = (wanted,)

    site.on_open = apply_the_filters
    assert bench.crawl(site).run()
    assert site.opened == ["page 1", "page 1", deck_id(0)]


def test_a_changed_list_stops_the_crawl(bench: _Bench) -> None:
    site = _FakeSite(listed((deck_id(1), "in spring")))
    with pytest.raises(script.CrawlError, match="looks different"):
        bench.crawl(site).run()


def test_an_interrupted_store_is_finished_once(bench: _Bench) -> None:
    run = bench.crawl(bench.site(10))
    state = script.state_file(bench.folder)
    saved: list[bytes] = []
    save = run.collection._save

    def keep_every_state() -> None:
        save()
        saved.append(state.read_bytes())

    run.collection._save = keep_every_state
    assert run.run()
    state.write_bytes(saved[0])  # as if killed before the last save
    again = script.Collection(bench.database, bench.folder)
    assert len(bench.decks()) == 1
    assert not again.state.waiting
    (bench.folder / "deck-0001.json").unlink()
    (bench.folder / "manifest.json").unlink()
    state.write_bytes(saved[0])  # as if killed before the set had it
    script.Collection(bench.database, bench.folder)
    assert len(bench.decks()) == 1


def test_new_card_data_visits_an_unknown_card_again(bench: _Bench) -> None:
    site = bench.site(10)
    deck = bench.results[deck_id(0)]
    bench.results[deck_id(0)] = ImportFailedError("no", ("x is not in the card data",))
    assert bench.crawl(site).run()
    site.opened.clear()
    assert bench.crawl(site).run()
    assert site.opened == ["page 1"]
    bench.results[deck_id(0)] = deck
    bench.database = CardDatabase(
        {card.key: card for card in bench.database}, version="vault-2026-02-02-0123abcd"
    )
    assert bench.crawl(site).run()
    assert len(bench.decks()) == 1


def test_a_waiting_deck_with_a_renamed_card(bench: _Bench) -> None:
    assert bench.crawl(bench.site(6)).run()
    cards = {card.key: card for card in bench.database if card.key != STEELBLADE}
    fewer = CardDatabase(cards, version="vault-2026-02-02-0123abcd")
    collection = script.Collection(fewer, bench.folder)
    assert collection.finish() == 0
    (visit,) = collection.state.visits.values()
    assert visit.outcome is script.Outcome.UNKNOWN_CARD
    assert not collection.visited(next(iter(collection.state.visits)))


def test_damaged_state(bench: _Bench) -> None:
    state = script.state_file(bench.folder)
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text('{"version": 1, "visits": "Jane Doe"}', encoding="utf-8")
    with pytest.raises(script.CrawlError, match="damaged") as raised:
        script.Collection(bench.database, bench.folder)
    assert "Jane" not in str(raised.value)


# Chrome


class _FakeLocator:
    """Any locator: it finds itself, and nothing of an error or login page."""

    def __init__(self, page: _FakePage, name: str) -> None:
        self.page = page
        self.name = name

    def __getattr__(self, _name: str) -> _FakeLocator:
        return self

    def __call__(self, *_args: object, **_options: object) -> _FakeLocator:
        return self

    @property
    def first(self) -> _FakeLocator:
        return self

    def count(self) -> int:
        return int(self.name in self.page.shown)

    def is_checked(self) -> bool:
        return False

    def get_by_label(self, label: str, **_options: object) -> _FakeLocator:
        return _FakeLocator(self.page, label)

    def get_by_role(
        self, _role: str, name: str = "", **_options: object
    ) -> _FakeLocator:
        return _FakeLocator(self.page, name)

    def fill(self, text: str) -> None:
        self.page.actions.append(f"{self.name}={text}")

    def click(self) -> None:
        self.page.actions.append(self.name)

    def wait_for(self, **_options: object) -> None:
        if _options.get("state") == "detached" and self.count():
            raise script.PlaywrightError(self.page.url)


class _FakeDownload:
    """A download that lies in a file until it is deleted."""

    def __init__(self, file: Path) -> None:
        self.file = file

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_error: object) -> None:
        self.file.write_bytes(b"%PDF-")

    @property
    def value(self) -> _FakeDownload:
        return self

    def path(self) -> Path:
        return self.file

    def delete(self) -> None:
        self.file.unlink()


class _FakePage(_FakeLocator):
    """A page that logs what is done, with ``shown`` links and headings."""

    def __init__(self, file: Path) -> None:
        super().__init__(self, "")
        self.actions: list[str] = []
        self.shown: set[str] = set()
        self.url = ""
        self.file = file

    def goto(self, url: str, **_options: object) -> None:
        self.url = url

    def expect_download(self) -> _FakeDownload:
        return _FakeDownload(self.file)


@pytest.fixture
def page(tmp_path: Path) -> _FakePage:
    return _FakePage(tmp_path / "registration.pdf")


@pytest.fixture
def browser(
    page: _FakePage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> script.Browser:
    monkeypatch.setattr(script.Browser, "_page", lambda _self: page)
    return script.Browser(tmp_path)


def test_export_empties_the_personal_fields_and_leaves_no_file(
    page: _FakePage, browser: script.Browser
) -> None:
    assert browser.registration_pdf(PLACEHOLDER) == b"%PDF-"
    assert page.url == f"https://fabrary.net/decks/{PLACEHOLDER}"
    assert not page.file.exists()
    fields = ["Full name=", "GEM ID=", "Pronouns="]
    start = page.actions.index(fields[0])
    assert page.actions[start:] == [*fields, "Matchups", "Generate PDF"]


def test_refused_and_signed_out_pages(page: _FakePage, browser: script.Browser) -> None:
    page.shown = {"That's an error"}
    with pytest.raises(script.PageFailedError):
        browser.registration_pdf(PLACEHOLDER)
    page.shown = {"Log in"}
    with pytest.raises(script.CrawlError, match="login command") as raised:
        browser.list_page(1)
    assert PLACEHOLDER not in str(raised.value)
    assert not page.actions


def test_late_and_leftover_downloads_are_deleted(
    browser: script.Browser, tmp_path: Path
) -> None:
    left = tmp_path / "downloads" / "came-after-the-timeout"
    left.parent.mkdir()
    left.write_bytes(b"%PDF-")
    browser.registration_pdf(PLACEHOLDER)
    assert not left.exists()


def test_login_opens_an_ordinary_chrome(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chrome = tmp_path / "Google" / "Chrome" / "Application" / "chrome.exe"
    chrome.parent.mkdir(parents=True)
    chrome.touch()
    for name in ("PROGRAMFILES", "PROGRAMFILES(X86)"):
        monkeypatch.setenv(name, str(tmp_path))
    commands: list[list[str]] = []
    monkeypatch.setattr(
        script.subprocess, "run", lambda command, **_options: commands.append(command)
    )
    script.login(tmp_path)
    ((program, *options),) = commands
    assert program == str(chrome)
    assert f"--user-data-dir={script.profile_dir(tmp_path)}" in options
    assert options[-1] == "https://fabrary.net/login"
    assert not [each for each in options if "sandbox" in each or "remote" in each]


def test_the_crawl_keeps_the_sandbox_and_the_automation_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: dict[str, object] = {}

    class Playwright:
        chromium = property(lambda self: self)

        def start(self) -> Playwright:
            return self

        def stop(self) -> None:
            pass

        def close(self) -> None:
            pass

        def launch_persistent_context(
            self, _profile: Path, **options: object
        ) -> Playwright:
            started.update(options)
            return self

    monkeypatch.setattr(script, "sync_playwright", Playwright)
    with script.Browser(tmp_path):
        pass
    assert started["chromium_sandbox"] is True
    assert started["channel"] == "chrome"
    assert not {"args", "ignore_default_args", "user_agent"} & started.keys()


# Pdfs exported by hand

BLANK_SHEET = FIXTURES / "levia.pdf"
"""Any blank sheet: the importer is replaced, so only its first page counts."""


class _Export:
    """What the importer makes of a pdf in the watch tests."""

    def __init__(
        self,
        name: str,
        *,
        matchups: int = 1,
        fmt: Format | None = None,
        hero: CardKey = HERO,
    ) -> None:
        self.hero_key = hero
        self.name = name
        self.matchups = matchups
        self.format = fmt

    @property
    def pdf(self) -> _Export:
        return self

    def model_dump_json(self) -> str:
        return self.name


@pytest.fixture
def exports(monkeypatch: pytest.MonkeyPatch, results: Results) -> dict[bytes, _Export]:
    """Replace the importer: what each pdf's last bytes read as."""
    found: dict[bytes, _Export] = {}

    def parse(_database: CardDatabase, pdf: bytes) -> _Export:
        return found[pdf[-1:]]

    def read(_database: CardDatabase, parsed: _Export, **_facts: object) -> ReadDeck:
        result = results[parsed.name]
        assert isinstance(result, ReadDeck)
        return result

    monkeypatch.setattr(script, "parse_exports", parse)
    monkeypatch.setattr(script, "read_exports", read)
    return found


@pytest.fixture
def downloads(tmp_path: Path) -> Path:
    folder = tmp_path / "Downloads"
    folder.mkdir()
    return folder


def _watcher(bench: _Bench, downloads: Path) -> script.Watcher:
    collection = script.Collection(bench.database, bench.folder)
    return script.Watcher(downloads, collection, bench.database, SINCE)


@pytest.mark.parametrize("name", ["deck1.pdf", "cases/alpha01_standard_dots.pdf"])
def test_blank_sheets(name: str) -> None:
    assert script.sheet_kind((FIXTURES / name).read_bytes()) is script.Sheet.BLANK


_TOP = ("Full Name GEM ID", "Pronouns Date", "Hero Fai Event")


class _Document:
    """A sheet as pdfplumber reads it: blank, unless a test changes it."""

    def __init__(self) -> None:
        self.lines = [*_TOP, "Weapon / Equipment"]
        self.images = [{"top": 200}]
        self.annots: list[object] = []
        self.metadata = {"Producer": "jsPDF 2.5"}
        self.doc = SimpleNamespace(catalog={})
        self.pages = [self]

    def extract_text(self) -> str:
        return "\n".join(["DECK REGISTRATION SHEET", *self.lines])

    def extract_words(self) -> list[dict[str, object]]:
        return [{"text": "Pronouns", "bottom": 103}]


@pytest.fixture
def document(monkeypatch: pytest.MonkeyPatch) -> _Document:
    sheet = _Document()
    monkeypatch.setattr(
        script.pdfplumber, "open", lambda _file: contextlib.nullcontext(sheet)
    )
    return sheet


def test_the_made_up_sheet_is_blank(document: _Document) -> None:
    assert script.sheet_kind(b"") is script.Sheet.BLANK


@pytest.mark.parametrize(
    ("line", "text"),
    [
        (0, "Full Name Jane GEM ID"),
        (0, "Full Name GEM ID 7"),
        (0, "Full Name GEM ID\nJane"),
        (1, "Pronouns she Date"),
        (1, "Pronouns Date 2026-12-30"),
        (2, "Hero Fai Event Pro Tour"),
        (2, "Hero Fai Event Main Event"),
        (2, "Hero Fai Event\nPro Tour"),
        (3, ""),
    ],
)
def test_filled_sheets(document: _Document, line: int, text: str) -> None:
    document.lines[line] = text
    assert script.sheet_kind(b"") is script.Sheet.FILLED


@pytest.mark.parametrize(
    "change",
    [
        {"images": [{"top": 60}]},
        {"annots": ["Jane typed in a pdf program"]},
        {"doc": SimpleNamespace(catalog={"AcroForm": {}})},
        {"metadata": {"Producer": "Some Editor"}},
    ],
    ids=["name as image", "annotation", "form", "saved by another program"],
)
def test_changed_sheets_count_as_filled(
    document: _Document, change: dict[str, object]
) -> None:
    vars(document).update(change)
    assert script.sheet_kind(b"") is script.Sheet.FILLED


@pytest.mark.parametrize("error", [KeyError, AttributeError, IndexError, ValueError])
def test_damaged_pdfs_are_left(
    monkeypatch: pytest.MonkeyPatch, error: type[Exception]
) -> None:
    def fail(_file: object) -> None:
        raise error

    monkeypatch.setattr(script.pdfplumber, "open", fail)
    assert script.sheet_kind(b"") is script.Sheet.OTHER


def test_an_old_sheet_under_a_new_name_is_left(
    bench: _Bench, exports: dict[bytes, _Export], downloads: Path
) -> None:
    exports[b"1"] = _Export("deck")
    old, moved = downloads / "old.pdf", downloads.with_name("moved.pdf")
    for file in (old, moved):
        file.write_bytes(BLANK_SHEET.read_bytes() + b"1")
        os.utime(file, (1_000_000_000, 1_000_000_000))
    watcher = _watcher(bench, downloads)
    old.rename(downloads / "my sheet.pdf")
    moved.rename(downloads / "moved.pdf")
    for _ in range(3):
        watcher.poll()
    assert len(list(downloads.iterdir())) == 2
    assert watcher.count == 0


def test_a_download_that_paused_is_looked_at_again(
    bench: _Bench, exports: dict[bytes, _Export], downloads: Path
) -> None:
    exports[b"1"] = _Export("deck")
    bench.results["deck"] = read_deck(10)
    watcher = _watcher(bench, downloads)
    file = downloads / "slow.pdf"
    file.write_bytes(BLANK_SHEET.read_bytes()[:1000])
    for _ in range(3):
        watcher.poll()
    assert file.exists()
    file.write_bytes(BLANK_SHEET.read_bytes() + b"1")
    for _ in range(2):
        watcher.poll()
    assert not file.exists()


def test_watch_takes_only_new_blank_sheets(
    bench: _Bench,
    exports: dict[bytes, _Export],
    downloads: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sheet = BLANK_SHEET.read_bytes()
    exports[b"1"] = _Export("Secret deck")
    bench.results["Secret deck"] = read_deck(10)
    old = downloads / "old.pdf"
    old.write_bytes(sheet + b"1")
    watcher = _watcher(bench, downloads)
    others = {"invoice.pdf": b"%PDF-1.4 no sheet", "notes.txt": sheet + b"1"}
    for name, content in others.items():
        (downloads / name).write_bytes(content)
    new = downloads / "Jane Doe - Secret deck.PDF"
    new.write_bytes(sheet[:1000])
    watcher.poll()
    new.write_bytes(sheet + b"1")  # still growing at the first look
    watcher.poll()
    assert new.exists()
    watcher.poll()
    assert not new.exists()
    assert old.exists()
    assert all((downloads / name).exists() for name in others)
    (kept,) = bench.decks()
    assert kept.entry.updated == dt.date(2026, 12, 1)
    assert kept.entry.author_key is None
    out = capsys.readouterr().out
    assert out == (
        "Deck 1: added to the set (Dorinthea Ironsong, 10 opponent heroes)\n"
    )
    state = script.state_file(bench.folder).read_text(encoding="utf-8")
    assert "Secret" not in state + out

    monkeypatch.setattr(script, "sheet_kind", lambda _pdf: script.Sheet.FILLED)
    mine = downloads / "mine.pdf"
    mine.write_bytes(sheet + b"1")
    for _ in range(4):
        watcher.poll()
    assert mine.exists()
    assert capsys.readouterr().out.count("a field is filled in") == 1


def test_watch_answers(
    bench: _Bench,
    exports: dict[bytes, _Export],
    downloads: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    exports |= {
        b"1": _Export("deck"),
        b"2": _Export("deck"),  # the same deck, exported again
        b"3": _Export("legend", fmt=Format.LL),  # may be Classic Constructed
        b"4": _Export("other", matchups=0),
        b"5": _Export("silver", fmt=Format.SAGE),
        b"6": _Export("retired", fmt=Format.LL, hero=CardKey("Retired Hero")),
    }
    bench.results |= {"deck": read_deck(7), "legend": read_deck(3)}
    watcher = _watcher(bench, downloads)
    for number, (words, is_used) in enumerate(
        (
            ("Deck 1: waiting: 5 to 9", True),
            ("Deck 2: seen before: waiting", True),
            ("Deck 3: dropped: fewer than 5", True),
            ("left in the folder: it has no matchups", False),
            ("left in the folder: it is no Classic Constructed deck", False),
            ("left in the folder: it is no Classic Constructed deck", False),
        ),
        1,
    ):
        file = downloads / "registration.pdf"  # the browser uses the name again
        file.write_bytes(BLANK_SHEET.read_bytes() + str(number).encode())
        for _ in range(3):
            watcher.poll()
        (line,) = capsys.readouterr().out.splitlines()
        assert words in line
        assert file.exists() is not is_used
        file.unlink(missing_ok=True)
        watcher.poll()
    assert not bench.folder.exists()


def test_a_sheet_that_cannot_be_deleted_is_read_once(
    bench: _Bench,
    exports: dict[bytes, _Export],
    downloads: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    exports[b"1"] = _Export("deck")
    bench.results["deck"] = read_deck(10)
    watcher = _watcher(bench, downloads)
    (downloads / "sheet.pdf").write_bytes(BLANK_SHEET.read_bytes() + b"1")

    def locked(_file: Path) -> None:
        raise PermissionError

    monkeypatch.setattr(Path, "unlink", locked)
    for _ in range(4):
        watcher.poll()
    assert watcher.count == 1
    assert "delete it yourself" in capsys.readouterr().out


def test_watch_command(
    bench: _Bench,
    exports: dict[bytes, _Export],
    downloads: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    exports[b"1"] = _Export("deck")
    bench.results["deck"] = read_deck(10)
    monkeypatch.setattr(script, "installed_version", lambda: VERSION)
    monkeypatch.setattr(script.CardDatabase, "load", lambda _version: bench.database)
    stops: list[Callable[[], None]] = []
    monkeypatch.setattr(
        script.signal, "signal", lambda _signal, stop: stops.append(stop)
    )
    naps = itertools.count(1)

    def export_then_stop() -> None:
        nap = next(naps)
        if nap == 1:
            (downloads / "a.pdf").write_bytes(BLANK_SHEET.read_bytes() + b"1")
        elif nap == 10:
            stops[0]()

    bench.clock.on_sleep = export_then_stop
    options = ["--downloads", str(downloads), "--since", "2026-09-25"]
    assert script.main(["watch", *options]) == 0
    before, _, after = capsys.readouterr().out.partition("Deck 1: added to the set")
    assert "0 decks: " in before
    assert "Dorinthea Ironsong" in before.partition("0 decks: ")[2]
    assert "1 deck: Dorinthea Ironsong\n" in after
    assert "Visited so far: 1 decks" in after
    assert not list(downloads.iterdir())


# The commands


@pytest.fixture
def run_main(
    bench: _Bench, monkeypatch: pytest.MonkeyPatch
) -> Callable[[_FakeSite, list[str]], int]:
    """Return ``main(["run", ...])`` on a fake site."""
    monkeypatch.setattr(script, "installed_version", lambda: VERSION)
    monkeypatch.setattr(script.CardDatabase, "load", lambda _version: bench.database)
    monkeypatch.setattr(script.signal, "signal", lambda *_args: None)

    def run(site: _FakeSite, options: list[str]) -> int:
        browser = contextlib.nullcontext(site)
        monkeypatch.setattr(script, "Browser", lambda _folder: browser)
        return script.main(["run", "--since", "2026-09-25", *options])

    return run


def test_run_command(
    bench: _Bench,
    run_main: Callable[[_FakeSite, list[str]], int],
    capsys: pytest.CaptureFixture[str],
) -> None:
    site = bench.site(6, 7)
    today = dt.datetime.now(dt.UTC).date()
    made = deck_id(50, today)
    site.pages = (listed((deck_id(0), "2 hours ago"), (deck_id(1), "2 hours ago")),)
    site.pages += (listed((deck_id(60), "9 years ago")),)
    assert run_main(site, ["--limit", "1"]) == 0
    assert "The limit is reached" in capsys.readouterr().out
    assert not bench.folder.exists()  # the waiting deck waits for the list's end
    assert run_main(site, []) == 0
    assert "2 waiting decks of rare heroes added" in capsys.readouterr().out
    assert len(bench.decks()) == 2
    site.failing = {"page 1"}
    assert run_main(site, []) == 1
    assert "3 pages in a row failed" in capsys.readouterr().err
    unclear = "20 years ago"
    site.failing = set()
    site.pages = (listed((made, "just then"), (deck_id(61), unclear)),)
    assert run_main(site, []) == 0
    assert "1 skipped: maybe not updated since" in capsys.readouterr().out


def test_status_and_finish_need_no_browser(
    bench: _Bench,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert bench.crawl(bench.site(6)).run()
    capsys.readouterr()
    monkeypatch.setattr(script, "installed_version", lambda: VERSION)
    monkeypatch.setattr(script.CardDatabase, "load", lambda _version: bench.database)
    monkeypatch.delattr(script, "sync_playwright")
    assert script.main(["status"]) == 0
    assert "1 waiting: 5 to 9 opponent heroes" in capsys.readouterr().out
    assert script.main(["finish"]) == 0
    assert "1 waiting decks of rare heroes added" in capsys.readouterr().out
    assert len(bench.decks()) == 1


@pytest.mark.slow
def test_real_exports(
    pinned_card_db: CardDatabase, clock: _Clock, tmp_path: Path
) -> None:
    """A redacted export with plans for many heroes goes into the set."""
    exports = {deck_id(1): "deck1.pdf", deck_id(2): "long_notes.pdf"}

    class Exports(_FakeSite):
        def registration_pdf(self, deck: str) -> bytes:
            return (FIXTURES / exports[deck]).read_bytes()

    old = (deck_id(99), "8 months ago")
    site = Exports(listed(*((each, "2 days ago") for each in exports), old))
    collection = script.Collection(pinned_card_db, tmp_path / "set")
    run = script.Crawl(
        site, collection, pinned_card_db, script.Pacer(60), SINCE, now=lambda: NOW
    )
    assert run.run()
    assert [visit.outcome for visit in run.collection.state.visits.values()] == [
        script.Outcome.STORED,
        script.Outcome.NOT_EXACT,
    ]
    (kept,) = load_set(pinned_card_db, tmp_path / "set").decks
    assert kept.deck.split.kind is SplitKind.EXACT
