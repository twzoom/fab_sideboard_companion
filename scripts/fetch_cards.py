"""Download the pinned flesh-and-blood-cards card database.

Fetches the English ``card.json`` of one tagged release of
https://github.com/the-fab-cube/flesh-and-blood-cards into
``data/cards/<version>/card.json`` and records the version in
``data/cards/VERSION``. Run it with ``uv run python scripts/fetch_cards.py``.

The download is untrusted data: it is checked against the SHA-256 pinned in
``data/cards/card.sha256`` and then only parsed as JSON, never executed. An
existing file with the right hash is kept, so the script is safe to run again.
See ``docs/card_data.md``.
"""

import hashlib
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import httpx

from fab_sideboard_companion.cards.database import CardDataError, pinned_card_sha256

if TYPE_CHECKING:
    from collections.abc import Callable

VERSION = "v8.2.0"
"""Pinned release tag (latest stable release, published 2026-06-30)."""

URL = (
    "https://raw.githubusercontent.com/the-fab-cube/flesh-and-blood-cards/"
    f"{VERSION}/json/english/card.json"
)
CARDS_DIR = Path(__file__).resolve().parent.parent / "data" / "cards"
TIMEOUT = httpx.Timeout(30.0, read=120.0)


class FetchError(Exception):
    """The download failed or does not match the pinned card database."""


def download(url: str) -> bytes:
    """Return the body of ``url``; raise ``FetchError`` on any HTTP failure."""
    try:
        with httpx.Client(timeout=TIMEOUT, follow_redirects=True) as client:
            response = client.get(url)
            response.raise_for_status()
    except httpx.HTTPError as error:
        msg = f"could not download {url}: {error}"
        raise FetchError(msg) from error
    return response.content


def verify(content: bytes, expected_sha256: str) -> int:
    """Check the hash and JSON shape of ``content``; return the card count."""
    digest = hashlib.sha256(content).hexdigest()
    if digest != expected_sha256:
        msg = f"SHA-256 mismatch: expected {expected_sha256}, got {digest}"
        raise FetchError(msg)
    try:
        cards = json.loads(content)
    except ValueError as error:
        msg = f"card.json is not valid JSON: {error}"
        raise FetchError(msg) from error
    if not isinstance(cards, list) or not all(
        isinstance(card, dict) and "name" in card for card in cards
    ):
        msg = "card.json is not a list of card objects"
        raise FetchError(msg)
    return len(cards)


def _write_atomic(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp")
    tmp.write_bytes(content)
    tmp.replace(path)


def fetch(
    cards_dir: Path = CARDS_DIR,
    get: Callable[[str], bytes] = download,
    expected_sha256: str | None = None,
) -> Path:
    """Make sure the pinned ``card.json`` is in ``cards_dir``; return its path.

    ``expected_sha256`` defaults to the pin for ``VERSION`` in
    ``cards_dir/card.sha256``, the one place the hash is pinned
    (``CardDatabase.load`` checks the same pin on every load).
    """
    if expected_sha256 is None:
        expected_sha256 = pinned_sha256(cards_dir)
    target = cards_dir / VERSION / "card.json"
    if not _is_current(target, expected_sha256):
        content = get(URL)
        verify(content, expected_sha256)
        _write_atomic(target, content)
    _write_atomic(cards_dir / "VERSION", f"{VERSION}\n".encode())
    return target


def pinned_sha256(cards_dir: Path = CARDS_DIR) -> str:
    """Return the pinned SHA-256 of ``VERSION``; raise ``FetchError`` if unpinned."""
    try:
        return pinned_card_sha256(cards_dir, VERSION)
    except CardDataError as error:
        raise FetchError(str(error)) from error


def _is_current(target: Path, expected_sha256: str) -> bool:
    if not target.is_file():
        return False
    try:
        verify(target.read_bytes(), expected_sha256)
    except FetchError:
        return False  # stale or corrupt: download again
    return True


def main() -> int:
    """Fetch the pinned card database; return a process exit code."""
    try:
        target = fetch()
    except FetchError as error:
        sys.stderr.write(f"fetch_cards: {error}\n")
        return 1
    count = len(json.loads(target.read_bytes()))
    sys.stdout.write(f"{VERSION}: {count} cards in {target}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
