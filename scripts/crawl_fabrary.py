"""Collect public Fabrary decks with matchups for the private scoring set.

    uv run python scripts/crawl_fabrary.py watch
    uv run python scripts/crawl_fabrary.py status
    uv run python scripts/crawl_fabrary.py finish

``watch`` waits for the decklist registration pdfs that you export by hand in your
own browser: it reads each one from the downloads folder, adds the decks worth
keeping to the scoring set and deletes the file. Ctrl+C stops it. ``finish`` adds
the waiting smaller decks of rare heroes and ``status`` counts what was found. How
to use it and what it keeps: ``docs/fabrary.md`` "Collecting public decks".

``run`` does the same without hands, with an automated Chrome that ``login`` signs
in. Don't use it unless Fabrary agrees (owner decision): the login of its Chrome
was ended soon after the first tries.

Rules of this script (owner decisions): never disguise the automated browser,
never call Fabrary's API or read the answers its pages get, open only paths that
robots.txt allows (check it before adding one), and never show or
store a deck's link, id, name or author. Error texts of the importer and of
Playwright can quote them, so they are not shown either.
"""

import argparse
import contextlib
import datetime as dt
import hashlib
import io
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from enum import StrEnum
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol, Self, override

import pdfplumber
from pdfplumber.utils.exceptions import MalformedPDFException, PdfminerException
from platformdirs import user_downloads_path
from playwright.sync_api import Error as PlaywrightError, sync_playwright
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from fab_sideboard_companion import paths
from fab_sideboard_companion.cards.database import (
    DEFAULT_DATA_DIR,
    CardDatabase,
    CardDataError,
    installed_version,
)
from fab_sideboard_companion.cards.legality import (
    LEGALITY_FILE,
    PRE_RELEASE_PREFIX,
    LegalityError,
    load_legality_data,
)
from fab_sideboard_companion.domain.enums import Format
from fab_sideboard_companion.domain.rules import StoredKey
from fab_sideboard_companion.importers import ImportFailedError, parse_exports
from fab_sideboard_companion.importers.scoring.exports import read_exports
from fab_sideboard_companion.importers.scoring.folder import (
    MANIFEST_FILE,
    ScoringSetError,
    add_deck,
    author_key,
    load_set,
)
from fab_sideboard_companion.importers.scoring.reading import (
    ReadDeck,
    ScoringImportError,
)
from fab_sideboard_companion.importers.scoring.schema import (
    ScoringDeck,
    SourceKind,
    SplitKind,
    is_target,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from pdfplumber.pdf import PDF
    from playwright.sync_api import BrowserContext, Page, Playwright

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.importers.scoring.folder import LoadedDeck

SITE = "https://fabrary.net"
LIST_URL = (
    f"{SITE}/decks?tab=public&format=Classic+Constructed&hasMatchups=true&page={{page}}"
)
"""Fabrary sorts it by update, newest first; ``update_bounds`` relies on it."""

LISTED_FORMAT = "Classic Constructed"

DEFAULT_PACE = 60.0
MIN_PACE = 30.0
"""Seconds between two page openings; list pages count too."""
MAX_FAILURES = 3
"""Pages in a row that may fail before the crawl stops."""
DECK_FAILURES = 2
"""Runs in which a deck's page may fail before the deck is dropped."""

FULL_BAR = 10
"""Opponent heroes a deck needs to be kept."""
LOW_BAR = 5
"""What is enough for a hero with fewer than ``ENOUGH_DECKS`` decks in the set."""
ENOUGH_DECKS = 3

_UNKNOWN_CARD = "not in the card data"
_ULID = r"[0-9A-HJKMNP-TV-Z]{26}"
_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ULID_TIME_LENGTH = 10


class CrawlError(Exception):
    """The crawl can't go on; the message says why and names no deck."""


class PageFailedError(Exception):
    """A page did not load or did not do what it should."""


class StopRequestedError(Exception):
    """The user asked the crawl to stop."""


# The page that lists the decks


@dataclass(frozen=True, slots=True)
class ListedDeck:
    """A deck of the list page: never show or store ``deck_id`` and ``author``."""

    deck_id: str = field(repr=False)
    author: str = field(default="", repr=False)
    updated: str = ""
    """Fabrary's words for the last update, such as ``3 weeks ago``."""
    is_wanted_format: bool = False
    has_matchups: bool = False


class _ListParser(HTMLParser):
    """Read what the list page says about each deck.

    Trap: a deck's name can start with "Updated" too, so text in headings and
    links is never read.
    """

    def __init__(self) -> None:
        super().__init__()
        self.decks: list[ListedDeck] = []
        self._in_link = False

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "svg" and dict(attrs).get("aria-label") == "Has matchups":
            self._change(lambda deck: replace(deck, has_matchups=True))
        if tag != "a":
            return
        self._in_link = True
        link = dict(attrs).get("href") or ""
        if match := re.fullmatch(rf"/decks/({_ULID})", link):
            self.decks.append(ListedDeck(match[1]))
        elif match := re.fullmatch(r"/profiles/([\w-]+)", link):
            author = match[1]
            self._change(lambda deck: replace(deck, author=author))

    @override
    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            self._in_link = False

    @override
    def handle_data(self, data: str) -> None:
        if self._in_link:
            return
        if match := re.fullmatch(r"Updated (.+)", data.strip()):
            words = match[1]
            self._change(lambda deck: replace(deck, updated=words))
        elif data.strip() == LISTED_FORMAT:
            self._change(lambda deck: replace(deck, is_wanted_format=True))

    def _change(self, change: Callable[[ListedDeck], ListedDeck]) -> None:
        """Add a fact to the last deck; the page's head comes before any."""
        if self.decks:
            self.decks[-1] = change(self.decks[-1])


def read_list(html: str) -> tuple[ListedDeck, ...]:
    """Return the decks of the list page's HTML, in its order."""
    parser = _ListParser()
    parser.feed(html)
    parser.close()
    return tuple(parser.decks)


# When a deck was updated

_UNIT_DAYS = {
    "second": (0, 0),
    "minute": (0, 0),
    "hour": (1 / 24, 1 / 24),
    "day": (1, 1),
    "week": (7, 7),
    "month": (28, 31),
    "year": (365, 366),
}
"""The fewest and most days of Fabrary's units."""


@dataclass(frozen=True, slots=True)
class UpdateBounds:
    """The first and last day a deck can have been updated on (UTC)."""

    earliest: dt.date
    latest: dt.date


def _words_bounds(words: str, now: dt.datetime) -> UpdateBounds | None:
    """Return the days that ``3 weeks ago``, ``last month`` or ``yesterday`` may mean.

    How Fabrary rounds is not known, so a unit more and a unit less are possible.
    """
    if match := re.fullmatch(r"(\d+) ([a-z]+?)s? ago", words):
        count, unit = int(match[1]), match[2]
    elif match := re.fullmatch(r"(?:last|a|an) ([a-z]+)(?: ago)?", words):
        count, unit = 1, match[1]
    elif words == "yesterday":
        count, unit = 1, "day"
    else:
        return None
    if unit not in _UNIT_DAYS:
        return None
    fewest, most = _UNIT_DAYS[unit]
    try:
        earliest = now - dt.timedelta(days=(count + 1) * most)
        latest = now - dt.timedelta(days=(count - 1) * fewest)
    except OverflowError:
        return None
    return UpdateBounds(earliest.date(), latest.date())


def created_on(deck_id: str) -> dt.date | None:
    """Return the day a deck was made: a ULID starts with its time."""
    milliseconds = 0
    for letter in deck_id[:_ULID_TIME_LENGTH]:
        milliseconds = milliseconds * len(_CROCKFORD) + _CROCKFORD.index(letter)
    try:
        return dt.datetime.fromtimestamp(milliseconds / 1000, dt.UTC).date()
    except OverflowError, OSError, ValueError:
        return None


def update_bounds(
    decks: Sequence[ListedDeck], now: dt.datetime
) -> tuple[UpdateBounds | None, ...]:
    """Return when each deck of a list page can have been updated.

    A deck was updated no earlier than it was made, and, as the list is sorted,
    no earlier than any deck below it. ``None``: the words can't be read.
    """
    found: list[UpdateBounds | None] = []
    floor = dt.date.min
    for deck in reversed(decks):
        bounds = _words_bounds(deck.updated, now)
        if bounds is None:
            found.append(None)
            continue
        made = created_on(deck.deck_id) or dt.date.min
        floor = max(floor, bounds.earliest, min(made, bounds.latest))
        latest = max(bounds.latest, floor)
        found.append(UpdateBounds(floor, latest))
    return tuple(reversed(found))


def last_set_release(releases: Mapping[str, dt.date | None], today: dt.date) -> dt.date:
    """Return the release date of the newest set, from product release dates.

    Only real sets have a "Pre-release - <set>" product; promo, armory and
    event products don't.

    Raises:
        CrawlError: no set is out yet.

    """
    products = {name.casefold(): date for name, date in releases.items()}
    dates = [
        date
        for name, date in products.items()
        if date is not None
        and date <= today
        and f"{PRE_RELEASE_PREFIX}{name}" in products
    ]
    if not dates:
        msg = "The card data names no released set; give a date with --since."
        raise CrawlError(msg)
    return max(dates)


# What the crawl remembers


class Outcome(StrEnum):
    """What became of a visited deck; the state file holds the values."""

    STORED = "stored"
    COPY = "copy"
    WAITING = "waiting"
    FEW = "few"
    NOT_EXACT = "not-exact"
    UNKNOWN_CARD = "unknown-card"
    UNREADABLE = "unreadable"
    FAILED = "failed"


OUTCOME_TEXTS = {
    Outcome.STORED: "added to the set",
    Outcome.COPY: "the same as a deck of the set",
    Outcome.WAITING: f"waiting: {LOW_BAR} to {FULL_BAR - 1} opponent heroes",
    Outcome.FEW: f"dropped: fewer than {LOW_BAR} opponent heroes",
    Outcome.NOT_EXACT: "dropped: main and sideboard can't be told apart exactly",
    Outcome.UNKNOWN_CARD: "dropped: a card is not in the card data",
    Outcome.UNREADABLE: "dropped: the pdf can't be read",
    Outcome.FAILED: f"dropped: the page failed in {DECK_FAILURES} runs",
}


_STATE_CONFIG = ConfigDict(frozen=True, extra="forbid")


class Visit(BaseModel):
    """A visited deck: its outcome, and the card data that didn't know a card."""

    model_config = _STATE_CONFIG

    outcome: Outcome
    card_data: str | None = None


class WaitingDeck(BaseModel):
    """A read deck that is not in the set (yet)."""

    model_config = _STATE_CONFIG

    visit: str
    hero: StoredKey
    updated: dt.date
    author_key: str | None
    deck: ScoringDeck

    def opponents(self) -> int:
        """Return ``changed_opponents`` of the deck."""
        return changed_opponents(self.deck)


class State(BaseModel):
    """The crawl's memory, a file beside the set: hashes instead of deck ids."""

    model_config = ConfigDict(extra="forbid")

    version: Literal[1] = 1
    visits: dict[str, Visit] = Field(default_factory=dict)
    waiting: list[WaitingDeck] = Field(default_factory=list)
    failures: dict[str, int] = Field(default_factory=dict)
    """In how many runs a deck's page failed."""


def state_file(folder: Path) -> Path:
    """Return the state file of the set in ``folder``: beside it, not in it."""
    return folder.with_name(f"{folder.name}-crawl.json")


def changed_opponents(deck: ScoringDeck) -> int:
    """Count the different opponent heroes whose plan changes a card."""
    return len(
        {
            matchup.opponent
            for matchup in deck.matchups
            if not is_target(matchup.opponent)
            and (matchup.cards_in or matchup.cards_out)
        }
    )


class Collection:
    """The scoring set and the crawl's memory of it."""

    def __init__(self, database: CardDatabase, folder: Path) -> None:
        """Load the state and finish what an interrupted run left.

        Raises:
            CrawlError: the state file is damaged.
            ScoringSetError: the set's manifest is damaged.

        """
        self._database = database
        self._folder = folder
        self._file = state_file(folder)
        self.state = self._load()
        for deck in list(self.state.waiting):
            if deck.opponents() >= FULL_BAR:
                self._store(deck)

    def _load(self) -> State:
        try:
            data = self._file.read_bytes()
        except FileNotFoundError:
            return State()
        with contextlib.suppress(ValidationError):
            return State.model_validate_json(data)
        msg = f"The crawl's memory {self._file} is damaged; move it away to start over."
        raise CrawlError(msg)

    def _save(self) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._file.with_name(f"{self._file.name}.tmp")
        temporary.write_text(self.state.model_dump_json(indent=1), encoding="utf-8")
        temporary.replace(self._file)

    def _set_decks(self) -> tuple[LoadedDeck, ...]:
        if not (self._folder / MANIFEST_FILE).exists():
            return ()
        return load_set(self._database, self._folder).decks

    def visited(self, visit: str) -> bool:
        """Whether a deck needs no visit; new card data may know its unknown card."""
        known = self.state.visits.get(visit)
        if known is None:
            return False
        return (
            known.outcome is not Outcome.UNKNOWN_CARD
            or known.card_data == self._database.version
        )

    def record(self, visit: str, outcome: Outcome) -> None:
        """Remember what became of a visited deck."""
        unknown = outcome is Outcome.UNKNOWN_CARD
        card_data = self._database.version if unknown else None
        self.state.visits[visit] = Visit(outcome=outcome, card_data=card_data)
        self._save()

    def failed_before(self, visit: str) -> bool:
        """Whether a deck's page failed in an earlier run."""
        return visit in self.state.failures

    def record_failure(self, visit: str) -> None:
        """Remember a deck whose page failed; drop it when it fails again."""
        count = self.state.failures.pop(visit, 0) + 1
        if count >= DECK_FAILURES:
            self.record(visit, Outcome.FAILED)
        else:
            self.state.failures[visit] = count
            self._save()

    def add(self, deck: WaitingDeck) -> Outcome:
        """Keep a deck: in the set, or waiting when it only passes the low bar."""
        self.state.visits[deck.visit] = Visit(outcome=Outcome.WAITING)
        self.state.waiting.append(deck)
        self._save()  # first, so that a crash before the set has it loses nothing
        return self._store(deck) if deck.opponents() >= FULL_BAR else Outcome.WAITING

    def _store(self, deck: WaitingDeck) -> Outcome:
        """Move a waiting deck into the set, unless the set has the same deck."""
        outcome = Outcome.COPY
        if not any(
            other.entry.hero == deck.hero and other.deck == deck.deck
            for other in self._set_decks()
        ):
            outcome = self._add_to_set(deck)
        self.state.waiting.remove(deck)
        if outcome is Outcome.UNKNOWN_CARD:
            # Without its card data version, so that the next run reads it anew.
            self.state.visits[deck.visit] = Visit(outcome=outcome)
            self._save()
        else:
            self.record(deck.visit, outcome)
        return outcome

    def _add_to_set(self, deck: WaitingDeck) -> Outcome:
        read = ReadDeck(deck.hero, Format.CC, deck.updated, deck.deck)
        try:
            add_deck(
                self._database,
                read,
                SourceKind.CRAWL,
                author_key=deck.author_key,
                folder=self._folder,
            )
        except ScoringSetError:
            # The manifest was just read, so it is the deck: newer card data
            # renamed one of its cards while it was waiting.
            return Outcome.UNKNOWN_CARD
        return Outcome.STORED

    def take(self, pdf: bytes, visit: str, author: str | None, updated: dt.date) -> str:
        """Read a registration pdf, keep or drop its deck; return what to tell."""
        outcome, details = Outcome.UNREADABLE, ""
        read = None
        try:
            parsed = parse_exports(self._database, pdf=pdf)
            read = read_exports(self._database, parsed, updated=updated, fmt=Format.CC)
        except ImportFailedError as error:
            unknown = [each for each in error.problems if _UNKNOWN_CARD in each]
            if unknown:
                outcome = Outcome.UNKNOWN_CARD
            # Only lines of the card table: a matchup's problem quotes its name.
            lines = [each for each in unknown if each.startswith("page ")]
            details = "".join(f"\n  {line.partition(';')[0]}" for line in lines)
        except ScoringImportError:
            outcome = Outcome.FEW  # no matchup against a clear opponent
        except ValueError:
            pass  # a deck the scoring set's schema refuses
        if read is not None:
            opponents = changed_opponents(read.deck)
            details = f" ({read.hero.name}, {opponents} opponent heroes)"
            if read.deck.split.kind is not SplitKind.EXACT:
                outcome = Outcome.NOT_EXACT
            elif opponents < LOW_BAR:
                outcome = Outcome.FEW
            else:
                deck = WaitingDeck(
                    visit=visit,
                    hero=read.hero,
                    updated=read.updated,
                    author_key=author,
                    deck=read.deck,
                )
                return f"{OUTCOME_TEXTS[self.add(deck)]}{details}"
        self.record(visit, outcome)
        return f"{OUTCOME_TEXTS[outcome]}{details}"

    def hero_counts(self) -> Counter[CardKey]:
        """Count each hero's decks, the waiting ones too."""
        kept = [
            each.entry.hero
            for each in self._set_decks()
            if each.entry.format is Format.CC
        ]
        return Counter([*kept, *(deck.hero for deck in self.state.waiting)])

    def finish(self) -> int:
        """Give rare heroes their waiting decks, most opponents first.

        Return how many went into the set.
        """
        counts: Counter[CardKey] = Counter(
            each.entry.hero
            for each in self._set_decks()
            if each.entry.format is Format.CC
            and changed_opponents(each.deck) >= LOW_BAR
        )
        waiting: defaultdict[CardKey, list[WaitingDeck]] = defaultdict(list)
        for deck in self.state.waiting:
            waiting[deck.hero].append(deck)
        added = 0
        for hero, decks in sorted(waiting.items()):
            for deck in sorted(decks, key=WaitingDeck.opponents, reverse=True):
                if counts[hero] >= ENOUGH_DECKS:
                    break
                if self._store(deck) is Outcome.STORED:
                    counts[hero] += 1
                    added += 1
        return added


# The crawl


class Site(Protocol):
    """The pages the crawl opens; both raise ``PageFailedError``."""

    def list_page(self, number: int) -> str:
        """Open a page of the deck list and return its HTML."""

    def registration_pdf(self, deck_id: str) -> bytes:
        """Open a deck and return its registration pdf, leaving no file."""


class Pacer:
    """Keeps page openings apart, and notices a request to stop."""

    def __init__(self, seconds: float) -> None:
        """Wait ``seconds`` between two pages."""
        self._seconds = seconds
        self._next = 0.0
        self.stopped = False

    def stop(self, *_signal: object) -> None:
        """Stop at the next wait (a signal handler)."""
        self.stopped = True

    def wait(self) -> None:
        """Wait until the next page may be opened.

        Raises:
            StopRequestedError: a stop was requested.

        """
        # Short naps: on Windows a signal doesn't end a long one.
        while not self.stopped and (left := self._next - time.monotonic()) > 0:
            time.sleep(min(left, 0.5))
        if self.stopped:
            raise StopRequestedError
        self._next = time.monotonic() + self._seconds


def _say(line: str) -> None:
    sys.stdout.write(f"{line}\n")
    sys.stdout.flush()


@dataclass(slots=True)
class Crawl:
    """One run over the list of public decks."""

    site: Site
    collection: Collection
    database: CardDatabase
    pacer: Pacer
    since: dt.date
    limit: int | None = None
    now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC)
    opened: int = 0
    unclear: set[str] = field(default_factory=set)
    """Decks (hashes) whose update may be before ``since``."""
    _failures: int = 0
    _failed: list[str] = field(default_factory=list)
    """Decks that failed since the last page that worked."""
    _tried: set[str] = field(default_factory=set)
    """Decks that failed in this run: a moving list can show one twice."""

    def run(self) -> bool:
        """Visit the new decks; return whether the list was read to its end.

        Raises:
            StopRequestedError: a stop was requested.
            CrawlError: too many pages failed, or the list looks different.

        """
        page = 1
        while True:
            decks = self._open(lambda number=page: self._list(number))
            if decks is None:
                self._count_failure()
                continue  # the same page again
            bounds = update_bounds(decks, self.now())
            if not any(bounds):
                msg = "The deck list looks different: no deck with an update date."
                raise CrawlError(msg)
            for deck, when in zip(decks, bounds, strict=True):
                if when is not None and when.latest < self.since:
                    return True
                if not self._visit(deck, when):
                    return False
            page += 1

    def _list(self, number: int) -> tuple[ListedDeck, ...]:
        """Read a list page; other decks mean that the filters don't apply (yet)."""
        decks = read_list(self.site.list_page(number))
        if not all(deck.is_wanted_format and deck.has_matchups for deck in decks):
            raise PageFailedError
        return decks

    def _count_failure(self) -> None:
        self._failures += 1
        if self._failures >= MAX_FAILURES:
            # Known in the next run, so that it gets past them; dropped only there.
            for visit in self._failed:
                if not self.collection.failed_before(visit):
                    self.collection.record_failure(visit)
            msg = f"{MAX_FAILURES} pages in a row failed; try again later."
            raise CrawlError(msg)

    def _open[T](self, load: Callable[[], T]) -> T | None:
        """Open a page after the pause; ``None`` when it failed."""
        self.pacer.wait()
        try:
            result = load()
        except PageFailedError:
            if self.pacer.stopped:  # Ctrl+C reaches Chrome too
                raise StopRequestedError from None
            return None
        self._failures = 0
        # Only now: while nothing loads, the failures are not the decks' fault.
        for visit in self._failed:
            self.collection.record_failure(visit)
        self._failed.clear()
        return result

    def _visit(self, deck: ListedDeck, when: UpdateBounds | None) -> bool:
        """Visit a deck that is new; return ``False`` when the limit is reached."""
        # The same salted hash as for authors; the prefixes keep them apart.
        visit = author_key(f"fabrary-deck:{deck.deck_id}")
        if visit in self._tried or self.collection.visited(visit):
            return True
        if when is None or when.earliest < self.since:
            self.unclear.add(visit)
            return True
        if self.limit is not None and self.opened >= self.limit:
            return False
        self.opened += 1
        pdf = self._open(lambda: self.site.registration_pdf(deck.deck_id))
        if pdf is None:
            _say(f"Deck {self.opened}: the page failed")
            self._failed.append(visit)
            self._tried.add(visit)
            # A deck that always fails must not stop every run at the same place.
            if not self.collection.failed_before(visit):
                self._count_failure()
            return True
        author = author_key(f"fabrary-author:{deck.author}") if deck.author else None
        result = self.collection.take(pdf, visit, author, when.earliest)
        _say(f"Deck {self.opened}: {result}")
        return True


# Pdfs exported by hand

SHEET_HEADER = ("DECK REGISTRATION SHEET", "Full Name GEM ID", "Pronouns Date")
"""How the text of a registration pdf starts when its personal fields are empty."""
POLL_SECONDS = 1.0


class Sheet(StrEnum):
    """What a pdf in the downloads folder is."""

    BLANK = "blank"
    """A registration sheet as Fabrary made it, with no field filled in."""
    FILLED = "filled"
    """Maybe someone's own sheet, for a tournament: never used or deleted."""
    OTHER = "other"


_DAMAGED_PDF = (
    PdfminerException,
    MalformedPDFException,
    ValueError,
    TypeError,
    LookupError,
    AttributeError,
)
"""As in the importer's reader (``importers/fabrary/pdf/reader.py``)."""


def _is_untouched(document: PDF) -> bool:
    """Whether a pdf is as Fabrary made it: pdf programs type into annotations."""
    return (
        str(document.metadata.get("Producer", "")).startswith("jsPDF")
        and "AcroForm" not in document.doc.catalog
        and not any(page.annots for page in document.pages)
    )


def sheet_kind(pdf: bytes) -> Sheet:
    """Tell a registration sheet from other pdfs, by the top of its first page.

    ``BLANK`` leads to the file's deletion, so any doubt makes it ``FILLED``.
    """
    try:
        with pdfplumber.open(io.BytesIO(pdf)) as document:
            page = document.pages[0]
            lines = page.extract_text().splitlines()
            labels = page.extract_words()
            images = page.images
            untouched = _is_untouched(document)
    except _DAMAGED_PDF:
        return Sheet.OTHER
    if lines[:1] != [SHEET_HEADER[0]]:
        return Sheet.OTHER
    ends = [word["bottom"] for word in labels if word["text"] == "Pronouns"]
    hero, table = (*lines[3:5], "", "")[:2]
    blank = (
        untouched
        and tuple(lines[:3]) == SHEET_HEADER
        # The event's name would follow its label, or stand below it.
        and hero.split().count("Event") == 1
        and hero.endswith("Event")
        and table.startswith("Weapon / Equipment")
        and bool(ends)
        # Fabrary draws a name with unusual letters as an image.
        and not any(image["top"] < ends[0] for image in images)
    )
    return Sheet.BLANK if blank else Sheet.FILLED


class Watcher:
    """Takes the registration pdfs that arrive in a folder.

    Only files made while it runs, and of those only blank registration sheets
    of Classic Constructed decks with matchups, are used and then deleted.
    """

    def __init__(
        self, folder: Path, collection: Collection, database: CardDatabase, day: dt.date
    ) -> None:
        """Leave the files alone that are already in ``folder``.

        ``day`` is stored as the update date: the pdf has none.
        """
        self._folder = folder
        self._collection = collection
        self._database = database
        self._day = day
        self._heroes = {card.key for card in database.heroes(Format.CC)}
        self._started = time.time() - 1  # file times are a little coarse
        self._old = set(self._pdfs())
        self._sizes: dict[Path, int] = {}
        self._left: dict[Path, int] = {}
        """The files looked at and left alone, by size: a download may go on."""
        self.count = 0

    def _pdfs(self) -> list[Path]:
        return [
            file for file in self._folder.iterdir() if file.suffix.casefold() == ".pdf"
        ]

    def poll(self) -> None:
        """Take each new pdf that has stopped growing."""
        files = self._pdfs()
        # A deleted file's name may come again ("registration.pdf").
        self._old.intersection_update(files)
        self._left = {file: self._left[file] for file in files if file in self._left}
        for file in files:
            if file in self._old:
                continue
            try:
                facts = file.stat()
                if facts.st_mtime < self._started:
                    continue  # an old file that was renamed or moved here
                size = facts.st_size
                if self._left.get(file) == size:
                    continue
                if not size or self._sizes.get(file) != size:
                    self._sizes[file] = size
                    continue
                pdf = file.read_bytes()
            except OSError:
                continue  # the browser still holds it
            self._sizes.pop(file)
            if not self._take(file, pdf):
                self._left[file] = size

    def _take(self, file: Path, pdf: bytes) -> bool:
        """Use a pdf and delete it; return ``False`` when it was left alone."""
        kind = sheet_kind(pdf)
        if kind is Sheet.OTHER:
            return False
        reason = "a field is filled in" if kind is Sheet.FILLED else self._refusal(pdf)
        if reason:
            _say(f"A registration sheet was left in the folder: {reason}")
            return False
        self.count += 1
        _say(f"Deck {self.count}: {self._read(pdf)}")
        try:
            file.unlink()
        except OSError:
            _say("  its pdf can't be deleted: delete it yourself")
            return False
        return True

    def _refusal(self, pdf: bytes) -> str:
        """Return why a sheet is not used at all, or ``""``."""
        try:
            parsed = parse_exports(self._database, pdf=pdf)
        except ImportFailedError:
            return ""  # its problems are told when it is read
        if parsed.pdf is None or not parsed.pdf.matchups:
            return "it has no matchups, export it again with Matchups ticked"
        # A deck read as Living Legend may be Classic Constructed all the same,
        # but not when its hero can't be played there.
        if (
            parsed.format not in {None, Format.CC, Format.LL}
            or parsed.hero_key not in self._heroes
        ):
            return f"it is no {LISTED_FORMAT} deck"
        return ""

    def _read(self, pdf: bytes) -> str:
        """Read a blank sheet; return what to tell."""
        text = hashlib.sha256(pdf).hexdigest()
        with contextlib.suppress(ImportFailedError):
            parsed = parse_exports(self._database, pdf=pdf)
            if parsed.pdf is not None:
                # The file differs with every export, the content doesn't.
                text = parsed.pdf.model_dump_json()
        digest = hashlib.sha256(text.encode()).hexdigest()
        visit = author_key(f"fabrary-sheet:{digest}")
        if self._collection.visited(visit):
            outcome = self._collection.state.visits[visit].outcome
            return f"seen before: {OUTCOME_TEXTS[outcome]}"
        return self._collection.take(pdf, visit, None, self._day)


# Chrome


def crawl_dir() -> Path:
    """Return the private folder of the crawl's Chrome, in the user data folder."""
    return paths.scoring_salt_file().with_name("fabrary-crawl")


def profile_dir(folder: Path) -> Path:
    """Return Chrome's profile in the crawl's folder."""
    return folder / "chrome"


def find_chrome() -> str:
    """Return the installed Chrome's program.

    Raises:
        CrawlError: there is none in the usual places.

    """
    folders = (
        os.environ.get(name)
        for name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")
    )
    places = [
        Path(folder, "Google", "Chrome", "Application", "chrome.exe")
        for folder in folders
        if folder
    ]
    places.append(Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"))
    found = next((str(place) for place in places if place.is_file()), None)
    found = found or shutil.which("google-chrome")
    if found is None:
        msg = "Google Chrome is not installed."
        raise CrawlError(msg)
    return found


def login(folder: Path) -> None:
    """Show Fabrary's login page in Chrome until the user closes the window.

    The user signs in by hand in an ordinary Chrome, with the crawl's profile:
    the sign-in doesn't work in a browser that a program drives.

    Raises:
        CrawlError: Chrome is not installed.

    """
    profile = profile_dir(folder)
    profile.mkdir(parents=True, exist_ok=True)
    options = ("--no-first-run", "--no-default-browser-check")
    command = [find_chrome(), f"--user-data-dir={profile}", *options, f"{SITE}/login"]
    subprocess.run(command, check=False, stderr=subprocess.DEVNULL)


class Browser:
    """Fabrary in the installed Chrome, with a profile of its own.

    Chrome lets no program drive the everyday profile. The profile holds the
    owner's Fabrary login.
    """

    def __init__(self, folder: Path) -> None:
        """Keep the profile and the short-lived downloads in ``folder``."""
        self._profile = profile_dir(folder)
        self._downloads = folder / "downloads"
        self._playwright: Playwright | None = None
        self._context: BrowserContext | None = None

    def __enter__(self) -> Self:
        """Start Chrome.

        Raises:
            CrawlError: Chrome is missing, or its profile is in use.

        """
        self._profile.mkdir(parents=True, exist_ok=True)
        self._empty_downloads()
        self._playwright = sync_playwright().start()
        try:
            self._context = self._playwright.chromium.launch_persistent_context(
                self._profile,
                channel="chrome",
                headless=False,
                chromium_sandbox=True,  # Playwright turns it off by default
                downloads_path=self._downloads,
                handle_sigint=False,
            )
        except PlaywrightError:
            self._playwright.stop()
            msg = "Chrome can't be started: is it installed, and the crawl's Chrome closed?"
            raise CrawlError(msg) from None
        return self

    def __exit__(self, *_error: object) -> None:
        """Close Chrome and delete any download that is left."""
        with contextlib.suppress(PlaywrightError):
            if self._context is not None:
                self._context.close()
        with contextlib.suppress(PlaywrightError):
            if self._playwright is not None:
                self._playwright.stop()
        self._empty_downloads()

    def _empty_downloads(self) -> None:
        """Delete the downloads, those of a killed run or a slow export too."""
        self._downloads.mkdir(parents=True, exist_ok=True)
        for file in self._downloads.iterdir():
            with contextlib.suppress(OSError):  # Chrome still writes it: next time
                file.unlink()

    def _page(self) -> Page:
        if self._context is None:
            raise PageFailedError
        return (
            self._context.pages[0] if self._context.pages else self._context.new_page()
        )

    def _goto(self, url: str, wanted: str) -> Page:
        """Open a page and wait for the selector ``wanted``.

        Raises:
            CrawlError: Chrome is not signed in.
            PageFailedError: Fabrary shows its error page, or nothing.
            PlaywrightError: the page did not load.

        """
        page = self._page()
        page.goto(url, wait_until="domcontentloaded")
        failed = page.get_by_role("heading", name="That's an error")
        page.locator(wanted).first.or_(failed).first.wait_for()
        if page.get_by_role("link", name="Log in", exact=True).count():
            # The link also shows for a moment while the login is read.
            with contextlib.suppress(PlaywrightError):
                page.get_by_role("link", name="Log in", exact=True).wait_for(
                    state="detached", timeout=10_000
                )
            if page.get_by_role("link", name="Log in", exact=True).count():
                msg = "Chrome is not signed in to Fabrary: run the login command."
                raise CrawlError(msg)
        if failed.count():
            raise PageFailedError
        return page

    def list_page(self, number: int) -> str:
        """Open a page of the deck list (``Site``)."""
        try:
            page = self._goto(LIST_URL.format(page=number), "main a[href^='/decks/']")
            page.wait_for_timeout(2000)  # the filters apply after the first draw
            return page.locator("main").inner_html()
        except PlaywrightError:
            raise PageFailedError from None

    def registration_pdf(self, deck_id: str) -> bytes:
        """Export a deck's registration pdf with empty personal fields (``Site``)."""
        actions = "main button[aria-label='Deck actions']"
        self._empty_downloads()  # an export that came after its timeout
        try:
            page = self._goto(f"{SITE}/decks/{deck_id}", actions)
            page.locator(actions).first.click()
            page.get_by_role("menuitem", name="Print registration sheet").click()
            dialog = page.get_by_role("dialog").last
            for label in ("Full name", "GEM ID", "Pronouns"):
                dialog.get_by_label(label, exact=True).fill("")
            matchups = dialog.get_by_role("checkbox", name="Matchups")
            if not matchups.is_checked():
                # The label lies over the box, so the box itself can't be clicked.
                matchups.locator("xpath=ancestor::label[1]").click()
            with page.expect_download() as download:
                dialog.get_by_role("button", name="Generate PDF").click()
            try:
                return Path(download.value.path()).read_bytes()
            finally:
                download.value.delete()
        except PlaywrightError, OSError:
            raise PageFailedError from None


# The command line


def _pace(text: str) -> float:
    pace = float(text)
    if not pace >= MIN_PACE:
        msg = f"at least {MIN_PACE:.0f} seconds"
        raise argparse.ArgumentTypeError(msg)
    return pace


def _count(text: str) -> int:
    count = int(text)
    if count < 1:
        msg = "at least 1"
        raise argparse.ArgumentTypeError(msg)
    return count


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", maxsplit=1)[0])
    commands = parser.add_subparsers(dest="command", required=True)
    watch = commands.add_parser("watch", help="take the pdfs you export by hand")
    watch.add_argument(
        "--downloads",
        type=Path,
        help="where your browser saves files (default: your downloads folder)",
    )
    commands.add_parser("login", help="sign the automated Chrome in to Fabrary")
    run = commands.add_parser(
        "run", help="visit decks automatically: only if Fabrary agrees"
    )
    run.add_argument(
        "--pace",
        type=_pace,
        default=DEFAULT_PACE,
        help="seconds between two pages (default: %(default).0f)",
    )
    run.add_argument("--limit", type=_count, help="stop after this many decks")
    for command in (watch, run):
        command.add_argument(
            "--since",
            type=dt.date.fromisoformat,
            help="only decks updated since this day (default: the last set release)",
        )
    finish = commands.add_parser("finish", help="add waiting decks of rare heroes")
    status = commands.add_parser("status", help="count what was found")
    for command in (watch, run, finish, status):
        command.add_argument(
            "--folder",
            type=Path,
            help="the scoring set (default: the user data folder's)",
        )
    return parser.parse_args(argv)


def _report(collection: Collection) -> None:
    outcomes = Counter(visit.outcome for visit in collection.state.visits.values())
    _say(f"Visited so far: {outcomes.total()} decks")
    for outcome in Outcome:
        if outcomes[outcome]:
            _say(f"  {outcomes[outcome]} {OUTCOME_TEXTS[outcome]}")


def _since(args: argparse.Namespace) -> dt.date:
    if args.since is not None:
        return args.since
    file = DEFAULT_DATA_DIR / installed_version() / LEGALITY_FILE
    today = dt.datetime.now(dt.UTC).date()
    return last_set_release(load_legality_data(file).release_dates, today)


def _stoppable(seconds: float) -> Pacer:
    """Return a pacer that Ctrl+C stops."""
    pacer = Pacer(seconds)
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), pacer.stop)
    return pacer


def _report_heroes(collection: Collection, database: CardDatabase) -> None:
    """List the heroes by how many decks they have, those without any first."""
    counts = collection.hero_counts()
    names: defaultdict[int, list[str]] = defaultdict(list)
    for key in sorted({*counts, *(card.key for card in database.heroes(Format.CC))}):
        names[min(counts[key], ENOUGH_DECKS)].append(key.name)
    for count, heroes in sorted(names.items()):
        more = " or more" if count == ENOUGH_DECKS else ""
        noun = "deck" if count == 1 else "decks"
        _say(f"{count}{more} {noun}: {'; '.join(heroes)}")


def _watch(args: argparse.Namespace, database: CardDatabase, folder: Path) -> int:
    since = _since(args)
    downloads = args.downloads or user_downloads_path()
    collection = Collection(database, folder)
    pacer = _stoppable(POLL_SECONDS)
    watcher = Watcher(downloads, collection, database, since)
    _report_heroes(collection, database)
    _say(
        f"\nExport decks updated since {since}, with Matchups ticked, no name filled in"
    )
    _say("Every such pdf is deleted once it is read: don't export your own decks now")
    _say(f"Waiting for new registration pdfs in {downloads} (Ctrl+C stops)")
    with contextlib.suppress(StopRequestedError):
        while True:
            pacer.wait()
            watcher.poll()
    _say("\nStopped")
    _report_heroes(collection, database)
    _report(collection)
    return 0


def _run(args: argparse.Namespace, database: CardDatabase, folder: Path) -> int:
    since = _since(args)
    collection = Collection(database, folder)
    pacer = _stoppable(args.pace)
    _say(f"Decks updated since {since}, a page every {args.pace:.0f} seconds")
    code = 0
    with Browser(crawl_dir()) as browser:
        crawl = Crawl(browser, collection, database, pacer, since, args.limit)
        try:
            if crawl.run():
                added = collection.finish()
                _say(f"The list is done; {added} waiting decks of rare heroes added")
            else:
                _say("The limit is reached; run again to go on")
        except StopRequestedError:
            _say("Stopped; run again to go on")
        except CrawlError as error:
            sys.stderr.write(f"crawl_fabrary: {error}\n")
            code = 1
    _report(collection)
    if crawl.unclear:
        _say(f"  {len(crawl.unclear)} skipped: maybe not updated since {since}")
    return code


def main(argv: list[str] | None = None) -> int:
    """Run a command; return a process exit code."""
    args = _parse(argv)
    try:
        if args.command == "login":
            _say("Sign in to Fabrary in the new window, then close that window")
            login(crawl_dir())
            _say("Closed; `run --limit 1` shows whether the sign-in worked")
            return 0
        database = CardDatabase.load(installed_version())
        folder = args.folder or paths.scoring_dir()
        if args.command == "run":
            return _run(args, database, folder)
        if args.command == "watch":
            return _watch(args, database, folder)
        collection = Collection(database, folder)
        if args.command == "finish":
            _say(f"{collection.finish()} waiting decks of rare heroes added")
        _report(collection)
    except (
        CrawlError,
        CardDataError,
        LegalityError,
        ScoringSetError,
        OSError,
    ) as error:
        sys.stderr.write(f"crawl_fabrary: {error}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
