"""Tag rankings: the ordered card list that every tag keeps."""

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey

if TYPE_CHECKING:
    from collections.abc import Iterable


@dataclass(frozen=True)
class TagRanking:
    """The ranked cards of one tag, best first. An immutable value.

    ``tag`` is a plain string such as ``"kw:go-again"``. ``order`` holds each card
    at most once, as a tuple (a duplicate raises ``ValueError``). Changing methods
    return a new ranking.

    Ordering rules: cards that join (first fill, or several in one sync) are
    added in ``CardKey`` order (name, then pitch) below the existing cards. A
    card that leaves is dropped and, if it returns, joins at the bottom like any
    new card; no old position is remembered.
    """

    tag: str
    order: tuple[CardKey, ...] = ()

    def __post_init__(self) -> None:
        """Reject a blank tag, a non-tuple or non-CardKey order, or duplicates."""
        if not self.tag.strip():
            msg = "TagRanking tag must not be blank"
            raise ValueError(msg)
        if not isinstance(self.order, tuple) or not all(
            isinstance(k, CardKey) for k in self.order
        ):
            msg = f"Ranking {self.tag!r} order must be a tuple of CardKey"
            raise TypeError(msg)
        if len(set(self.order)) != len(self.order):
            dupes = sorted({k for k, n in Counter(self.order).items() if n > 1})
            msg = f"Ranking {self.tag!r} lists a card twice: {dupes}"
            raise ValueError(msg)

    def __contains__(self, key: object) -> bool:
        """Whether ``key`` is ranked."""
        return key in self.order

    def __len__(self) -> int:
        """Return the number of ranked cards."""
        return len(self.order)

    def position(self, key: CardKey) -> int:
        """Zero-based rank of ``key`` (0 is the top); ``ValueError`` if absent."""
        try:
            return self.order.index(key)
        except ValueError:
            msg = f"{key} is not in ranking {self.tag!r}"
            raise ValueError(msg) from None

    def sync_members(self, current: Iterable[CardKey]) -> TagRanking:
        """Match the ranking to ``current``: drop leavers, append joiners.

        Kept cards keep their relative order. New cards go below them in
        ``CardKey`` order, so the result does not depend on the order of
        ``current`` or on duplicates in it.
        """
        wanted = set(current)
        kept = tuple(k for k in self.order if k in wanted)
        joined = sorted(wanted.difference(kept))
        return TagRanking(self.tag, kept + tuple(joined))

    def move(self, key: CardKey, index: int) -> TagRanking:
        """Return a ranking with ``key`` moved so that it ends at ``index``.

        ``index`` is zero-based within ``0..len(self) - 1`` (negative indexes
        are not supported). Raises ``ValueError`` if ``key`` is not ranked and
        ``IndexError`` if ``index`` is out of range.
        """
        self.position(key)  # raises ValueError when absent
        if not 0 <= index < len(self.order):
            msg = f"Index {index} is outside 0..{len(self.order) - 1}"
            raise IndexError(msg)
        rest = [k for k in self.order if k != key]
        rest.insert(index, key)
        return TagRanking(self.tag, tuple(rest))
