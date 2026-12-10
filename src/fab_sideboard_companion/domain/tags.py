"""Tags of one deck: rankings, role tags, the ``core`` lock and opponent tags.

Inferred tags (``engine/tags.py``) come from card data; the prefix constants
live here so ``domain`` can refuse role tags that look like them without
importing ``engine``. Everything a user sets is per deck and held in
``DeckTags``.
"""

from collections import Counter
from dataclasses import dataclass, replace
from functools import cached_property
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch, TurnOrder

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

PITCH = "pitch"
COST = "cost"
POWER = "power"
DEFENSE = "defense"
TYPE = "type"
CLASS = "class"
TALENT = "talent"
KEYWORD = "kw"
KEYWORD_UNCONDITIONAL = "kw-unconditional"
KEYWORD_CONDITIONAL = "kw-conditional"
MAKES = "token-makes"
"""Prefix of the tokens a card makes (``token-makes:gold``)."""
USES = "token-uses"
"""Prefix of the tokens a card otherwise mentions (``token-uses:gold``)."""

PREFIXES = (
    PITCH,
    COST,
    POWER,
    DEFENSE,
    TYPE,
    CLASS,
    TALENT,
    KEYWORD,
    KEYWORD_UNCONDITIONAL,
    KEYWORD_CONDITIONAL,
    MAKES,
    USES,
)
"""Every inferred-tag prefix. A role tag must not start with ``<prefix>:``."""

CORE = "core"
"""The lock tag. Never a role tag name, in any letter case."""

GO_FIRST = "Go first"
"""Built-in opponent tag: you go first against these heroes."""

GO_SECOND = "Go second"
"""Built-in opponent tag: you go second against these heroes."""

TURN_ORDER_TAGS: dict[str, TurnOrder] = {
    GO_FIRST: TurnOrder.FIRST,
    GO_SECOND: TurnOrder.SECOND,
}
"""The built-in opponent tags, in display order. A hero has at most one of them
(``DeckTags.add_opponent_tag``); only these exact names count."""

_PAIR_LEN = 2
"""A role or opponent entry is a ``(CardKey, name)`` pair."""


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
        """Reject a non-str or blank tag, a non-tuple or non-CardKey order, or dupes."""
        if not isinstance(self.tag, str):
            msg = f"TagRanking tag must be a str, got {self.tag!r}"
            raise TypeError(msg)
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


def _tag_name(name: object, what: str) -> str:
    """Return ``name`` without outer whitespace; reject a non-str or blank."""
    if not isinstance(name, str):
        msg = f"{what} must be a str, got {name!r}"
        raise TypeError(msg)
    trimmed = name.strip()
    if not trimmed:
        msg = f"{what} must not be blank"
        raise ValueError(msg)
    return trimmed


def role_tag_name(name: str) -> str:
    """Return the role tag ``name`` as stored: trimmed, inner text as typed.

    Raises ``TypeError`` for a non-str and ``ValueError`` for a blank name,
    ``core`` in any letter case (the lock: use ``DeckTags.lock``) or a name
    that looks like an inferred tag (``<prefix>:...`` for a prefix in
    ``PREFIXES``, any letter case).
    """
    trimmed = _tag_name(name, "Role tag")
    folded = trimmed.casefold()
    if folded == CORE:
        msg = f"{trimmed!r} is the core lock, not a role tag (use DeckTags.lock)"
        raise ValueError(msg)
    if any(folded.startswith(f"{prefix}:") for prefix in PREFIXES):
        msg = f"Role tag {trimmed!r} looks like an inferred tag"
        raise ValueError(msg)
    return trimmed


def opponent_tag_name(name: str) -> str:
    """Return the opponent tag ``name`` as stored: trimmed, inner text as typed.

    Raises ``TypeError`` for a non-str and ``ValueError`` for a blank name.
    Opponent tags are their own vocabulary, so ``core`` and ``pitch:1`` are
    allowed.
    """
    return _tag_name(name, "Opponent tag")


def _check_pairs(pairs: object, what: str, check_name: Callable[[str], str]) -> None:
    if not isinstance(pairs, frozenset):
        msg = f"DeckTags {what} must be a frozenset of (CardKey, str) pairs"
        raise TypeError(msg)
    for pair in pairs:
        if not (
            isinstance(pair, tuple)
            and len(pair) == _PAIR_LEN
            and isinstance(pair[0], CardKey)
        ):
            msg = f"DeckTags {what} must be a frozenset of (CardKey, str) pairs"
            raise TypeError(msg)
        if check_name(pair[1]) != pair[1]:
            msg = f"DeckTags {what} {pair[1]!r} has outer whitespace"
            raise ValueError(msg)


def _check_hero(hero: CardKey) -> None:
    if not isinstance(hero, CardKey):
        msg = f"Hero must be a CardKey, got {hero!r}"
        raise TypeError(msg)
    if hero.pitch is not Pitch.WHITE:
        msg = f"Hero {hero} must be pitchless (Pitch.WHITE)"
        raise ValueError(msg)


def _check_key(key: CardKey) -> None:
    if not isinstance(key, CardKey):
        msg = f"Card must be a CardKey, got {key!r}"
        raise TypeError(msg)


@dataclass(frozen=True)
class DeckTags:
    """Everything one deck's user sets on tags, plus its rankings. Immutable.

    * ``role``: ``(card, role tag)`` pairs. Names are stored as typed (outer
      whitespace trimmed, see ``role_tag_name``), so ``"Anti Aggro"`` and
      ``"anti-aggro"`` are two tags.
    * ``core``: the locked cards; ``tags_for`` gives them the ``core`` tag.
    * ``opponent``: ``(hero, opponent tag)`` pairs; the hero is its pitchless
      ``CardKey``. A separate vocabulary: never part of a card's tags.
    * ``rankings``: one ``TagRanking`` per tag (inferred, role and ``core``)
      that a current decklist card has, from ``sync_rankings``.

    Changing methods return a new value. No ``slots=True``: ``cached_property``
    needs the instance ``__dict__``.
    """

    role: frozenset[tuple[CardKey, str]] = frozenset()
    core: frozenset[CardKey] = frozenset()
    opponent: frozenset[tuple[CardKey, str]] = frozenset()
    rankings: frozenset[TagRanking] = frozenset()

    def __post_init__(self) -> None:
        """Check every field's type and names; reject two rankings of one tag."""
        _check_pairs(self.role, "role", role_tag_name)
        _check_pairs(self.opponent, "opponent", opponent_tag_name)
        for hero, _ in self.opponent:
            _check_hero(hero)
        if not isinstance(self.core, frozenset) or not all(
            isinstance(k, CardKey) for k in self.core
        ):
            msg = "DeckTags core must be a frozenset of CardKey"
            raise TypeError(msg)
        if not isinstance(self.rankings, frozenset) or not all(
            isinstance(r, TagRanking) for r in self.rankings
        ):
            msg = "DeckTags rankings must be a frozenset of TagRanking"
            raise TypeError(msg)
        counts = Counter(r.tag for r in self.rankings)
        dupes = sorted(t for t, n in counts.items() if n > 1)
        if dupes:
            msg = f"DeckTags has two rankings for {dupes}"
            raise ValueError(msg)

    @cached_property
    def _by_tag(self) -> dict[str, TagRanking]:
        """Rankings by tag (not a field: kept out of ``fields()``/``asdict()``)."""
        return {r.tag: r for r in self.rankings}

    # Role tags and the core lock

    def role_tags(self, key: CardKey) -> frozenset[str]:
        """Return the role tags of ``key`` (without ``core``)."""
        return frozenset(name for k, name in self.role if k == key)

    @property
    def role_tag_names(self) -> frozenset[str]:
        """Every role tag in use in this deck."""
        return frozenset(name for _, name in self.role)

    def add_role_tag(self, key: CardKey, name: str) -> DeckTags:
        """Return a copy with ``key`` tagged ``name`` (see ``role_tag_name``)."""
        _check_key(key)
        pair = (key, role_tag_name(name))
        return replace(self, role=self.role | {pair})

    def remove_role_tag(self, key: CardKey, name: str) -> DeckTags:
        """Return a copy without that role tag on ``key`` (no-op if absent)."""
        _check_key(key)
        pair = (key, role_tag_name(name))
        return replace(self, role=self.role - {pair})

    def rename_role_tag(self, old: str, new: str) -> DeckTags:
        """Return a copy with role tag ``old`` renamed to ``new`` everywhere.

        Every ``(card, old)`` pair becomes ``(card, new)`` and the ranking of
        ``old`` becomes the ranking of ``new``, same order. ``new`` is checked
        by ``role_tag_name``; ``new == old`` after trimming returns ``self``.

        Raises:
            ValueError: ``old`` is not a role tag in use, ``new`` is already
                one, or either name is invalid (``core``, inferred-looking,
                blank).

        """
        old = role_tag_name(old)
        new = role_tag_name(new)
        if old not in self.role_tag_names:
            msg = f"{old!r} is not a role tag in use"
            raise ValueError(msg)
        if new == old:
            return self
        if new in self.role_tag_names:
            msg = f"Role tag {new!r} is already in use"
            raise ValueError(msg)
        role = frozenset((k, new if n == old else n) for k, n in self.role)
        rankings = frozenset(
            TagRanking(new, r.order) if r.tag == old else r
            for r in self.rankings
            if r.tag != new
        )
        return replace(self, role=role, rankings=rankings)

    def lock(self, key: CardKey) -> DeckTags:
        """Return a copy with ``key`` in the ``core`` lock."""
        _check_key(key)
        return replace(self, core=self.core | {key})

    def unlock(self, key: CardKey) -> DeckTags:
        """Return a copy with ``key`` out of the ``core`` lock (no-op if absent)."""
        _check_key(key)
        return replace(self, core=self.core - {key})

    def tags_for(self, key: CardKey, inferred: frozenset[str]) -> frozenset[str]:
        """Return a card's tags: ``inferred`` plus its role tags plus ``core``.

        ``inferred`` is ``engine.tags.inferred_tags(card)`` (``domain`` never
        imports ``engine``). ``core`` is included when ``key`` is locked.
        """
        _check_key(key)
        if not isinstance(inferred, frozenset):
            msg = f"inferred tags must be a frozenset, got {inferred!r}"
            raise TypeError(msg)
        tags = inferred | self.role_tags(key)
        return tags | {CORE} if key in self.core else tags

    # Opponent tags

    def opponent_tags(self, hero: CardKey) -> frozenset[str]:
        """Return the opponent tags of ``hero`` in this deck."""
        _check_hero(hero)
        return frozenset(name for h, name in self.opponent if h == hero)

    @property
    def opponent_tag_names(self) -> frozenset[str]:
        """Every opponent tag in use in this deck."""
        return frozenset(name for _, name in self.opponent)

    def add_opponent_tag(self, hero: CardKey, name: str) -> DeckTags:
        """Return a copy with ``hero`` tagged ``name`` (see ``opponent_tag_name``).

        Adding a built-in turn-order tag removes the other one from the hero.
        """
        _check_hero(hero)
        pair = (hero, opponent_tag_name(name))
        kept = self.opponent
        if pair[1] in TURN_ORDER_TAGS:
            kept -= {(hero, other) for other in TURN_ORDER_TAGS}
        return replace(self, opponent=kept | {pair})

    def turn_order(self, hero: CardKey) -> TurnOrder | None:
        """Return the turn order the hero's built-in tag sets.

        ``None`` without one (or with both, which only stored data could hold).
        """
        found = [o for t, o in TURN_ORDER_TAGS.items() if (hero, t) in self.opponent]
        return found[0] if len(found) == 1 else None

    def remove_opponent_tag(self, hero: CardKey, name: str) -> DeckTags:
        """Return a copy without that tag on ``hero`` (no-op if absent)."""
        _check_hero(hero)
        pair = (hero, opponent_tag_name(name))
        return replace(self, opponent=self.opponent - {pair})

    def rename_opponent_tag(
        self, old: str, new: str, targeted: frozenset[str] = frozenset()
    ) -> DeckTags:
        """Return a copy with opponent tag ``old`` renamed to ``new`` on every hero.

        ``targeted`` are the tags the deck's matchups target, which are in use
        without a hero too. ``new == old`` after trimming returns ``self``.

        Raises:
            ValueError: ``old`` is not an opponent tag in use, ``new`` is
                already one, either name is blank or a built-in turn-order tag.

        """
        old = opponent_tag_name(old)
        new = opponent_tag_name(new)
        for name in (old, new):
            if name in TURN_ORDER_TAGS and new != old:
                msg = f"{name!r} is a built-in tag and can't be renamed or replaced"
                raise ValueError(msg)
        used = self.opponent_tag_names | targeted
        if old not in used:
            msg = f"{old!r} is not an opponent tag in use"
            raise ValueError(msg)
        if new == old:
            return self
        if new in used:
            msg = f"Opponent tag {new!r} is already in use"
            raise ValueError(msg)
        pairs = frozenset((h, new if n == old else n) for h, n in self.opponent)
        return replace(self, opponent=pairs)

    # Rankings

    def ranking(self, tag: str) -> TagRanking:
        """Return the ranking of ``tag``; an empty one if no card has it."""
        found = self._by_tag.get(tag)
        return TagRanking(tag) if found is None else found

    def sync_rankings(self, inferred: Mapping[CardKey, frozenset[str]]) -> DeckTags:
        """Return a copy whose rankings match the current decklist.

        ``inferred`` maps every current decklist card to its inferred tags.
        Each card's full tag set comes from ``tags_for``; every tag gets a
        ranking synced with ``TagRanking.sync_members`` (new cards join at the
        bottom), and a tag no current card has loses its ranking. Role tags
        and the lock on cards outside ``inferred`` are kept, just unranked.
        """
        members: dict[str, set[CardKey]] = {}
        for key, tags in inferred.items():
            for name in self.tags_for(key, tags):
                members.setdefault(name, set()).add(key)
        rankings = frozenset(
            self.ranking(name).sync_members(keys) for name, keys in members.items()
        )
        return replace(self, rankings=rankings)

    def move(self, tag: str, key: CardKey, index: int) -> DeckTags:
        """Return a copy with ``key`` moved to ``index`` in the ranking of ``tag``.

        Raises like ``TagRanking.move``: ``ValueError`` when ``key`` is not in
        that ranking (also when ``tag`` has none), ``IndexError`` for a bad
        index.
        """
        moved = self.ranking(tag).move(key, index)
        others = frozenset(r for r in self.rankings if r.tag != tag)
        return replace(self, rankings=others | {moved})
