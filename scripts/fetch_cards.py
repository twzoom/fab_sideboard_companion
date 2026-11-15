"""Download the card data from Legend Story Studios' official card vault.

Fetches ``public_card_data.csv`` (the "Download Card Data" link on
https://cardvault.fabtcg.com) into ``data/cards/<version>/`` with a local
``SHA256SUMS`` file, and records the version in ``data/cards/VERSION``. Run it
with ``uv run python scripts/fetch_cards.py``.

The URL always serves the latest data, so nothing is pinned: the version is
``vault-YYYY-MM-DD-<first 8 hex of the SHA-256>`` (download date, content).
Data identical to a version already on disk keeps that version. The download is
untrusted data: it is only parsed as CSV, never executed, and it must load as a
card database (with the pinned legality snapshot) before anything is written.
Earlier version folders are kept. See ``docs/card_data.md``.
"""

import datetime as dt
import hashlib
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import httpx

from fab_sideboard_companion.cards.database import (
    CARD_FILE,
    HASH_FILE,
    VERSION_FILE,
    CardDatabase,
    CardDataError,
    card_data_version,
    check_card_data,
)
from fab_sideboard_companion.cards.legality import LegalityError, load_pinned_snapshot
from fab_sideboard_companion.cards.schema import parse_raw_cards

if TYPE_CHECKING:
    from collections.abc import Callable

URL = "https://d1pn9y8e99aays.cloudfront.net/public_card_data.csv"
"""The card vault's "Download Card Data" file (about 34 MB)."""

USER_AGENT = "fab-sideboard-companion (card data fetch)"
"""A plain client name."""

CARDS_DIR = Path(__file__).resolve().parent.parent / "data" / "cards"
TIMEOUT = httpx.Timeout(30.0, read=120.0)


class FetchError(Exception):
    """The download failed or is not usable card data."""


def download(url: str) -> bytes:
    """Return the body of ``url``; raise ``FetchError`` on any HTTP failure."""
    try:
        with httpx.Client(
            timeout=TIMEOUT,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
        ) as client:
            response = client.get(url)
            response.raise_for_status()
    except httpx.HTTPError as error:
        msg = f"could not download {url}: {error}"
        raise FetchError(msg) from error
    return response.content


def verify(content: bytes, cards_dir: Path) -> CardDatabase:
    """Load ``content`` as a card database with the pinned legality snapshot."""
    try:
        raws = parse_raw_cards(content.decode("utf-8"))
        return CardDatabase.from_raw(raws, load_pinned_snapshot(cards_dir))
    except UnicodeDecodeError as error:
        msg = f"the card data is not UTF-8: {error}"
        raise FetchError(msg) from error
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
        if (folder / HASH_FILE).read_text(encoding="utf-8").startswith(digest):
            return folder.name
    return None


def fetch(
    cards_dir: Path = CARDS_DIR,
    get: Callable[[str], bytes] = download,
    today: dt.date | None = None,
) -> tuple[str, int]:
    """Download, check and install the card data; return its version and size.

    The size is the number of cards in the database. ``today`` defaults to
    the local date.
    """
    content = get(URL)
    digest = hashlib.sha256(content).hexdigest()
    database = verify(content, cards_dir)
    version = _existing_version(cards_dir, digest)
    if version is None:
        version = card_data_version(
            today or dt.datetime.now().astimezone().date(), digest
        )
        folder = cards_dir / version
        _write_atomic(folder / CARD_FILE, content)
        _write_atomic(folder / HASH_FILE, f"{digest}  {CARD_FILE}\n".encode())
    try:
        check_card_data(cards_dir, version)
    except CardDataError as error:
        raise FetchError(str(error)) from error
    _write_atomic(cards_dir / VERSION_FILE, f"{version}\n".encode())
    return version, len(database)


def main() -> int:
    """Fetch the card data; return a process exit code."""
    try:
        version, count = fetch()
    except FetchError as error:
        sys.stderr.write(f"fetch_cards: {error}\n")
        return 1
    sys.stdout.write(f"{version}: {count} cards in {CARDS_DIR / version}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
