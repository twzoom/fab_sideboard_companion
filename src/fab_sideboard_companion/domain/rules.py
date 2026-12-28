"""Sideboard rules: what a rule matches (scope, condition) and what it does.

A ``Rule`` is stored intent (spec "Rules engine & live resolution"): the
engine re-resolves it against the current decklist every time. It holds an
id, an optional short name, a ``Scope`` (general, or one opponent hero), a
``Condition`` (general rules only), one or more lines and a priority. Every
value is an immutable pydantic model (``frozen``, ``strict``,
``extra="forbid"``, like ``Card``): construction validates everything,
equality and hash are by value, and a rule is replaced (``Rule.replace``),
never edited.

A ``Line`` adds or removes a count of one target: a card (name + pitch, which
may be equipment or a weapon) or "a card tagged X". An added equipment or weapon
line names the removed one it takes the place of (``replaces``).

**JSON form** (what the store saves; ``Rule.to_json`` / ``Rule.from_json``)::

    {"version": 3,
     "id": "0196f0c2-...",                        # canonical UUID string
     "name": "Arcane plan",                       # or null
     "scope": {"kind": "general"}                 # or
              {"kind": "hero", "hero": {"name": "Kano", "pitch": 0}},
     "condition": {"opponent_tags": ["aggro"],    # sorted
                   "classes_talents": ["wizard"],
                   "heroes": [{"name": "Kano", "pitch": 0}]},  # null: hero rules
     "lines": [
       {"side": "remove", "count": 2, "replaces": null,
        "target": {"kind": "card", "key": {"name": "A", "pitch": 1}}},
       {"side": "remove", "count": 2, "replaces": null,
        "target": {"kind": "tag", "tag": "slow", "concentrate": false}},
       {"side": "add", "count": 1, "replaces": {"name": "X", "pitch": 0},
        "target": {"kind": "card", "key": {"name": "Y", "pitch": 0}}}],
     "priority": 0}

``kind`` is the discriminator of scopes and targets. ``version`` is
``RULE_JSON_VERSION``; a stored rule must carry it, and any other value fails
to load (a future format bump converts stored rules). Loading is strict: an
unknown field, a missing required field, an unknown kind, a wrong type
(``true`` for a pitch or count, ``1.5``, a string number) or a duplicate set
entry raises ``pydantic.ValidationError`` (a ``ValueError``). Fields with a
default (``name``, ``condition``, ``concentrate``, a condition set) may be left
out and then take it. The output is stable: every field is written, in a fixed
order, sets are sorted and lines are held in canonical order (removes, then
adds, each by target).

Building values in code (the UI) is strict too: pass tuples (not
lists), frozensets (not sets), ``CardKey`` instances (not dicts or tuples),
enum members and model instances for nested values (a dict for a nested model
happens to validate but is not the API); any invalid value raises
``pydantic.ValidationError``. Never use ``model_copy(update=...)``: it skips
validation. Use ``Rule.replace``.
"""

import unicodedata
import uuid
from enum import StrEnum
from typing import TYPE_CHECKING, Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    PlainValidator,
    ValidationInfo,
    field_validator,
    model_validator,
)

from fab_sideboard_companion.domain.cards import SUPERTYPES, CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.tags import CORE
from fab_sideboard_companion.domain.targets import TargetKind, parse_target

if TYPE_CHECKING:
    from collections.abc import Iterable

RULE_JSON_VERSION = 3
"""Stored rule JSON version; bump it (and convert old rules) on a format change."""

MAX_COUNT = 99
"""Largest count of copies in a line."""

MIN_PRIORITY = -(2**63)
MAX_PRIORITY = 2**63 - 1
"""Priorities fit a signed 64-bit integer (SQLite INTEGER)."""

MAX_NAME_LENGTH = 60
"""Longest rule name, in characters."""

MODEL_CONFIG = ConfigDict(
    frozen=True, strict=True, extra="forbid", revalidate_instances="always"
)
"""Shared model config (``domain/matchup.py`` uses it too).

``revalidate_instances="always"`` re-checks nested model instances too, so one
built with ``model_copy(update=...)`` (which skips validation) can't slip into
a rule."""


def new_rule_id() -> str:
    """Return a fresh rule id: a time-ordered UUID (version 7) as a string."""
    return str(uuid.uuid7())


def check_rule_id(value: str) -> str:
    """Return ``value`` if it is a canonical rule id, else raise ``ValueError``."""
    try:
        canonical = str(uuid.UUID(value))
    except ValueError:
        canonical = None
    if canonical != value:
        msg = f"rule id must be a lowercase hyphenated UUID, got {value!r}"
        raise ValueError(msg)
    return value


def _check_tag(value: str) -> str:
    if not value.strip():
        msg = "tag must not be blank"
        raise ValueError(msg)
    if value != value.strip():
        msg = f"tag must be trimmed (no outer whitespace), got {value!r}"
        raise ValueError(msg)
    return value


def _check_supertype(value: str) -> str:
    if value not in SUPERTYPES:
        msg = f"not a class or talent slug: {value!r} (e.g. 'wizard', 'ice')"
        raise ValueError(msg)
    return value


def string_set(value: object, info: ValidationInfo) -> frozenset[str]:
    """Take a frozenset of str in Python, a list of distinct strings in JSON.

    A JSON list with a repeated entry is refused: a set would merge it silently.
    """
    if info.mode == "json":
        if isinstance(value, list) and all(isinstance(v, str) for v in value):
            entries: list[str] = value
            dupes = sorted({v for v in entries if entries.count(v) > 1})
            if not dupes:
                return frozenset(entries)
            msg = f"duplicate entries: {dupes}"
            raise ValueError(msg)
        msg = f"expected a list of strings, got {value!r}"
        raise ValueError(msg)
    if isinstance(value, frozenset) and all(isinstance(v, str) for v in value):
        strings: frozenset[str] = value
        return strings
    msg = f"expected a frozenset of str, got {value!r}"
    raise ValueError(msg)


def _rule_id_set(value: object, info: ValidationInfo) -> frozenset[str]:
    ids = string_set(value, info)
    for rule_id in sorted(ids):
        check_rule_id(rule_id)
    return ids


def _tag_set(value: object, info: ValidationInfo) -> frozenset[str]:
    tags = string_set(value, info)
    for tag in sorted(tags):
        _check_tag(tag)
    return tags


def _supertype_set(value: object, info: ValidationInfo) -> frozenset[str]:
    supertypes = string_set(value, info)
    for supertype in sorted(supertypes):
        _check_supertype(supertype)
    return supertypes


def _sorted_list(values: frozenset[str]) -> list[str]:
    return sorted(values)


class _JsonKey(BaseModel):
    """The JSON form of a ``CardKey``: both fields explicit, pitch an int 0-4."""

    model_config = MODEL_CONFIG

    name: str
    pitch: Annotated[int, Field(ge=min(Pitch), le=max(Pitch))]


def _validate_key(value: object, info: ValidationInfo) -> CardKey:
    """Accept a ``CardKey`` in Python, exactly ``{"name", "pitch"}`` in JSON."""
    if info.mode == "json":
        stored = _JsonKey.model_validate(value)
        return CardKey(stored.name, Pitch(stored.pitch))
    if isinstance(value, CardKey):
        return value
    msg = f"expected a CardKey, got {value!r}"
    raise ValueError(msg)


def _dump_key(key: CardKey) -> dict[str, Any]:
    return {"name": key.name, "pitch": int(key.pitch)}


type StoredKey = Annotated[
    CardKey,
    PlainValidator(_validate_key),
    PlainSerializer(_dump_key, when_used="json"),
]
"""A ``CardKey`` field; in JSON ``{"name": ..., "pitch": 0..4}``, pitch explicit."""

type RuleId = Annotated[str, AfterValidator(check_rule_id)]
"""A rule id: a canonical lowercase hyphenated UUID string."""

type RuleIdSet = Annotated[
    frozenset[str],
    PlainValidator(_rule_id_set),
    PlainSerializer(_sorted_list, when_used="json"),
]
"""A set of ``RuleId``; sorted in JSON."""


def check_hero_key(hero: CardKey) -> CardKey:
    """Refuse a hero key with a pitch: heroes are pitchless (``Pitch.WHITE``)."""
    if hero.pitch is not Pitch.WHITE:
        msg = f"a hero key is pitchless (Pitch.WHITE), got {hero}"
        raise ValueError(msg)
    return hero


type HeroKey = Annotated[StoredKey, AfterValidator(check_hero_key)]
"""A pitchless hero ``CardKey``; in JSON ``{"name": ..., "pitch": 0}``."""


def _check_listed(hero: CardKey) -> CardKey:
    """Refuse a key a condition can't list: pitched, or a name target."""
    check_hero_key(hero)
    target = parse_target(hero.name)
    if target is not None and target.kind is TargetKind.NAME:
        msg = f"a condition never lists a matchup without a hero: {hero.name!r}"
        raise ValueError(msg)
    return hero


def _hero_set(value: object, info: ValidationInfo) -> frozenset[CardKey]:
    """Take a frozenset of ``CardKey`` in Python, a list of distinct keys in JSON."""
    keys: list[CardKey]
    if info.mode == "json":
        if not isinstance(value, list):
            msg = f"expected a list of hero keys, got {value!r}"
            raise ValueError(msg)
        entries: list[object] = value
        keys = [_validate_key(entry, info) for entry in entries]
        dupes = sorted({str(k) for k in keys if keys.count(k) > 1})
        if dupes:
            msg = f"duplicate entries: {dupes}"
            raise ValueError(msg)
    elif isinstance(value, frozenset) and all(isinstance(v, CardKey) for v in value):
        keys = list(value)
    else:
        msg = f"expected a frozenset of CardKey, got {value!r}"
        raise ValueError(msg)
    found = frozenset(keys)
    for key in sorted(found, key=_key_order):
        _check_listed(key)
    return found


def _key_order(key: CardKey) -> tuple[str, int]:
    return (key.name, int(key.pitch))


def _dump_heroes(heroes: frozenset[CardKey]) -> list[dict[str, Any]]:
    return [_dump_key(key) for key in sorted(heroes, key=_key_order)]


type HeroSet = Annotated[
    frozenset[CardKey],
    PlainValidator(_hero_set),
    PlainSerializer(_dump_heroes, when_used="json"),
]
"""A set of listed opponents: pitchless hero or target keys, never a name target;
in JSON a list of ``{"name": ..., "pitch": 0}`` sorted by name."""

type Tag = Annotated[str, AfterValidator(_check_tag)]
"""A tag name as stored: non-blank and trimmed, matched exactly as typed."""

type TagSet = Annotated[
    frozenset[str],
    PlainValidator(_tag_set),
    PlainSerializer(_sorted_list, when_used="json"),
]
"""A set of ``Tag`` names; sorted in JSON."""

type SupertypeSet = Annotated[
    frozenset[str],
    PlainValidator(_supertype_set),
    PlainSerializer(_sorted_list, when_used="json"),
]
"""A set of class/talent slugs (``SUPERTYPES``); sorted in JSON."""

type Count = Annotated[int, Field(ge=1, le=MAX_COUNT)]
"""A count of copies, 1 to ``MAX_COUNT`` (strict: ``True`` is not 1)."""


def _check_name(value: str) -> str:
    if not value.strip():
        msg = "a rule name must not be blank (use None for no name)"
        raise ValueError(msg)
    if value != value.strip():
        msg = f"a rule name must be trimmed (no outer whitespace), got {value!r}"
        raise ValueError(msg)
    controls = sorted({c for c in value if unicodedata.category(c) == "Cc"})
    if controls:
        msg = f"a rule name must not hold control characters, got {controls!r}"
        raise ValueError(msg)
    if len(value) > MAX_NAME_LENGTH:
        msg = f"a rule name has at most {MAX_NAME_LENGTH} characters, got {len(value)}"
        raise ValueError(msg)
    return value


class Condition(BaseModel):
    """When a general rule applies: any of its opponent tags, classes/talents or heroes.

    ``opponent_tags`` are the deck's opponent-hero tags, matched exactly
    as typed. ``classes_talents`` are class and talent slugs (``SUPERTYPES``:
    ``"wizard"``, ``"ice"``), not ``class:``/``talent:`` tags. ``heroes`` lists
    opponents by key: heroes and class, talent or tag matchups
    (``domain.targets``), never a matchup without a hero (owner decision).
    Matching is "any of everything" (owner decision): a hero matches when it has
    ANY listed opponent tag OR ANY listed class/talent OR is listed, where a
    hero's Essence counts like its own classes and talents ("vs. lightning"
    matches a hero with Essence of Lightning; ``matches``; a listed key is
    matched by ``engine.matching.applies``). A condition needs at least one
    entry, so a general rule never matches every hero.
    """

    model_config = MODEL_CONFIG

    opponent_tags: TagSet = frozenset()
    classes_talents: SupertypeSet = frozenset()
    heroes: HeroSet = frozenset()

    @model_validator(mode="after")
    def _not_empty(self) -> Self:
        if not (self.opponent_tags or self.classes_talents or self.heroes):
            msg = "a condition needs an opponent tag, a class/talent or a hero"
            raise ValueError(msg)
        return self

    def matches(
        self,
        *,
        opponent_tags: frozenset[str],
        supertypes: frozenset[str],
        essence: frozenset[str],
    ) -> bool:
        """Whether a hero matches: any listed opponent tag or class/talent.

        ``opponent_tags`` are the hero's opponent tags in this deck,
        ``supertypes`` its classes and talents (``Card.supertypes``) and
        ``essence`` the supertypes its Essence names (``Card.essence``).
        """
        return not (
            self.opponent_tags.isdisjoint(opponent_tags)
            and self.classes_talents.isdisjoint(supertypes | essence)
        )


class GeneralScope(BaseModel):
    """A general rule: applies to every hero its condition matches."""

    model_config = MODEL_CONFIG

    kind: Literal["general"] = "general"


class HeroScope(BaseModel):
    """A hero-specific rule: applies to one opponent hero.

    ``hero`` is the hero's pitchless ``CardKey`` (``Pitch.WHITE``), as in the
    opponent tags.
    """

    model_config = MODEL_CONFIG

    kind: Literal["hero"] = "hero"
    hero: HeroKey


type Scope = Annotated[GeneralScope | HeroScope, Field(discriminator="kind")]

GENERAL = GeneralScope()
"""The general scope (a value; ``GeneralScope()`` equals it)."""


class Side(StrEnum):
    """Which way a line moves its target: into the match deck or out of it."""

    ADD = "add"
    REMOVE = "remove"


class CardTarget(BaseModel):
    """A line's target: one specific card, equipment piece or weapon."""

    model_config = MODEL_CONFIG

    kind: Literal["card"] = "card"
    key: StoredKey


class TagTarget(BaseModel):
    """A line's target: cards that match a tag, picked by the tag's ranking.

    Tags are inferred (``kw:go-again``), role or combined tags, matched exactly
    as typed. ``concentrate`` (remove lines only) cuts every copy of the top card
    before moving on (spec "How tag swaps pick cards").
    """

    model_config = MODEL_CONFIG

    kind: Literal["tag"] = "tag"
    tag: Tag
    concentrate: bool = False


type LineTarget = Annotated[CardTarget | TagTarget, Field(discriminator="kind")]


def _target_order(target: CardTarget | TagTarget) -> tuple[int, str, int]:
    """Sort key of targets: cards by key, then tags by name."""
    if isinstance(target, CardTarget):
        return (0, target.key.name, int(target.key.pitch))
    return (1, target.tag, 0)


class Line(BaseModel):
    """Add or remove ``count`` copies of one target.

    A card target names one card (name + pitch). A tag target picks cards the
    way tag swaps always did. ``core`` (any letter case) can't be a removed tag:
    every core card is protected; adding ``core`` is fine. ``replaces`` is set
    on an added card line only, and names the removed card whose place it
    takes: that is how equipment and weapons swap (the pairing rules need card
    data and live in ``domain/rule_pairs.py``).
    """

    model_config = MODEL_CONFIG

    side: Side
    target: LineTarget
    count: Count
    replaces: StoredKey | None = None

    @model_validator(mode="after")
    def _shape(self) -> Self:
        target = self.target
        if isinstance(target, TagTarget):
            if self.side is Side.REMOVE and target.tag.casefold() == CORE:
                msg = f"{target.tag!r} can't be a removed tag: core cards are never cut"
                raise ValueError(msg)
            if target.concentrate and self.side is not Side.REMOVE:
                msg = "concentrate applies to removed tags only"
                raise ValueError(msg)
        if self.replaces is not None and not (
            self.side is Side.ADD and isinstance(target, CardTarget)
        ):
            msg = "only an added card line can replace a removed card"
            raise ValueError(msg)
        return self

    @classmethod
    def card(
        cls,
        side: Side,
        key: CardKey,
        count: int,
        replaces: CardKey | None = None,
    ) -> Line:
        """Build a card line."""
        return cls(
            side=side, target=CardTarget(key=key), count=count, replaces=replaces
        )

    @classmethod
    def tag(
        cls, side: Side, tag: str, count: int, *, concentrate: bool = False
    ) -> Line:
        """Build a tag line."""
        target = TagTarget(tag=tag, concentrate=concentrate)
        return cls(side=side, target=target, count=count)

    @property
    def key(self) -> CardKey | None:
        """The card of a card line; ``None`` for a tag line."""
        return self.target.key if isinstance(self.target, CardTarget) else None


def line_order(line: Line) -> tuple[int, tuple[int, str, int]]:
    """Canonical order of lines: removes, then adds, each by target."""
    return (0 if line.side is Side.REMOVE else 1, _target_order(line.target))


def check_lines(lines: tuple[Line, ...]) -> None:
    """Refuse lines that contradict each other (structure only, no card data).

    A card is on one side once, and never on both sides; ``replaces`` names a
    removed card line of the same rule.
    """
    seen: dict[tuple[Side, CardKey], int] = {}
    for line in lines:
        if line.key is not None:
            slot = (line.side, line.key)
            if slot in seen:
                msg = f"a card is listed twice on one side: {line.key}"
                raise ValueError(msg)
            seen[slot] = line.count
    both = sorted(
        {key for side, key in seen if side is Side.ADD}
        & {key for side, key in seen if side is Side.REMOVE}
    )
    if both:
        msg = f"a card can't be both removed and added: {[str(k) for k in both]}"
        raise ValueError(msg)
    removed = {key for side, key in seen if side is Side.REMOVE}
    for line in lines:
        if line.replaces is not None and line.replaces not in removed:
            msg = f"{line.replaces} is replaced but no line removes it"
            raise ValueError(msg)


class Rule(BaseModel):
    """A sideboard rule of one deck.

    ``id`` is a canonical UUID string (``new_rule_id``); matchups refer to
    rules by it. ``name`` is an optional short label (trimmed, non-blank, at
    most ``MAX_NAME_LENGTH`` characters); flags and lists show it when set and
    fall back to a summary of the lines otherwise. A general rule
    (``GENERAL`` scope) needs a ``condition``; a hero-specific rule
    (``HeroScope``) has none (``None``): its scope already names the one hero.
    ``lines`` (at least one) are held in canonical order: removes, then adds,
    each by target; the user-chosen order is not kept.

    ``priority`` is the only source of rule order, for general and hero rules
    alike: within a scope (all general rules of the deck, or one hero's
    rules), lower first, ties by id. It fits a signed 64-bit integer.

    Change a rule with ``replace``, which validates; ``model_copy(update=...)``
    skips validation and must not be used.
    """

    model_config = MODEL_CONFIG

    version: int = RULE_JSON_VERSION
    id: RuleId
    name: Annotated[str, AfterValidator(_check_name)] | None = None
    scope: Scope
    condition: Condition | None = None
    lines: Annotated[tuple[Line, ...], Field(min_length=1)]
    priority: Annotated[int, Field(ge=MIN_PRIORITY, le=MAX_PRIORITY)]

    @field_validator("lines")
    @classmethod
    def _canonical_lines(cls, lines: tuple[Line, ...]) -> tuple[Line, ...]:
        check_lines(lines)
        return tuple(sorted(lines, key=line_order))

    @field_validator("version")
    @classmethod
    def _known_version(cls, version: int) -> int:
        if version != RULE_JSON_VERSION:
            msg = f"unknown rule JSON version {version} (expected {RULE_JSON_VERSION})"
            raise ValueError(msg)
        return version

    @model_validator(mode="after")
    def _condition_fits_scope(self, info: ValidationInfo) -> Self:
        if info.mode == "json" and "version" not in self.model_fields_set:
            msg = "stored rule JSON has no 'version'"
            raise ValueError(msg)
        if isinstance(self.scope, GeneralScope) and self.condition is None:
            msg = "a general rule needs a condition (an opponent tag, class/talent or hero)"
            raise ValueError(msg)
        if isinstance(self.scope, HeroScope) and self.condition is not None:
            msg = "a hero-specific rule has no condition (condition=None)"
            raise ValueError(msg)
        return self

    @property
    def hero(self) -> CardKey | None:
        """The hero of a hero-specific rule; ``None`` for a general rule."""
        return self.scope.hero if isinstance(self.scope, HeroScope) else None

    def replace(self, **changes: object) -> Rule:
        """Return a copy with ``changes`` applied, validated like a new rule.

        Raises:
            pydantic.ValidationError: an unknown field or an invalid result.

        """
        fields = {name: getattr(self, name) for name in type(self).model_fields}
        return type(self).model_validate(fields | changes)

    def to_json(self) -> str:
        """Return the stable JSON form (see the module docstring)."""
        return self.model_dump_json()

    @classmethod
    def from_json(cls, data: str | bytes) -> Rule:
        """Load and validate a rule from its JSON form.

        Raises:
            pydantic.ValidationError: malformed, unknown-version or invalid JSON.

        """
        return cls.model_validate_json(data)


def rule_order(rule: Rule) -> tuple[int, str]:
    """Sort key of rules: ``priority``, ties by id (the only rule order)."""
    return (rule.priority, rule.id)


def shared_swap_line(rule: Rule) -> Line | None:
    """Return the line of a *shared swap*, ``None`` for any other rule.

    A shared swap is a general rule whose condition lists heroes only (no tag,
    no class or talent) and that has one card line, not an equipment swap (a
    lone line never is one): what sharing one card's swap with chosen matchups
    stores (``changes.shared_swap``).
    """
    condition = rule.condition
    if (
        condition is None
        or condition.opponent_tags
        or condition.classes_talents
        or len(rule.lines) != 1
    ):
        return None
    line = rule.lines[0]
    return line if line.key is not None else None


class RulePair(BaseModel):
    """Two different rules, unordered: the subject of a stacking acknowledgment.

    ``first`` is the smaller id, so ``RulePair.of(a, b) == RulePair.of(b, a)`` (hash
    too); build one with ``RulePair.of(a, b)`` or by keyword in either order.
    A stacking warning is acknowledged per pair, once for the whole deck
    (owner decision); the deck holds a set of these.
    The acknowledgment never lapses on edits: it holds until a rule of the
    pair is deleted or the user withdraws it, so the pair is ids only.
    Not for ``flags.fingerprint_of`` directly (it rejects the model): use its
    ids. Never use ``model_copy(update=...)`` (it skips validation).
    """

    model_config = MODEL_CONFIG

    first: RuleId
    second: RuleId

    @model_validator(mode="before")
    @classmethod
    def _sort(cls, data: object) -> object:
        if isinstance(data, dict):
            first, second = data.get("first"), data.get("second")
            if isinstance(first, str) and isinstance(second, str) and second < first:
                return data | {"first": second, "second": first}
        return data

    @model_validator(mode="after")
    def _different(self) -> Self:
        if self.first == self.second:
            msg = f"a rule pair needs two different rules, got {self.first!r} twice"
            raise ValueError(msg)
        return self

    @classmethod
    def of(cls, a: str, b: str) -> RulePair:
        """Build the pair of rule ids ``a`` and ``b`` (either order)."""
        return cls(first=a, second=b)


def extend_acks(
    acks: frozenset[RulePair], copies: Iterable[tuple[str, str]]
) -> frozenset[RulePair]:
    """Return ``acks`` plus the same pairs between the rules' copies.

    ``copies`` holds ``(original id, copy id)``: a copy of a rule inherits its
    acknowledged pairs, with the other rule and with that rule's copies.
    """
    versions: dict[str, list[str]] = {}
    for origin, copy in copies:
        versions.setdefault(origin, [origin]).append(copy)
    return acks | {
        RulePair.of(first, second)
        for pair in acks
        for first in versions.get(pair.first, [pair.first])
        for second in versions.get(pair.second, [pair.second])
    }
