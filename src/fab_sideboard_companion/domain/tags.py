"""Tags of one deck: rankings, role and combined tags, ``core``, opponent tags.

Inferred tags (``engine/tags.py``) come from card data; the prefix constants
live here so ``domain`` can refuse role tags that look like them without
importing ``engine``. Everything a user sets is per deck and held in
``DeckTags``.
"""

from collections import Counter
from dataclasses import dataclass, replace
from functools import cached_property
from graphlib import CycleError, TopologicalSorter
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch, TurnOrder
from fab_sideboard_companion.domain.tag_formula import TagFormula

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
CARD_ROLE = "card-role"
"""Prefix of what a card is good for (``card-role:defensive``, ``card_roles``).

Computed from the card data: not the role tags a player types."""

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
    CARD_ROLE,
)
"""Every inferred-tag prefix. A role or combined tag never starts with ``<prefix>:``."""

CORE = "core"
"""The lock tag. Never a role or combined tag name, in any letter case."""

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

MAX_COMBINED_NAME = 100
"""Longest combined tag name, in characters."""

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


def is_inferred_name(name: str) -> bool:
    """Return whether ``name`` reads like an inferred tag, in any letter case."""
    folded = name.casefold()
    return any(folded.startswith(f"{prefix}:") for prefix in PREFIXES)


def _card_tag_name(name: str, what: str) -> str:
    """Return the trimmed name of a tag the user gives cards (``role_tag_name``)."""
    trimmed = _tag_name(name, what)
    if trimmed.casefold() == CORE:
        msg = f"{trimmed!r} is the core lock, not a {what.lower()} (use DeckTags.lock)"
        raise ValueError(msg)
    if is_inferred_name(trimmed):
        msg = f"{what} {trimmed!r} looks like an inferred tag"
        raise ValueError(msg)
    return trimmed


def role_tag_name(name: str) -> str:
    """Return the role tag ``name`` as stored: trimmed, inner text as typed.

    Raises ``TypeError`` for a non-str and ``ValueError`` for a blank name,
    ``core`` in any letter case (the lock: use ``DeckTags.lock``) or a name
    that looks like an inferred tag (``<prefix>:...`` for a prefix in
    ``PREFIXES``, any letter case).
    """
    return _card_tag_name(name, "Role tag")


def combined_tag_name(name: str) -> str:
    """Return the combined tag ``name`` as stored: trimmed, inner text as typed.

    Raises like ``role_tag_name``, and ``ValueError`` for more than
    ``MAX_COMBINED_NAME`` characters.
    """
    trimmed = _card_tag_name(name, "Combined tag")
    if len(trimmed) > MAX_COMBINED_NAME:
        msg = f"A combined tag has at most {MAX_COMBINED_NAME} characters"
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
class CombinedTag:
    """A named formula over other tags; its cards are never stored."""

    name: str
    formula: TagFormula

    def __post_init__(self) -> None:
        """Check the name (``combined_tag_name``); refuse ``core`` in the formula."""
        if combined_tag_name(self.name) != self.name:
            msg = f"Combined tag {self.name!r} has outer whitespace"
            raise ValueError(msg)
        if not isinstance(self.formula, TagFormula):
            msg = f"Combined tag {self.name!r} needs a TagFormula, got {self.formula!r}"
            raise TypeError(msg)
        if any(named.casefold() == CORE for named in self.formula.names()):
            msg = "The core lock can't be part of a combined tag"
            raise ValueError(msg)


def _in_order(combined: Iterable[CombinedTag]) -> tuple[CombinedTag, ...]:
    """Return the combined tags, each after those its formula names.

    Raises ``ValueError`` when they contain each other in a circle.
    """
    by_name = {tag.name: tag for tag in combined}
    graph = {
        name: sorted(by_name[name].formula.names() & by_name.keys())
        for name in sorted(by_name)
    }
    try:
        return tuple(by_name[name] for name in TopologicalSorter(graph).static_order())
    except CycleError as error:
        circle = " > ".join(reversed(error.args[1]))
        msg = f"A combined tag can't contain itself ({circle})"
        raise ValueError(msg) from None


@dataclass(frozen=True)
class DeckTags:
    """Everything one deck's user sets on tags, plus its rankings. Immutable.

    * ``role``: ``(card, role tag)`` pairs. Names are stored as typed (outer
      whitespace trimmed, see ``role_tag_name``), so ``"Anti Aggro"`` and
      ``"anti-aggro"`` are two tags.
    * ``core``: the locked cards; ``tags_for`` gives them the ``core`` tag.
    * ``opponent``: ``(hero, opponent tag)`` pairs; the hero is its pitchless
      ``CardKey``. A separate vocabulary: never part of a card's tags.
    * ``rankings``: one ``TagRanking`` per tag (inferred, role, combined and
      ``core``) that a current decklist card has, from ``sync_rankings``.
    * ``combined``: the combined tags; ``tags_for`` evaluates their formulas.

    The edits refuse a name that is both a role tag and a combined tag, but the
    constructor accepts one: an app version without combined tags can store it,
    and refusing it would make the deck unreadable. Such a tag is on the cards
    of both until one is removed or renamed.

    Changing methods return a new value. No ``slots=True``: ``cached_property``
    needs the instance ``__dict__``.
    """

    role: frozenset[tuple[CardKey, str]] = frozenset()
    core: frozenset[CardKey] = frozenset()
    opponent: frozenset[tuple[CardKey, str]] = frozenset()
    rankings: frozenset[TagRanking] = frozenset()
    combined: frozenset[CombinedTag] = frozenset()

    def __post_init__(self) -> None:
        """Check every field's type and names; reject two rankings of one tag.

        Two combined tags of one name, or in a circle, are refused too.
        """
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
        self._check_combined()

    def _check_combined(self) -> None:
        if not isinstance(self.combined, frozenset) or not all(
            isinstance(c, CombinedTag) for c in self.combined
        ):
            msg = "DeckTags combined must be a frozenset of CombinedTag"
            raise TypeError(msg)
        if len(self.combined_names) != len(self.combined):
            msg = "DeckTags has two combined tags of one name"
            raise ValueError(msg)
        _in_order(self.combined)

    @cached_property
    def _by_tag(self) -> dict[str, TagRanking]:
        """Rankings by tag (not a field: kept out of ``fields()``/``asdict()``)."""
        return {r.tag: r for r in self.rankings}

    @cached_property
    def _combined_in_order(self) -> tuple[CombinedTag, ...]:
        """The combined tags in the order ``tags_for`` evaluates them."""
        return _in_order(self.combined)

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
        if pair[1] in self.combined_names:
            msg = f"{pair[1]!r} is a combined tag: its cards come from its formula"
            raise ValueError(msg)
        return replace(self, role=self.role | {pair})

    def remove_role_tag(self, key: CardKey, name: str) -> DeckTags:
        """Return a copy without that role tag on ``key`` (no-op if absent)."""
        _check_key(key)
        pair = (key, role_tag_name(name))
        return replace(self, role=self.role - {pair})

    def lock(self, key: CardKey) -> DeckTags:
        """Return a copy with ``key`` in the ``core`` lock."""
        _check_key(key)
        return replace(self, core=self.core | {key})

    def unlock(self, key: CardKey) -> DeckTags:
        """Return a copy with ``key`` out of the ``core`` lock (no-op if absent)."""
        _check_key(key)
        return replace(self, core=self.core - {key})

    def tags_for(self, key: CardKey, inferred: frozenset[str]) -> frozenset[str]:
        """Return a card's tags: ``inferred``, role and combined tags and ``core``.

        ``inferred`` is ``engine.tags.inferred_tags(card)`` (``domain`` never
        imports ``engine``). ``core`` is included when ``key`` is locked.
        """
        _check_key(key)
        if not isinstance(inferred, frozenset):
            msg = f"inferred tags must be a frozenset, got {inferred!r}"
            raise TypeError(msg)
        tags = inferred | self.role_tags(key)
        for combined in self._combined_in_order:
            if combined.formula.matches(tags):
                tags |= {combined.name}
        return tags | {CORE} if key in self.core else tags

    # Combined tags

    @property
    def combined_names(self) -> frozenset[str]:
        """The names of the deck's combined tags, with or without a card."""
        return frozenset(combined.name for combined in self.combined)

    @property
    def own_tag_names(self) -> frozenset[str]:
        """Every card tag the user made: role tags in use and combined tags."""
        return self.role_tag_names | self.combined_names

    def combined_tag(self, name: str) -> CombinedTag:
        """Return the combined tag ``name``; ``ValueError`` if there is none."""
        found = next((c for c in self.combined if c.name == name), None)
        if found is None:
            msg = f"{name!r} is not a combined tag of this deck"
            raise ValueError(msg)
        return found

    def _naming(self, name: str) -> list[str]:
        """Return the combined tags whose formula names ``name``, sorted."""
        return sorted(c.name for c in self.combined if name in c.formula.names())

    def set_combined(self, name: str, formula: TagFormula) -> DeckTags:
        """Return a copy where the combined tag ``name`` has ``formula``.

        Adds the tag, or gives the one of that name a new formula. Raises
        ``ValueError`` for a refused name (``combined_tag_name``), one that is a
        role tag, ``core`` in the formula, or a circle.
        """
        tag = CombinedTag(combined_tag_name(name), formula)
        if tag.name in self.role_tag_names - self.combined_names:
            msg = f"{tag.name!r} is already a role tag"
            raise ValueError(msg)
        others = frozenset(c for c in self.combined if c.name != tag.name)
        return replace(self, combined=others | {tag})

    def rename_combined(self, old: str, new: str) -> DeckTags:
        """Return a copy with combined tag ``old`` named ``new``.

        Formulas naming it and its ranking follow. ``new == old`` after trimming
        returns ``self``.

        Raises:
            ValueError: ``old`` is no combined tag, or ``new`` is refused, in use
                or still named by a formula (the two would silently merge).

        """
        new = combined_tag_name(new)
        self.combined_tag(old)
        if new == old:
            return self
        if new in self.own_tag_names:
            msg = f"Tag {new!r} is already in use"
            raise ValueError(msg)
        if naming := self._naming(new):
            msg = f"{new!r} is still named by the formula of {', '.join(naming)}"
            raise ValueError(msg)
        combined = frozenset(
            CombinedTag(new if c.name == old else c.name, c.formula.renamed(old, new))
            for c in self.combined
        )
        # A role tag of the same name keeps its order.
        gone = {new} if old in self.role_tag_names else {old, new}
        rankings = frozenset(r for r in self.rankings if r.tag not in gone)
        if order := self.ranking(old).order:
            rankings |= {TagRanking(new, order)}
        return replace(self, combined=combined, rankings=rankings)

    def remove_combined(self, name: str) -> DeckTags:
        """Return a copy without the combined tag ``name`` and its ranking.

        Raises:
            ValueError: ``name`` is no combined tag, or a formula names it.

        """
        gone = self.combined_tag(name)
        if naming := self._naming(name):
            msg = f"{name!r} is used by the formula of {', '.join(naming)}"
            raise ValueError(msg)
        kept = self.rankings
        if name not in self.role_tag_names:
            kept = frozenset(r for r in kept if r.tag != name)
        return replace(self, combined=self.combined - {gone}, rankings=kept)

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
