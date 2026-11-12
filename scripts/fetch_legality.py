"""Fetch a Classic Constructed and Silver Age legality snapshot from the card vault.

Legend Story Studios' card vault (https://cardvault.fabtcg.com) is the official
source of legality and bans; the community data set lags behind it (see
``docs/card_data.md``). Its API is undocumented and unauthenticated, so this
script is polite: sequential requests, a delay between them, retries with
backoff, and a modest request count:

1. ``advanced-search/?language=en`` lists every card (``card_id``, name, pitch,
   type line; no legality), 1,000 per page.
2. ``advanced-search/?language=en&legal_formats=<format>`` lists the cards
   legal in each format.
3. A hero missing from a format's legal list although it is of the right age
   for the format (adult for CC, young for SAGE) gets its card page
   ``card_id/<card_id>/``, whose ``card_legality`` says ``banned`` or
   ``not legal``, and whether the hero is legal in the vault's Living Legend
   format (then it is a Living Legend when not legal in CC). Other cards missing from a legal list are ``banned`` when the
   pinned community data has them programmatically legal in that format (and,
   in CC, not a Living Legend), else ``not legal``.

The snapshot is written to ``data/cards/legality/vault-<date>.json`` and pinned
by ``data/cards/legality.sha256`` (``<sha256>  <path>``). It needs the pinned
community ``card.json`` (``scripts/fetch_cards.py``). Downloads are parsed as
JSON only, never executed. Run it with ``uv run python scripts/fetch_legality.py``.
It prints a report: request count, cards the two sources match differently,
and legality differences from the community data. It fails without writing if
a community hero or decklist card has no vault entry (``KNOWN_MISSING`` lists
the accepted exceptions).
"""

import datetime as dt
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from fab_sideboard_companion.cards.legality import (
    LEGALITY_POINTER,
    VAULT_FORMATS,
    LegalityError,
    LegalityIndex,
    LegalitySnapshot,
    VaultCard,
    VaultStatus,
    vault_key,
)
from fab_sideboard_companion.cards.mapping import card_key, map_cards
from fab_sideboard_companion.cards.schema import load_raw_cards
from fab_sideboard_companion.domain.enums import Format, LegalitySource

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from fab_sideboard_companion.cards.schema import RawCard
    from fab_sideboard_companion.domain.cards import Card

BASE_URL = "https://api.cardvault.fabtcg.com/carddb/api/v1/"
"""API root; every path needs its trailing slash (a missing one is a 301)."""

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
)
PAGE_SIZE = 1000
"""The API caps ``page_size`` at 1000."""
DELAY = 1.0
"""Seconds between requests."""
RETRIES = 3
TIMEOUT = httpx.Timeout(30.0, read=120.0)
MAX_PAGES = 50
"""Safety stop for pagination."""

CARDS_DIR = Path(__file__).resolve().parent.parent / "data" / "cards"

KNOWN_MISSING = frozenset({"Bank Breaker", "Inner Chi", "Intellect Penalty"})
"""Community card names that count toward a decklist but have no vault entry.

``Intellect Penalty`` is a Macro, not a playable card. ``Bank Breaker`` and
``Inner Chi`` are back faces that the community data also lists as standalone
printings; the vault has them only on their double-faced cards. They keep the
community flags.
"""

LIVING_LEGEND_FORMAT = "Living Legend"
"""Vault format in which Living Legend heroes stay legal."""

_AGE = {Format.CC: False, Format.SAGE: True}
"""Whether a format's heroes are young."""


class FetchError(Exception):
    """A request failed or the vault returned data of an unexpected shape."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class SearchRow(_Model):
    """One row of ``advanced-search``: one card, shown as one printing."""

    card_id: str
    printed_name: str
    printed_pitch: Literal[1, 2, 3, 4] | None
    printed_typebox: str


class SearchPage(_Model):
    """A page of ``advanced-search`` results."""

    count: int
    next: str | None
    results: list[SearchRow]


class FormatLegality(_Model):
    """A card's status in one format, from its card page."""

    legality: VaultStatus


class CardPage(_Model):
    """The part of a ``card_id/<id>/`` result we use."""

    card_id: str
    card_legality: dict[str, FormatLegality]


class CardPageResult(_Model):
    """The ``card_id/<id>/`` response: a one-card list."""

    results: list[CardPage]


class VaultClient:
    """Sequential, rate-limited GETs against the vault API; counts requests."""

    def __init__(
        self,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        delay: float = DELAY,
    ) -> None:
        """Create the HTTP client (``transport`` is for tests)."""
        self._client = httpx.Client(
            base_url=BASE_URL,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            timeout=TIMEOUT,
            transport=transport,
        )
        self._sleep = sleep
        self._delay = delay
        self.requests = 0

    def close(self) -> None:
        """Close the HTTP connection pool."""
        self._client.close()

    def get(self, path: str, params: Mapping[str, str | int] | None = None) -> bytes:
        """Return the body of ``BASE_URL + path``; retry server errors and 429.

        Raises:
            FetchError: on a client error, or when the retries run out.

        """
        error: Exception | None = None
        for attempt in range(RETRIES):
            if self.requests:
                self._sleep(self._delay * 2**attempt)
            self.requests += 1
            try:
                response = self._client.get(path, params=params)
            except httpx.HTTPError as exc:
                error = exc
                continue
            if response.status_code == httpx.codes.OK:
                return response.content
            error = FetchError(f"HTTP {response.status_code}")
            if not (
                response.status_code == httpx.codes.TOO_MANY_REQUESTS
                or response.is_server_error
            ):
                break
        msg = f"could not fetch {BASE_URL}{path} {dict(params or {})}: {error}"
        raise FetchError(msg)

    def get_model[M: BaseModel](
        self, model: type[M], path: str, params: Mapping[str, str | int] | None = None
    ) -> M:
        """GET ``path`` and validate the JSON body as ``model``."""
        content = self.get(path, params)
        try:
            return model.model_validate_json(content)
        except ValidationError as error:
            msg = f"unexpected response from {path}: {error}"
            raise FetchError(msg) from error

    def search(self, **params: str) -> list[SearchRow]:
        """Return every row of an ``advanced-search`` query, page by page."""
        rows: list[SearchRow] = []
        for page in range(1, MAX_PAGES + 1):
            query = {**params, "page_size": PAGE_SIZE, "page": page}
            result = self.get_model(SearchPage, "advanced-search/", query)
            rows.extend(result.results)
            if result.next is None:
                if len(rows) != result.count:
                    msg = f"search {params}: got {len(rows)} of {result.count} cards"
                    raise FetchError(msg)
                return rows
        msg = f"search {params}: more than {MAX_PAGES} pages"
        raise FetchError(msg)

    def card_legality(self, card_id: str) -> dict[str, VaultStatus]:
        """Return a card's status per vault format name from its card page."""
        result = self.get_model(CardPageResult, f"card_id/{card_id}/")
        if len(result.results) != 1 or result.results[0].card_id != card_id:
            msg = f"card page {card_id!r} did not return exactly that card"
            raise FetchError(msg)
        return {
            name: entry.legality
            for name, entry in result.results[0].card_legality.items()
        }


def _is_hero(row: SearchRow) -> bool:
    return "Hero" in row.printed_typebox.split()


def _is_young(row: SearchRow) -> bool:
    return "Young" in row.printed_typebox.split()


def _inferred_status(community: RawCard | None, fmt: Format) -> VaultStatus:
    if community is None:
        return "not legal"
    if fmt is Format.CC:
        legal = community.cc_legal and not community.cc_living_legend
    else:
        legal = community.silver_age_legal
    return "banned" if legal else "not legal"


def build_snapshot(
    client: VaultClient,
    community: Iterable[RawCard],
    community_version: str,
    fetched: dt.date,
) -> LegalitySnapshot:
    """Fetch the vault's legality for every card and build a snapshot."""
    by_key: dict[tuple[str, int], RawCard] = {}
    for raw in community:
        by_key.setdefault(vault_key(raw.name, int(raw.pitch or 0)), raw)
    rows = client.search(language="en")
    legal = {
        fmt: {row.card_id for row in client.search(language="en", legal_formats=name)}
        for fmt, name in VAULT_FORMATS.items()
    }
    cards: list[VaultCard] = []
    for row in sorted(rows, key=lambda row: row.card_id):
        raw = by_key.get(vault_key(row.printed_name, row.printed_pitch or 0))
        status: dict[Format, VaultStatus] = {}
        checked = living_legend = False
        for fmt in VAULT_FORMATS:
            if row.card_id in legal[fmt]:
                status[fmt] = "legal"
            elif _is_hero(row) and _is_young(row) == _AGE[fmt]:
                page = client.card_legality(row.card_id)
                status = {f: page.get(n, "not legal") for f, n in VAULT_FORMATS.items()}
                checked = True
                living_legend = (
                    status[Format.CC] != "legal"
                    and page.get(LIVING_LEGEND_FORMAT) == "legal"
                )
                break
            else:
                status[fmt] = _inferred_status(raw, fmt)
        cards.append(
            VaultCard(
                card_id=row.card_id,
                name=row.printed_name,
                pitch=row.printed_pitch or 0,
                cc=status[Format.CC],
                sage=status[Format.SAGE],
                checked=checked,
                living_legend=living_legend,
            )
        )
    return LegalitySnapshot(
        source=BASE_URL,
        fetched=fetched.isoformat(),
        community_version=community_version,
        requests=client.requests,
        cards=cards,
    )


def serialize(snapshot: LegalitySnapshot) -> bytes:
    """Return the snapshot as JSON, one card per line (readable git diffs)."""
    head = snapshot.model_dump(exclude={"cards"})
    lines = [
        json.dumps(
            card.model_dump(exclude_defaults=True),
            ensure_ascii=False,
            separators=(",", ":"),
        )
        for card in snapshot.cards
    ]
    header = json.dumps(head, ensure_ascii=False, indent=1)[:-2]
    body = ",\n  ".join(lines)
    return f'{header},\n "cards": [\n  {body}\n ]\n}}\n'.encode()


def write_snapshot(cards_dir: Path, snapshot: LegalitySnapshot) -> Path:
    """Write the snapshot and point ``legality.sha256`` at it; return its path."""
    content = serialize(snapshot)
    relative = f"legality/vault-{snapshot.fetched}.json"
    target = cards_dir / relative
    _write_atomic(target, content)
    digest = hashlib.sha256(content).hexdigest()
    _write_atomic(cards_dir / LEGALITY_POINTER, f"{digest}  {relative}\n".encode())
    return target


def _write_atomic(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp")
    tmp.write_bytes(content)
    tmp.replace(path)


def _status(card: Card, fmt: Format) -> str:
    if not card.legality[fmt]:
        retired = card.living_legend and fmt is Format.CC
        return "not legal (Living Legend)" if retired else "not legal"
    return "banned" if card.banned[fmt] else "legal"


def report(raws: list[RawCard], snapshot: LegalitySnapshot) -> tuple[list[str], bool]:
    """Compare the snapshot with the community data.

    Returns the report lines and whether the snapshot is usable: every
    community hero and decklist card (not a back face or token) has a vault
    entry, apart from ``KNOWN_MISSING``.
    """
    index = LegalityIndex(snapshot.cards)
    community = map_cards(raws)
    vault = map_cards(raws, index)
    lines = [f"{snapshot.requests} requests, {len(snapshot.cards)} vault cards"]
    renamed: list[str] = []
    for raw in raws:
        entry = index.get(card_key(raw))
        if entry is not None and entry.name != raw.name:
            renamed.append(f"  {entry.name!r} ({entry.pitch}) = {raw.name!r}")
    renamed.sort()
    lines += [f"{len(renamed)} names differ (matched by normalization):", *renamed]
    missing = [
        card
        for card in vault.values()
        if card.legality_source is LegalitySource.COMMUNITY
    ]
    blocking = [
        card
        for card in missing
        if (card.is_hero or card.counts_toward_decklist)
        and card.key.name not in KNOWN_MISSING
    ]
    lines.append(f"{len(missing)} community cards not in the vault:")
    lines += [
        f"  {card.key}{' (back face)' if card.is_back_face else ''}"
        for card in sorted(missing, key=lambda card: card.key)
    ]
    matched = {vault_key(raw.name, int(raw.pitch or 0)) for raw in raws}
    extra = [c for c in snapshot.cards if vault_key(c.name, c.pitch) not in matched]
    lines.append(f"{len(extra)} vault cards not in the community data")
    for fmt in Format:
        changed = [
            key
            for key, card in vault.items()
            if card.legality_source is LegalitySource.VAULT
            and _status(card, fmt) != _status(community[key], fmt)
        ]
        lines.append(
            f"{fmt.value}: {len(changed)} cards differ from the community data"
        )
        lines += [
            f"  hero {key}: {_status(community[key], fmt)} -> "
            f"{_status(vault[key], fmt)}"
            for key in sorted(changed)
            if vault[key].is_hero
        ]
    if blocking:
        lines.append("ERROR: heroes or decklist cards missing from the vault:")
        lines += [f"  {card.key}" for card in blocking]
    return lines, not blocking


def fetch(
    cards_dir: Path = CARDS_DIR,
    client: VaultClient | None = None,
    today: dt.date | None = None,
) -> tuple[Path, list[str]]:
    """Fetch, check and write a snapshot; return its path and the report."""
    version = (cards_dir / "VERSION").read_text(encoding="utf-8").strip()
    card_json = cards_dir / version / "card.json"
    if not card_json.is_file():
        msg = f"{card_json} not found; run scripts/fetch_cards.py first"
        raise FetchError(msg)
    raws = load_raw_cards(card_json)
    vault = client or VaultClient()
    try:
        snapshot = build_snapshot(
            vault, raws, version, today or dt.datetime.now(dt.UTC).astimezone().date()
        )
    finally:
        vault.close()
    try:
        lines, usable = report(raws, snapshot)
    except LegalityError as error:
        raise FetchError(str(error)) from error
    if not usable:
        raise FetchError("\n".join(lines))
    return write_snapshot(cards_dir, snapshot), lines


def main() -> int:
    """Fetch a legality snapshot; return a process exit code."""
    try:
        target, lines = fetch()
    except FetchError as error:
        sys.stderr.write(f"fetch_legality: {error}\n")
        return 1
    sys.stdout.write("\n".join([*lines, f"wrote {target}"]) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
