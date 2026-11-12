"""The pinned card database: lookups by key or name, legal heroes per format."""

import difflib
from pathlib import Path
from typing import TYPE_CHECKING, Self

from fab_sideboard_companion.cards.mapping import map_cards
from fab_sideboard_companion.cards.schema import load_raw_cards

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping

    from fab_sideboard_companion.cards.schema import RawCard
    from fab_sideboard_companion.domain.cards import Card, CardKey
    from fab_sideboard_companion.domain.enums import Format

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[3] / "data" / "cards"
"""``data/cards`` of the project checkout (the package uses a src layout)."""

_MAX_SUGGESTIONS = 3
_CUTOFF = 0.6


class CardDataMissingError(FileNotFoundError):
    """The pinned ``card.json`` has not been downloaded."""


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


class CardDatabase:
    """Read-only card database over ``dict[CardKey, Card]``.

    Back faces stay gettable by key and name; ``heroes`` leaves them out.
    """

    def __init__(self, cards: Mapping[CardKey, Card]) -> None:
        """Index the given cards (a mapping from ``map_cards``)."""
        self._cards = dict(cards)
        self._keys_by_name: dict[str, list[CardKey]] = {}
        self._names_by_folded: dict[str, str] = {}
        for key in sorted(self._cards):
            self._keys_by_name.setdefault(key.name, []).append(key)
            self._names_by_folded.setdefault(key.name.casefold(), key.name)

    @classmethod
    def from_path(cls, path: Path) -> Self:
        """Load a ``card.json`` file.

        Raises:
            CardDataMissingError: if the file does not exist.

        """
        if not path.is_file():
            msg = (
                f"card data not found at {path}; "
                "run `uv run python scripts/fetch_cards.py` to download it"
            )
            raise CardDataMissingError(msg)
        return cls.from_raw(load_raw_cards(path))

    @classmethod
    def from_raw(cls, raws: Iterable[RawCard]) -> Self:
        """Map raw cards (``RawCard`` objects) and index them."""
        return cls(map_cards(raws))

    @classmethod
    def load(cls, version: str, base_dir: Path | None = None) -> Self:
        """Load ``<base_dir>/<version>/card.json`` (default: ``data/cards``)."""
        return cls.from_path((base_dir or DEFAULT_DATA_DIR) / version / "card.json")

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
