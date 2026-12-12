"""Download the pinned Tesseract text recognition model (``eng.traineddata``).

Fetches the English "fast" model of one tagged release of
https://github.com/tesseract-ocr/tessdata_fast (Apache-2.0, see
``src/fab_sideboard_companion/importers/fabrary/ocr/NOTICE``) into ``src/fab_sideboard_companion/importers/fabrary/ocr/``. The importer reads card names that a
Fabrary PDF prints as images with it (``importers/fabrary/name_images.py``).
Run it with ``uv run python scripts/fetch_ocr_model.py``.

The download is untrusted data: it is checked against the SHA-256 pinned in
``src/fab_sideboard_companion/importers/fabrary/ocr/model.sha256`` (the one place the hash is pinned; the importer
checks the same pin before every use) and only handed to Tesseract as a
model. An existing file with the right hash is kept, so the script is safe to
run again. The model is committed, so this is only needed to restore it or
to move to a new pin.
"""

import hashlib
import sys
from typing import TYPE_CHECKING

import httpx

from fab_sideboard_companion.importers.fabrary.name_images import (
    OCR_DIR,
    OcrModelError,
    pinned_model,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

RELEASE = "4.1.0"
"""Pinned tessdata_fast release tag."""
COMMIT = "65727574dfcd264acbb0c3e07860e4e9e9b22185"
"""The commit of ``RELEASE``: the URL names it, so the download can't move."""
URL = f"https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/{COMMIT}/"
TIMEOUT = httpx.Timeout(30.0, read=120.0)


class FetchError(Exception):
    """The download failed or does not match the pinned model."""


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


def verify(content: bytes, expected_sha256: str) -> None:
    """Raise ``FetchError`` unless ``content`` has the pinned SHA-256."""
    digest = hashlib.sha256(content).hexdigest()
    if digest != expected_sha256:
        msg = f"SHA-256 mismatch: expected {expected_sha256}, got {digest}"
        raise FetchError(msg)


def fetch(ocr_dir: Path = OCR_DIR, get: Callable[[str], bytes] = download) -> Path:
    """Make sure the pinned model is in ``ocr_dir``; return its path."""
    try:
        expected_sha256, name = pinned_model(ocr_dir)
    except OcrModelError as error:
        raise FetchError(str(error)) from error
    target = ocr_dir / name
    if target.is_file():
        try:
            verify(target.read_bytes(), expected_sha256)
        except FetchError:
            pass  # stale or corrupt: download again
        else:
            return target
    content = get(URL + name)
    verify(content, expected_sha256)
    tmp = target.with_name(f"{target.name}.tmp")
    tmp.write_bytes(content)
    tmp.replace(target)
    return target


def main() -> int:
    """Fetch the pinned model; return a process exit code."""
    try:
        target = fetch()
    except FetchError as error:
        sys.stderr.write(f"fetch_ocr_model: {error}\n")
        return 1
    sys.stdout.write(f"tessdata_fast {RELEASE}: {target}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
