"""The card database: lookups by key or name, legal heroes per format.

Card data comes from the official card vault's ``public_card_data.csv``;
legality, bans and release dates from the legality lists built at the same
time (``cards/legality.py``). ``scripts/fetch_cards.py`` downloads both at
setup into ``data/cards/<version>/`` (never committed).

Layout of ``data/cards``:

* ``VERSION``: the version in use, ``vault-YYYY-MM-DD-<first 8 hex of the
  SHA-256 of SHA256SUMS>`` (download date, content hash of both files).
* ``<version>/public_card_data.csv``: the card data.
* ``<version>/legality.json``: the legality lists (``LegalityData``).
* ``<version>/SHA256SUMS``: ``<sha256>  <file name>`` per file (``sha256sum``
  format, ``DATA_FILES`` order), written with the download. ``load`` checks
  it, so a truncated or edited file never loads.

The loaders apply the local legality override file (``cards/overrides.py``)
only when it is passed as ``overrides``.
"""

import difflib
import hashlib
import re
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Self

from fab_sideboard_companion.cards.legality import (
    LEGALITY_FILE,
    LegalityData,
    load_legality_data,
)
from fab_sideboard_companion.cards.mapping import map_cards
from fab_sideboard_companion.cards.names import loose_name
from fab_sideboard_companion.cards.schema import CardDataError, load_raw_cards

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Iterable, Iterator, Mapping

    from fab_sideboard_companion.cards.overrides import LegalityOverrides
    from fab_sideboard_companion.cards.schema import RawCard
    from fab_sideboard_companion.domain.cards import Card, CardKey
    from fab_sideboard_companion.domain.enums import Format

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[3] / "data" / "cards"
"""``data/cards`` of the project checkout (the package uses a src layout)."""

CARD_FILE = "public_card_data.csv"
"""The card data file in ``data/cards/<version>/``."""

HASH_FILE = "SHA256SUMS"
"""The local hash file in ``data/cards/<version>/`` (``sha256sum`` format)."""

DATA_FILES = (CARD_FILE, LEGALITY_FILE)
"""The files of a version folder that ``HASH_FILE`` covers, in its order."""

VERSION_FILE = "VERSION"
"""File in ``data/cards`` naming the card data version in use (``fetch_cards.py``)."""

VERSION_PATTERN = re.compile(r"vault-\d{4}-\d{2}-\d{2}-(?P<hash>[0-9a-f]{8})")
"""A card data version: ``vault-YYYY-MM-DD-<first 8 hex of SHA256SUMS' SHA-256>``."""

_HASH_LINE = re.compile(r"(?P<sha256>[0-9a-f]{64}) [ *](?P<name>\S.*)")
_MAX_SUGGESTIONS = 3
_CUTOFF = 0.6
_FETCH_AGAIN = "run `uv run python scripts/fetch_cards.py` to download it again"


class CardDataMissingError(FileNotFoundError):
    """The card data has not been downloaded."""


class UnknownCardError(LookupError):
    """A card name or key is not in the database.

    ``suggestions`` holds close matches: card names for an unknown name, or
    the existing keys of that name for a known name with an unknown pitch.
    """

    def __init__(self, what: str, suggestions: list[str]) -> None:
        """Build the message from the lookup text and the suggestions."""
        self.what = what
        self.suggestions = suggestions
        msg = f"unknown card: {what}"
        if suggestions:
            msg += f" (did you mean: {', '.join(suggestions)}?)"
        super().__init__(msg)


def card_data_version(fetched: dt.date, sha256: str) -> str:
    """Return the version of data downloaded on ``fetched``.

    ``sha256`` is the SHA-256 (hex) of the version's ``SHA256SUMS`` content
    (``hash_file_content``), so it covers the card data and the legality lists.
    """
    return f"vault-{fetched.isoformat()}-{sha256[:8]}"


def hash_file_content(files: Mapping[str, bytes]) -> bytes:
    """Return the ``SHA256SUMS`` content for the ``DATA_FILES`` in ``files``."""
    return "".join(
        f"{hashlib.sha256(files[name]).hexdigest()}  {name}\n" for name in DATA_FILES
    ).encode()


def installed_version(data_dir: Path | None = None) -> str:
    """Return the card data version in use, from ``<data_dir>/VERSION``.

    ``data_dir`` defaults to ``data/cards``. ``scripts/fetch_cards.py`` writes
    the file with the download; the app loads ``CardDatabase.load`` with it.

    Raises:
        CardDataMissingError: if the file is missing (card data not fetched).
        CardDataError: if the file is blank.

    """
    path = (data_dir or DEFAULT_DATA_DIR) / VERSION_FILE
    if not path.is_file():
        msg = (
            f"card data version not found at {path}; "
            "run `uv run python scripts/fetch_cards.py` to download the card data"
        )
        raise CardDataMissingError(msg)
    version = path.read_text(encoding="utf-8").strip()
    if not version:
        msg = f"{path} is empty; run `uv run python scripts/fetch_cards.py` again"
        raise CardDataError(msg)
    return version


def read_hash_file(path: Path) -> dict[str, str]:
    """Return file name -> SHA-256 from a ``sha256sum``-format file.

    Raises:
        CardDataError: if the file is missing or a line is malformed.

    """
    if not path.is_file():
        msg = f"card data hash file not found at {path}"
        raise CardDataError(msg)
    hashes: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        match = _HASH_LINE.fullmatch(line.strip())
        if match is None:
            msg = f"{path}: expected lines '<sha256>  <file name>'"
            raise CardDataError(msg)
        hashes[match["name"]] = match["sha256"]
    return hashes


def check_card_data(data_dir: Path, version: str) -> Path:
    """Check the files of ``<data_dir>/<version>/``; return that folder.

    Every file of ``DATA_FILES`` must match the folder's ``SHA256SUMS``, and
    the SHA-256 of ``SHA256SUMS`` must start with the hash part of
    ``version``.

    Raises:
        CardDataMissingError: if the card data has not been downloaded.
        CardDataError: if ``version`` is malformed, the hash file is missing or
            malformed, or a file is missing or does not match it (partly
            downloaded, edited by hand, or downloaded before legality was
            built from the policy pages).

    """
    match = VERSION_PATTERN.fullmatch(version)
    if match is None:
        msg = f"card data version {version!r} is not vault-YYYY-MM-DD-<8 hex>"
        raise CardDataError(msg)
    folder = data_dir / version
    if not (folder / CARD_FILE).is_file():
        msg = (
            f"card data not found at {folder / CARD_FILE}; "
            "run `uv run python scripts/fetch_cards.py` to download it"
        )
        raise CardDataMissingError(msg)
    hashes = read_hash_file(folder / HASH_FILE)
    for name in DATA_FILES:
        path = folder / name
        expected = hashes.get(name)
        if expected is None or not path.is_file():
            msg = f"{folder}: {name} is missing or not in {HASH_FILE}; {_FETCH_AGAIN}"
            raise CardDataError(msg)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != expected:
            msg = f"{path}: SHA-256 {digest} does not match {expected}; {_FETCH_AGAIN}"
            raise CardDataError(msg)
    sums = hashlib.sha256((folder / HASH_FILE).read_bytes()).hexdigest()
    if not sums.startswith(match["hash"]):
        msg = (
            f"{folder / HASH_FILE}: SHA-256 {sums} does not match the version "
            f"{version}; {_FETCH_AGAIN}"
        )
        raise CardDataError(msg)
    return folder


class CardDatabase:
    """Read-only card database over ``dict[CardKey, Card]``.

    Back faces stay gettable by key and name; ``heroes`` leaves them out.
    ``version`` names the card data (``load`` sets it, e.g.
    ``vault-2026-11-15-1a2b3c4d``); ``None`` for unversioned data such as test
    fixtures.
    """

    def __init__(
        self, cards: Mapping[CardKey, Card], *, version: str | None = None
    ) -> None:
        """Index the given cards (a mapping from ``map_cards``)."""
        self._version = version
        self._cards = dict(cards)
        self._keys_by_name: dict[str, list[CardKey]] = {}
        self._names_by_loose: dict[str, list[str]] = {}
        for key in sorted(self._cards):
            if key.name not in self._keys_by_name:
                loose = self._names_by_loose.setdefault(loose_name(key.name), [])
                loose.append(key.name)
            self._keys_by_name.setdefault(key.name, []).append(key)

    @classmethod
    def from_path(
        cls,
        path: Path,
        legality: Path | LegalityData,
        *,
        version: str | None = None,
        overrides: LegalityOverrides | None = None,
    ) -> Self:
        """Load a card data CSV, with its legality lists.

        ``legality`` is a ``legality.json`` file or loaded ``LegalityData``.
        Neither is hash-checked (test fixtures use this); ``load`` checks the
        downloaded data. ``version`` becomes the database's ``version``;
        ``overrides`` are applied over the legality.

        Raises:
            CardDataMissingError: if the CSV does not exist.
            CardDataError: if the data is malformed (``schema``, ``mapping``).
            LegalityError: if the legality lists are malformed or don't fit
                the cards (``legality.decide``).
            OverrideError: if ``overrides`` don't fit the cards.

        """
        if not path.is_file():
            msg = f"card data not found at {path}"
            raise CardDataMissingError(msg)
        if not isinstance(legality, LegalityData):
            legality = load_legality_data(legality)
        return cls.from_raw(
            load_raw_cards(path), legality, version=version, overrides=overrides
        )

    @classmethod
    def from_raw(
        cls,
        raws: Iterable[RawCard],
        legality: LegalityData,
        *,
        version: str | None = None,
        overrides: LegalityOverrides | None = None,
    ) -> Self:
        """Map raw cards (``RawCard`` objects) and index them."""
        cards = map_cards(raws, legality, overrides=overrides)
        return cls(cards, version=version)

    @classmethod
    def load(
        cls,
        version: str,
        base_dir: Path | None = None,
        *,
        overrides: LegalityOverrides | None = None,
    ) -> Self:
        """Load the version folder ``<base_dir>/<version>/`` (default: ``data/cards``).

        The database's ``version`` is ``version``. The CSV and
        ``legality.json`` must match the folder's hash file
        (``check_card_data``). ``overrides`` are applied over the legality.

        Raises:
            CardDataMissingError: if the card data has not been downloaded.
            CardDataError: if a file does not match its hash or the card data
                is malformed.
            LegalityError: if the legality lists are malformed or don't fit
                the cards.
            OverrideError: if ``overrides`` don't fit the cards.

        """
        folder = check_card_data(base_dir or DEFAULT_DATA_DIR, version)
        return cls.from_path(
            folder / CARD_FILE,
            folder / LEGALITY_FILE,
            version=version,
            overrides=overrides,
        )

    @property
    def version(self) -> str | None:
        """The card data version (``load`` sets it), ``None`` when unversioned."""
        return self._version

    def __len__(self) -> int:
        """Return the number of cards (one per name + pitch)."""
        return len(self._cards)

    def __contains__(self, key: object) -> bool:
        """Whether the key is in the database."""
        return key in self._cards

    def __iter__(self) -> Iterator[Card]:
        """Iterate cards sorted by key."""
        return iter(sorted(self._cards.values(), key=lambda card: card.key))

    def get(self, key: CardKey) -> Card:
        """Return the card for a key (exact name).

        Raises:
            UnknownCardError: with the other pitches of the name, or similar names.

        """
        card = self._cards.get(key)
        if card is not None:
            return card
        same_name = self._keys_by_name.get(key.name)
        if same_name is not None:
            raise UnknownCardError(str(key), [str(other) for other in same_name])
        raise UnknownCardError(str(key), self.suggest(key.name))

    def find(self, key: CardKey) -> Card:
        """Return the card for a key, matching its name like ``by_name``.

        ``CardKey("ole", Pitch.BLUE)`` finds ``Olé`` (blue).

        Raises:
            UnknownCardError: as ``get`` does for the matched name, or with
                similar names when no name matches.

        """
        if key in self._cards:
            return self._cards[key]
        name = self.real_name(key.name)
        if name is None:
            raise UnknownCardError(str(key), self.suggest(key.name))
        return self.get(replace(key, name=name))

    def real_name(self, name: str) -> str | None:
        """Return the card name ``name`` stands for, or None.

        The exact name first, then a loose match (``loose_name``: case,
        accents, quotes, hyphens) when exactly one card name matches loosely.
        """
        if name in self._keys_by_name:
            return name
        matches = self._names_by_loose.get(loose_name(name), [])
        return matches[0] if len(matches) == 1 else None

    def by_name(self, name: str) -> list[Card]:
        """Return all pitches of a name, sorted by pitch.

        The name matches exactly, or loosely when exactly one card name
        matches loosely (``real_name``).

        Raises:
            UnknownCardError: with similar names (all loose matches when
                several names match loosely).

        """
        real = self.real_name(name)
        if real is None:
            loose = self._names_by_loose.get(loose_name(name))
            raise UnknownCardError(name, loose or self.suggest(name))
        return [self._cards[key] for key in self._keys_by_name[real]]

    def suggest(self, name: str) -> list[str]:
        """Return up to three card names close to ``name`` (compared loosely)."""
        matches = difflib.get_close_matches(
            loose_name(name), self._names_by_loose, _MAX_SUGGESTIONS, _CUTOFF
        )
        return [real for match in matches for real in self._names_by_loose[match]][
            :_MAX_SUGGESTIONS
        ]

    def heroes(self, fmt: Format) -> list[Card]:
        """Return heroes legal and not banned in a format, sorted by key.

        Demi-Heroes and back faces are not heroes.
        """
        return [
            card
            for card in self
            if card.is_hero
            and not card.is_back_face
            and card.legality.get(fmt, False)
            and not card.banned.get(fmt, False)
        ]


UnknownCard = UnknownCardError
"""Short alias (N818 wants the ``Error`` suffix on the class itself)."""
