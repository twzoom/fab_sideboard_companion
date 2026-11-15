"""Sideboard rules: what a rule matches (scope, condition) and what it does.

A ``Rule`` is stored intent (spec "Rules engine & live resolution"): the
engine re-resolves it against the current decklist every time. It holds an
id, a ``Scope`` (general, or one opponent hero), a ``Condition`` (general rules
only), one or more actions and a priority. Every value is an immutable
pydantic model (``frozen``, ``strict``, ``extra="forbid"``, like ``Card``):
construction validates everything, equality and hash are by value, and a rule
is replaced, never edited.

**JSON form** (stored by T48; ``Rule.to_json`` / ``Rule.from_json``)::

    {"version": 1,
     "id": "0196f0c2-...",                        # canonical UUID string
     "scope": {"kind": "general"}                 # or
              {"kind": "hero", "hero": {"name": "Kano", "pitch": 0}},
     "condition": {"opponent_tags": ["aggro"],    # sorted
                   "classes_talents": ["wizard"]},  # null: hero rules
     "actions": [
       {"kind": "concrete_swap",
        "outs": [{"key": {"name": "A", "pitch": 1}, "count": 2}],
        "ins":  [{"key": {"name": "B", "pitch": 1}, "count": 2}]},
       {"kind": "tag_swap", "cut_tag": "slow", "add_tag": "anti-aggro",
        "count": 2, "concentrate": false},
       {"kind": "add_cut", "key": {"name": "A", "pitch": 1}, "delta": -1},
       {"kind": "loadout_change", "slot": "chest",
        "item": {"name": "X", "pitch": 0}}],
     "priority": 0}

``kind`` is the discriminator of scopes and actions. ``version`` is
``RULE_JSON_VERSION``; a stored rule must carry it, and any other value fails
to load (a future format bump migrates stored rules). Loading is strict: an
unknown or missing field, an unknown kind, a wrong type (``true`` for a pitch
or count, ``1.5``, a string number) or a duplicate set entry raises
``pydantic.ValidationError`` (a ``ValueError``). The output is stable: sets
and card counts are sorted, fields come in a fixed order.

Building values in Python is strict too: tuples (not lists), frozensets (not
sets), ``CardKey`` instances (not dicts or tuples) and enum members; any
invalid value raises ``pydantic.ValidationError``.
"""

import uuid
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
from fab_sideboard_companion.domain.enums import EquipZone, Pitch
from fab_sideboard_companion.domain.tags import CORE

if TYPE_CHECKING:
    from collections.abc import Mapping

RULE_JSON_VERSION = 1
"""Version of the stored rule JSON; bump it (and migrate) on a format change."""

_CONFIG = ConfigDict(frozen=True, strict=True, extra="forbid")


def new_rule_id() -> str:
    """Return a fresh rule id: a time-ordered UUID (version 7) as a string."""
    return str(uuid.uuid7())


def _check_rule_id(value: str) -> str:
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


def _strings(value: object, info: ValidationInfo) -> frozenset[str]:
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


def _tag_set(value: object, info: ValidationInfo) -> frozenset[str]:
    tags = _strings(value, info)
    for tag in sorted(tags):
        _check_tag(tag)
    return tags


def _supertype_set(value: object, info: ValidationInfo) -> frozenset[str]:
    supertypes = _strings(value, info)
    for supertype in sorted(supertypes):
        _check_supertype(supertype)
    return supertypes


def _sorted_list(values: frozenset[str]) -> list[str]:
    return sorted(values)


class _JsonKey(BaseModel):
    """The JSON form of a ``CardKey``: both fields explicit, pitch an int 0-4."""

    model_config = _CONFIG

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

type Count = Annotated[int, Field(ge=1)]
"""A positive count of copies (strict: ``True`` is not 1)."""

type LoadoutSlot = EquipZone | Literal["hands"]
"""An equipment zone, or ``"hands"`` for the hand slots (``loadout.HANDS_SUBJECT``).

The hand slots are one slot here, as in the loadout's flag and conflict
subjects; T39 decides how an item enters them (a 2H weapon clears both).
"""


class Condition(BaseModel):
    """When a general rule applies: any of its opponent tags or classes/talents.

    ``opponent_tags`` are the deck's opponent-hero tags (T30), matched exactly
    as typed. ``classes_talents`` are class and talent slugs (``SUPERTYPES``:
    ``"wizard"``, ``"ice"``), not ``class:``/``talent:`` tags. Matching is "any
    of everything" (owner decision 2026-11-14): a hero matches when it has ANY
    listed opponent tag OR ANY listed class/talent (``matches``). A condition
    needs at least one entry, so a general rule never matches every hero.
    """

    model_config = _CONFIG

    opponent_tags: TagSet = frozenset()
    classes_talents: SupertypeSet = frozenset()

    @model_validator(mode="after")
    def _not_empty(self) -> Self:
        if not self.opponent_tags and not self.classes_talents:
            msg = "a condition needs an opponent tag or a class/talent"
            raise ValueError(msg)
        return self

    def matches(
        self, opponent_tags: frozenset[str], supertypes: frozenset[str]
    ) -> bool:
        """Whether a hero with these opponent tags and supertypes matches.

        ``opponent_tags`` are the hero's opponent tags in this deck,
        ``supertypes`` its classes and talents (``Card.supertypes``).
        """
        return not (
            self.opponent_tags.isdisjoint(opponent_tags)
            and self.classes_talents.isdisjoint(supertypes)
        )


class GeneralScope(BaseModel):
    """A general rule: applies to every hero its condition matches."""

    model_config = _CONFIG

    kind: Literal["general"] = "general"


class HeroScope(BaseModel):
    """A hero-specific rule: applies to one opponent hero.

    ``hero`` is the hero's pitchless ``CardKey`` (``Pitch.WHITE``), as in the
    opponent tags (T30).
    """

    model_config = _CONFIG

    kind: Literal["hero"] = "hero"
    hero: StoredKey

    @field_validator("hero")
    @classmethod
    def _pitchless(cls, hero: CardKey) -> CardKey:
        if hero.pitch is not Pitch.WHITE:
            msg = f"a hero key is pitchless (Pitch.WHITE), got {hero}"
            raise ValueError(msg)
        return hero


type Scope = Annotated[GeneralScope | HeroScope, Field(discriminator="kind")]

GENERAL = GeneralScope()
"""The general scope (a value; ``GeneralScope()`` equals it)."""


class CardCount(BaseModel):
    """``count`` copies of one card (one side of a concrete swap)."""

    model_config = _CONFIG

    key: StoredKey
    count: Count


def _counts(side: Mapping[CardKey, int]) -> tuple[CardCount, ...]:
    return tuple(CardCount(key=key, count=count) for key, count in side.items())


class ConcreteSwap(BaseModel):
    """Cut ``outs`` and bring in ``ins`` (named cards with positive counts).

    One side may be empty, not both, and a card can't be on both sides. The
    counts may differ, which changes the match-deck size by the difference.
    Each side is held sorted by card key with each card once; build one from
    mappings with ``ConcreteSwap.of``.
    """

    model_config = _CONFIG

    kind: Literal["concrete_swap"] = "concrete_swap"
    outs: tuple[CardCount, ...] = ()
    ins: tuple[CardCount, ...] = ()

    @classmethod
    def of(
        cls,
        outs: Mapping[CardKey, int] | None = None,
        ins: Mapping[CardKey, int] | None = None,
    ) -> ConcreteSwap:
        """Build a swap from ``CardKey -> count`` mappings."""
        return cls(outs=_counts(outs or {}), ins=_counts(ins or {}))

    @field_validator("outs", "ins")
    @classmethod
    def _sorted_unique(cls, side: tuple[CardCount, ...]) -> tuple[CardCount, ...]:
        keys = [entry.key for entry in side]
        dupes = sorted({key for key in keys if keys.count(key) > 1})
        if dupes:
            msg = f"a card is listed twice on one side: {[str(k) for k in dupes]}"
            raise ValueError(msg)
        return tuple(sorted(side, key=lambda entry: entry.key))

    @model_validator(mode="after")
    def _sides(self) -> Self:
        if not self.outs and not self.ins:
            msg = "a concrete swap needs at least one card in or out"
            raise ValueError(msg)
        both = sorted(self.out_counts.keys() & self.in_counts.keys())
        if both:
            msg = f"a card can't be both cut and added: {[str(k) for k in both]}"
            raise ValueError(msg)
        return self

    @property
    def out_counts(self) -> dict[CardKey, int]:
        """The cut cards and counts, as a new dict."""
        return {entry.key: entry.count for entry in self.outs}

    @property
    def in_counts(self) -> dict[CardKey, int]:
        """The added cards and counts, as a new dict."""
        return {entry.key: entry.count for entry in self.ins}


class TagSwap(BaseModel):
    """Cut ``count`` cards tagged ``cut_tag``, add ``count`` tagged ``add_tag``.

    One count for both sides (owner decision 2026-11-14), so a fully applied
    tag swap keeps the match-deck size; size changes are ``AddCut`` actions.
    Tags are inferred (``kw:go-again``) or role tags, matched exactly as typed.
    ``core`` can't be the cut tag (every core card is protected); ``+N tagged
    core`` is fine. The two tags must differ: one ranking serves both sides,
    so the same tag would cut and add its top cards. ``concentrate`` cuts every
    copy of the top card before moving on (spec "How tag swaps pick cards").
    """

    model_config = _CONFIG

    kind: Literal["tag_swap"] = "tag_swap"
    cut_tag: Tag
    add_tag: Tag
    count: Count
    concentrate: bool = False

    @field_validator("cut_tag")
    @classmethod
    def _not_core(cls, tag: str) -> str:
        if tag == CORE:
            msg = f"{CORE!r} can't be a cut tag: core cards are never cut by a tag"
            raise ValueError(msg)
        return tag

    @model_validator(mode="after")
    def _different_tags(self) -> Self:
        if self.cut_tag == self.add_tag:
            msg = f"a tag swap needs two different tags, got {self.cut_tag!r} twice"
            raise ValueError(msg)
        return self


class AddCut(BaseModel):
    """Add (``delta > 0``) or cut (``delta < 0``) copies of one card.

    Changes the match-deck size by exactly ``delta``; never zero.
    """

    model_config = _CONFIG

    kind: Literal["add_cut"] = "add_cut"
    key: StoredKey
    delta: int

    @field_validator("delta")
    @classmethod
    def _nonzero(cls, delta: int) -> int:
        if delta == 0:
            msg = "an add/cut delta must not be 0"
            raise ValueError(msg)
        return delta


class LoadoutChange(BaseModel):
    """Put ``item`` (equipment or a weapon) into ``slot``.

    ``item`` is required: a change that leaves a slot empty is an open owner
    question (plan T31). Whether the item fits the slot and is in the decklist
    is checked when the rule is applied (T39), with card data.
    """

    model_config = _CONFIG

    kind: Literal["loadout_change"] = "loadout_change"
    slot: LoadoutSlot
    item: StoredKey


type Action = Annotated[
    ConcreteSwap | TagSwap | AddCut | LoadoutChange, Field(discriminator="kind")
]
"""One rule action; ``kind`` tells the variants apart (also in JSON)."""


class Rule(BaseModel):
    """A sideboard rule of one deck.

    ``id`` is a canonical UUID string (``new_rule_id``); matchups refer to
    rules by it. A general rule (``GENERAL`` scope) needs a ``condition``; a
    hero-specific rule (``HeroScope``) has none (``None``): its scope already
    names the one hero. ``actions`` run in order (at least one).
    ``priority`` orders rules within their scope, lower first; ties go by id.
    """

    model_config = _CONFIG

    version: int = RULE_JSON_VERSION
    id: Annotated[str, AfterValidator(_check_rule_id)]
    scope: Scope
    condition: Condition | None = None
    actions: Annotated[tuple[Action, ...], Field(min_length=1)]
    priority: int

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
            msg = "a general rule needs a condition (an opponent tag or class/talent)"
            raise ValueError(msg)
        if isinstance(self.scope, HeroScope) and self.condition is not None:
            msg = "a hero-specific rule has no condition (condition=None)"
            raise ValueError(msg)
        return self

    @property
    def hero(self) -> CardKey | None:
        """The hero of a hero-specific rule; ``None`` for a general rule."""
        return self.scope.hero if isinstance(self.scope, HeroScope) else None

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
