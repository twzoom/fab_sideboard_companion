"""Download the heroes' art from the card vault's image links.

The vault's CSV links the whole card image of every printing (546 x 763). For
each hero this module downloads one image and keeps only the art box, without
the card frame, in ``data/cards/hero_art/``. The folder is shared by all card
data versions and is only ever added to: a hero whose file exists is not
downloaded again (delete the file to fetch it anew).

Everything downloaded is untrusted data. The client follows no redirects, takes
only the vault's image host, caps the size and decodes the image with Pillow's
default pixel limit; an image of another size is refused because the art box is
a fixed rectangle of the 546 wide card. A hero that fails is reported and
skipped, never fatal (owner decision: the art is decoration, the card data is
not). When the host doesn't answer several times in a row, the rest is left for
the next run.
"""

import functools
import hashlib
import io
import re
import struct
from typing import TYPE_CHECKING, NamedTuple
from urllib.parse import urlsplit

import httpx
from PIL import Image

from fab_sideboard_companion.cards.database import (
    CARD_FILE,
    CardDatabase,
    CardDataError,
)
from fab_sideboard_companion.cards.legality import LegalityError
from fab_sideboard_companion.cards.mapping import face_key
from fab_sideboard_companion.cards.schema import load_raw_cards

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from pathlib import Path

    from fab_sideboard_companion.cards.overrides import LegalityOverrides
    from fab_sideboard_companion.cards.schema import RawPrinting

ART_DIR = "hero_art"
"""The folder in ``data/cards/`` that holds the art, one webp per hero."""

IMAGE_HOST = "legendstory-production-s3-public.s3.amazonaws.com"
"""The only host an image link may name."""

CARD_WIDTH = 546
"""The width of the vault's large card image the art box is measured on."""

ART_BOX = (62, 114, 484, 428)
"""Left, top, right and bottom of the art on the 546 wide card (422 x 314)."""

SCALE_TOLERANCE = 0.02
"""How far an image's width may be from ``CARD_WIDTH`` (a fraction)."""

CARD_RATIO = (1.38, 1.42)
"""The range of height / width of a card image."""

MAX_BYTES = 2_000_000
"""Larger downloads are refused (the images are about 60 KB)."""

TIMEOUT = httpx.Timeout(10.0)
MAX_UNANSWERED = 3
"""This many downloads in a row without an answer end the run."""
USER_AGENT = "fab-sideboard-companion (hero art fetch)"
_OK = 200


class ArtError(Exception):
    """An image could not be downloaded or is not a card image."""


class NoAnswerError(ArtError):
    """The image host could not be reached or stopped answering."""


class ArtReport(NamedTuple):
    """What a run did: heroes newly saved, those that failed (with why), all heroes.

    ``not_tried`` counts the heroes left out after the host stopped answering.
    """

    saved: int
    failed: tuple[tuple[str, str], ...]
    heroes: tuple[str, ...] = ()
    not_tried: int = 0


def art_file_name(hero: str) -> str:
    """Return the file name of a hero's art: a readable slug and a hash.

    The hash keeps two names with the same slug apart (``Ruu, Di Gem Keeper``
    and its variants).
    """
    slug = re.sub(r"[^a-z0-9]+", "-", hero.casefold()).strip("-")[:40]
    digest = hashlib.sha256(hero.encode()).hexdigest()[:8]
    return f"{slug}-{digest}.webp"


def pick_image_url(printings: Iterable[RawPrinting]) -> str | None:
    """Return a card's image link: the plain printing's, else the first one's.

    A plain link has no variant mark (``-RF``, ``-CF``, ``-MV``) on its file
    stem; some heroes only exist in marked printings.
    """
    urls = [printing.image_url for printing in printings if printing.image_url]
    for url in urls:
        stem = url.partition("?")[0].rsplit("/", 1)[-1].rsplit(".", 1)[0]
        if "-" not in stem:
            return url
    return urls[0] if urls else None


def image_client() -> httpx.Client:
    """Return the client of a run; close it after the last image."""
    return httpx.Client(
        follow_redirects=False, timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}
    )


def _on_image_host(url: str) -> bool:
    try:
        return urlsplit(url).hostname == IMAGE_HOST and url.startswith("https://")
    except ValueError:  # a malformed address
        return False


def download_image(url: str, client: httpx.Client) -> bytes:
    """Return the bytes of one image.

    Raises:
        NoAnswerError: if the host can't be reached or stops answering.
        ArtError: if the host is not the vault's, the answer is not 200 (a
            redirect is not followed) or it is larger than ``MAX_BYTES``.

    """
    if not _on_image_host(url):
        msg = f"{url} is not on the vault's image host"
        raise ArtError(msg)
    try:
        with client.stream("GET", url) as response:
            if response.status_code != _OK:
                msg = f"{url} answered {response.status_code}"
                raise ArtError(msg)
            data = bytearray()
            for chunk in response.iter_bytes():
                data += chunk
                if len(data) > MAX_BYTES:
                    msg = f"{url} is larger than {MAX_BYTES} bytes"
                    raise ArtError(msg)
    except (httpx.HTTPError, httpx.InvalidURL) as error:
        msg = f"{url} could not be downloaded: {error or type(error).__name__}"
        unanswered = isinstance(error, httpx.TransportError)
        raise (NoAnswerError if unanswered else ArtError)(msg) from error
    return bytes(data)


_UNUSABLE = (
    OSError,
    ValueError,
    SyntaxError,
    EOFError,
    IndexError,
    struct.error,
    Image.DecompressionBombError,
)
"""What Pillow raises for damaged images (a broken PNG is a ``SyntaxError``)."""


def crop_art(data: bytes) -> bytes:
    """Return the art box of a card image as webp.

    Raises:
        ArtError: if it is not an image of a card's size.

    """
    try:
        with Image.open(io.BytesIO(data)) as image:
            width, height = image.size
            if (
                abs(width / CARD_WIDTH - 1) > SCALE_TOLERANCE
                or not CARD_RATIO[0] <= height / width <= CARD_RATIO[1]
            ):
                msg = f"an image of {width} x {height} is not a card"
                raise ArtError(msg)
            scale = width / CARD_WIDTH
            left, top, right, bottom = (round(value * scale) for value in ART_BOX)
            out = io.BytesIO()
            image.convert("RGB").crop((left, top, right, bottom)).save(
                out, "WEBP", quality=90
            )
    except _UNUSABLE as error:
        msg = f"not a usable image: {error}"
        raise ArtError(msg) from error
    return out.getvalue()


def fetch_hero_art(
    cards_dir: Path,
    version: str,
    overrides: LegalityOverrides | None = None,
    get: Callable[[str], bytes] | None = None,
) -> ArtReport:
    """Save the art of every hero of ``version`` that has none yet.

    ``get`` returns an image's bytes (default: ``download_image`` with one client
    for the run). A failure of one hero, or of reading the card data, never
    raises: the heroes come back in the report. ``MAX_UNANSWERED`` downloads in
    a row without an answer (``NoAnswerError``) end the run.
    """
    if get is None:
        with image_client() as client:
            download = functools.partial(download_image, client=client)
            return fetch_hero_art(cards_dir, version, overrides, download)
    try:
        database = CardDatabase.load(version, cards_dir, overrides=overrides)
        raws = {
            face_key(raw.front): raw
            for raw in load_raw_cards(cards_dir / version / CARD_FILE)
        }
    except (OSError, CardDataError, LegalityError) as error:
        return ArtReport(0, (("(all heroes)", str(error)),))
    folder = cards_dir / ART_DIR
    saved = 0
    failed: list[tuple[str, str]] = []
    heroes = sorted(
        (
            card
            for card in database
            if (card.is_hero or card.is_demi_hero) and not card.is_back_face
        ),
        key=lambda card: card.key.name,
    )
    missing = [
        (card, target)
        for card in heroes
        if not (target := folder / art_file_name(card.key.name)).is_file()
    ]
    unanswered = 0
    for card, target in missing:
        if unanswered == MAX_UNANSWERED:
            break
        name = card.key.name
        try:
            raw = raws.get(card.key)
            _save(target, None if raw is None else pick_image_url(raw.printings), get)
        except (ArtError, OSError) as error:
            failed.append((name, str(error)))
            unanswered = unanswered + 1 if isinstance(error, NoAnswerError) else 0
        else:
            saved += 1
            unanswered = 0
    return ArtReport(
        saved,
        tuple(failed),
        tuple(card.key.name for card in heroes),
        len(missing) - saved - len(failed),
    )


def _save(target: Path, url: str | None, get: Callable[[str], bytes]) -> None:
    if url is None:
        msg = "the card data has no image link"
        raise ArtError(msg)
    art = crop_art(get(url))
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}.tmp")
    tmp.write_bytes(art)
    tmp.replace(target)
