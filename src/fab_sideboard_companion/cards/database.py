"""The pinned card database: lookups by key or name, legal heroes per format.

Card data comes from the pinned community ``card.json``; legality and bans come
from the pinned official card vault snapshot (``cards/legality.py``).
"""

import difflib
import hashlib
import re
from pathlib import Path
from typing import TYPE_CHECKING, Self

from fab_sideboard_companion.cards.legality import (
    LegalityError,
    LegalityIndex,
    LegalitySnapshot,
    load_pinned_snapshot,
    load_snapshot,
)
from fab_sideboard_companion.cards.mapping import map_cards
from fab_sideboard_companion.cards.schema import load_raw_cards

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping

    from fab_sideboard_companion.cards.schema import RawCard
    from fab_sideboard_companion.domain.cards import Card, CardKey
    from fab_sideboard_companion.domain.enums import Format

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[3] / "data" / "cards"
"""``data/cards`` of the project checkout (the package uses a src layout)."""

CARD_POINTER = "card.sha256"
"""File in ``data/cards`` pinning each card.json: ``<sha256>  <version>/card.json``."""

VERSION_FILE = "VERSION"
"""File in ``data/cards`` naming the card data version in use (``fetch_cards.py``)."""

_MAX_SUGGESTIONS = 3
_CUTOFF = 0.6


class CardDataMissingError(FileNotFoundError):
    """The pinned ``card.json`` has not been downloaded."""


class CardDataError(ValueError):
    """The card data is not the pinned file, or its pin is missing or malformed."""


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


def _check_card_data(path: Path) -> None:
    if not path.is_file():
        msg = (
            f"card data not found at {path}; "
            "run `uv run python scripts/fetch_cards.py` to download it"
        )
        raise CardDataMissingError(msg)


def pinned_version(data_dir: Path | None = None) -> str:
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


def pinned_card_sha256(data_dir: Path, version: str) -> str:
    """Return the pinned SHA-256 of ``<version>/card.json`` from ``card.sha256``.

    ``data_dir/card.sha256`` is tracked and in ``sha256sum`` format, one line
    per pinned version. ``scripts/fetch_cards.py`` checks downloads against it.

    Raises:
        CardDataError: if the file is missing or malformed, or has no line for
            ``version``.

    """
    pointer = data_dir / CARD_POINTER
    if not pointer.is_file():
        msg = f"card data pin not found at {pointer}"
        raise CardDataError(msg)
    pins: dict[str, str] = {}
    for line in pointer.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if not parts:
            continue
        if len(parts) != len(("sha256", "path")) or not re.fullmatch(
            r"[0-9a-f]{64}", parts[0]
        ):
            msg = f"{pointer}: expected lines '<sha256>  <version>/card.json'"
            raise CardDataError(msg)
        pins[parts[1]] = parts[0]
    expected = pins.get(f"{version}/card.json")
    if expected is None:
        msg = f"{pointer}: no pinned SHA-256 for {version}/card.json"
        raise CardDataError(msg)
    return expected


def check_card_data(data_dir: Path, version: str) -> Path:
    """Check ``<data_dir>/<version>/card.json`` against its pin; return its path.

    Raises:
        CardDataMissingError: if the file has not been downloaded.
        CardDataError: if the pin is missing, or the file does not match it
            (partly downloaded, edited by hand, or another version).

    """
    path = data_dir / version / "card.json"
    _check_card_data(path)
    expected = pinned_card_sha256(data_dir, version)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != expected:
        msg = (
            f"{path}: SHA-256 mismatch: expected {expected}, got {digest}; "
            "run `uv run python scripts/fetch_cards.py` to download it again"
        )
        raise CardDataError(msg)
    return path


class CardDatabase:
    """Read-only card database over ``dict[CardKey, Card]``.

    Back faces stay gettable by key and name; ``heroes`` leaves them out.
    ``version`` names the card data (``load`` sets it to the pinned version,
    e.g. ``v8.2.0``); ``None`` for unversioned data such as test fixtures.
    """

    def __init__(
        self, cards: Mapping[CardKey, Card], *, version: str | None = None
    ) -> None:
        """Index the given cards (a mapping from ``map_cards``)."""
        self._version = version
        self._cards = dict(cards)
        self._keys_by_name: dict[str, list[CardKey]] = {}
        self._names_by_folded: dict[str, str] = {}
        for key in sorted(self._cards):
            self._keys_by_name.setdefault(key.name, []).append(key)
            self._names_by_folded.setdefault(key.name.casefold(), key.name)

    @classmethod
    def from_path(
        cls,
        path: Path,
        legality: Path | LegalitySnapshot | None = None,
        *,
        version: str | None = None,
    ) -> Self:
        """Load a ``card.json`` file, with legality from a vault snapshot.

        ``legality`` is a snapshot file or a loaded snapshot; without one, every
        card uses the community legality flags. The file is not hash-checked
        (test fixtures use this); ``load`` checks the pinned data. ``version``
        becomes the database's ``version``.

        Raises:
            CardDataMissingError: if the file does not exist.

        """
        _check_card_data(path)
        if legality is not None and not isinstance(legality, LegalitySnapshot):
            legality = load_snapshot(legality)
        return cls.from_raw(load_raw_cards(path), legality, version=version)

    @classmethod
    def from_raw(
        cls,
        raws: Iterable[RawCard],
        legality: LegalitySnapshot | None = None,
        *,
        version: str | None = None,
    ) -> Self:
        """Map raw cards (``RawCard`` objects) and index them."""
        index = None if legality is None else LegalityIndex(legality.cards)
        return cls(map_cards(raws, index), version=version)

    @classmethod
    def load(cls, version: str, base_dir: Path | None = None) -> Self:
        """Load ``<base_dir>/<version>/card.json`` (default: ``data/cards``).

        The database's ``version`` is ``version``.

        ``card.json`` must match its SHA-256 pinned in ``<base_dir>/card.sha256``;
        legality comes from the snapshot pinned in ``<base_dir>/legality.sha256``,
        which must have been fetched for ``version`` (its ``community_version``):
        otherwise cards new in ``version`` would silently fall back to the
        community legality (owner decision 2026-11-12: a hard error).

        Raises:
            CardDataMissingError: if ``card.json`` has not been downloaded.
            CardDataError: if ``card.json`` does not match its pinned SHA-256.
            LegalityError: if the pinned snapshot is missing, was altered, or
                was fetched for another card data version.

        """
        data_dir = base_dir or DEFAULT_DATA_DIR
        path = check_card_data(data_dir, version)
        snapshot = load_pinned_snapshot(data_dir)
        if snapshot.community_version != version:
            msg = (
                f"legality snapshot was fetched for card data "
                f"{snapshot.community_version}, not {version}; run "
                "`uv run python scripts/fetch_legality.py` to fetch a new one"
            )
            raise LegalityError(msg)
        return cls.from_path(path, snapshot, version=version)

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
        """Return the card for a key.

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

    def by_name(self, name: str) -> list[Card]:
        """Return all pitches of a name, sorted by pitch.

        Raises:
            UnknownCardError: with similar names.

        """
        keys = self._keys_by_name.get(name)
        if keys is None:
            keys = self._keys_by_name.get(
                self._names_by_folded.get(name.casefold(), "")
            )
        if keys is None:
            raise UnknownCardError(name, self.suggest(name))
        return [self._cards[key] for key in keys]

    def suggest(self, name: str) -> list[str]:
        """Return up to three card names close to ``name`` (case-insensitive)."""
        folded = difflib.get_close_matches(
            name.casefold(), self._names_by_folded, _MAX_SUGGESTIONS, _CUTOFF
        )
        return [self._names_by_folded[match] for match in folded]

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
