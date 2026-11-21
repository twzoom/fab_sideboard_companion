"""Sideboard rules: what a rule matches (scope, condition) and what it does.

A ``Rule`` is stored intent (spec "Rules engine & live resolution"): the
engine re-resolves it against the current decklist every time. It holds an
id, an optional short name, a ``Scope`` (general, or one opponent hero), a
``Condition`` (general rules only), one or more actions and a priority. Every
value is an immutable pydantic model (``frozen``, ``strict``,
``extra="forbid"``, like ``Card``): construction validates everything,
equality and hash are by value, and a rule is replaced (``Rule.replace``),
never edited.

**JSON form** (stored by #17; ``Rule.to_json`` / ``Rule.from_json``)::

    {"version": 1,
     "id": "0196f0c2-...",                        # canonical UUID string
     "name": "Arcane plan",                       # or null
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
       {"kind": "zone_change", "zone": "chest",
        "item": {"name": "X", "pitch": 0}},         # item null: zone empty
       {"kind": "hands_change", "items": [{"name": "Y", "pitch": 0}]},
       {"kind": "modular_change", "item": {"name": "Z", "pitch": 0},
        "wear": true, "count": 1}],
     "priority": 0}

``kind`` is the discriminator of scopes and actions. ``version`` is
``RULE_JSON_VERSION``; a stored rule must carry it, and any other value fails
to load (a future format bump migrates stored rules). Loading is strict: an
unknown field, a missing required field, an unknown kind, a wrong type
(``true`` for a pitch or count, ``1.5``, a string number) or a duplicate set
entry raises ``pydantic.ValidationError`` (a ``ValueError``). Fields with a
default (``name``, ``condition``, ``concentrate``, a swap side, a condition
set) may be left out and then take it. The output is stable: every field is
written, in a fixed order, and sets, swap sides and hand items are sorted.

Building values in code (the UI, #19) is strict too: pass tuples (not
lists), frozensets (not sets), ``CardKey`` instances (not dicts or tuples),
enum members and model instances for nested values (a dict for a nested model
happens to validate but is not the API); any invalid value raises
``pydantic.ValidationError``. Never use ``model_copy(update=...)``: it skips
validation. Use ``Rule.replace``.
"""

import unicodedata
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
from fab_sideboard_companion.domain.hero_slots import HAND_SLOTS
from fab_sideboard_companion.domain.tags import CORE

if TYPE_CHECKING:
    from collections.abc import Mapping

RULE_JSON_VERSION = 1
"""Version of the stored rule JSON; bump it (and migrate) on a format change."""

MAX_COUNT = 99
"""Largest count of copies in an action (swap counts, tag-swap count, |delta|)."""

MIN_PRIORITY = -(2**63)
MAX_PRIORITY = 2**63 - 1
"""Priorities fit a signed 64-bit integer (SQLite INTEGER)."""

MAX_NAME_LENGTH = 60
"""Longest rule name, in characters."""

MAX_HAND_ITEMS = HAND_SLOTS
"""A hands change names at most this many items (a hero's usual hand slots)."""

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
    """When a general rule applies: any of its opponent tags or classes/talents.

    ``opponent_tags`` are the deck's opponent-hero tags, matched exactly
    as typed. ``classes_talents`` are class and talent slugs (``SUPERTYPES``:
    ``"wizard"``, ``"ice"``), not ``class:``/``talent:`` tags. Matching is "any
    of everything" (owner decision 2026-11-14): a hero matches when it has ANY
    listed opponent tag OR ANY listed class/talent, where a hero's Essence
    counts like its own classes and talents ("vs. lightning" matches a hero
    with Essence of Lightning; ``matches``). A condition needs at least one
    entry, so a general rule never matches every hero.
    """

    model_config = MODEL_CONFIG

    opponent_tags: TagSet = frozenset()
    classes_talents: SupertypeSet = frozenset()

    @model_validator(mode="after")
    def _not_empty(self) -> Self:
        if not self.opponent_tags and not self.classes_talents:
            msg = "a condition needs an opponent tag or a class/talent"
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


class CardCount(BaseModel):
    """``count`` copies of one card (one side of a concrete swap)."""

    model_config = MODEL_CONFIG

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

    model_config = MODEL_CONFIG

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
    ``core`` (in any letter case, like role tags) can't be the cut tag: every
    core card is protected; ``+N tagged core`` is fine. Both sides may use the
    same tag (owner decision): the cut picks from the match deck, the add from
    the sideboard, so "-2 slow, +2 slow" is an upgrade swap. ``concentrate``
    cuts every copy of the top card before moving on (spec "How tag swaps pick
    cards").
    """

    model_config = MODEL_CONFIG

    kind: Literal["tag_swap"] = "tag_swap"
    cut_tag: Tag
    add_tag: Tag
    count: Count
    concentrate: bool = False

    @field_validator("cut_tag")
    @classmethod
    def _not_core(cls, tag: str) -> str:
        if tag.casefold() == CORE:
            msg = f"{tag!r} can't be a cut tag: core cards are never cut by a tag"
            raise ValueError(msg)
        return tag


class AddCut(BaseModel):
    """Add (``delta > 0``) or cut (``delta < 0``) copies of one card.

    Changes the match-deck size by exactly ``delta``; never zero, at most
    ``MAX_COUNT`` either way.
    """

    model_config = MODEL_CONFIG

    kind: Literal["add_cut"] = "add_cut"
    key: StoredKey
    delta: Annotated[int, Field(ge=-MAX_COUNT, le=MAX_COUNT)]

    @field_validator("delta")
    @classmethod
    def _nonzero(cls, delta: int) -> int:
        if delta == 0:
            msg = "an add/cut delta must not be 0"
            raise ValueError(msg)
        return delta


class ZoneChange(BaseModel):
    """Equip ``item`` in an equipment ``zone``, or leave the zone empty.

    ``item=None`` empties the zone ("no head piece vs. X"; owner decision); it
    is a required field, so JSON spells out ``"item": null``. The Fabrary
    import (#18) emits it only when no item of the matchup's equipment pool
    fits the zone, not for every removed piece. Whether the item
    fits the zone and is in the decklist is checked with card data when the
    rule is applied (#14). Zone-less modular items use ``ModularChange``.
    """

    model_config = MODEL_CONFIG

    kind: Literal["zone_change"] = "zone_change"
    zone: EquipZone
    item: StoredKey | None


class HandsChange(BaseModel):
    """Set the full hands setup to ``items`` (subject ``loadout.HANDS_SUBJECT``).

    States the whole result, never "replace X with Y": 0 to ``MAX_HAND_ITEMS``
    keys, held sorted like ``Loadout.hands``; a repeated key is two copies
    (two identical daggers); empty means no weapon or off-hand. Only this
    structure is checked here: whether the items fit together (a 2H weapon
    alone, a 2H bow plus a quiver, 1H + 1H, weapon + off-hand, a perched
    companion) and the hero's hand slots is #14's check, with card data.
    """

    model_config = MODEL_CONFIG

    kind: Literal["hands_change"] = "hands_change"
    items: Annotated[tuple[StoredKey, ...], Field(max_length=MAX_HAND_ITEMS)]

    @field_validator("items")
    @classmethod
    def _sorted(cls, items: tuple[CardKey, ...]) -> tuple[CardKey, ...]:
        return tuple(sorted(items))


class ModularChange(BaseModel):
    """Wear (``wear=True``) or remove (``wear=False``) ``count`` copies of a modular item.

    ``count`` is required for both. Wear means at least ``count`` copies worn
    (copies already worn count toward it); remove takes out exactly ``count``
    worn copies, never every copy implicitly. The tool places worn copies into
    free zones exactly as the default loadout does (``loadout.assign_modular``);
    when too few are free the action is refused with a flag (#14/#16; subject
    ``loadout.MODULAR_SUBJECT``). Whether ``item`` is zone-less modular
    equipment in the decklist is checked with card data (#14).
    """

    model_config = MODEL_CONFIG

    kind: Literal["modular_change"] = "modular_change"
    item: StoredKey
    wear: bool
    count: Count


type LoadoutAction = ZoneChange | HandsChange | ModularChange
"""The actions that change the loadout (no effect on the match-deck size)."""

type Action = Annotated[
    ConcreteSwap | TagSwap | AddCut | ZoneChange | HandsChange | ModularChange,
    Field(discriminator="kind"),
]
"""One rule action; ``kind`` tells the variants apart (also in JSON)."""


class Rule(BaseModel):
    """A sideboard rule of one deck.

    ``id`` is a canonical UUID string (``new_rule_id``); matchups refer to
    rules by it. ``name`` is an optional short label (trimmed, non-blank, at
    most ``MAX_NAME_LENGTH`` characters); flags and lists show it when set and
    fall back to a summary of the actions otherwise. A general rule
    (``GENERAL`` scope) needs a ``condition``; a hero-specific rule
    (``HeroScope``) has none (``None``): its scope already names the one hero.
    ``actions`` run in order (at least one).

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
    actions: Annotated[tuple[Action, ...], Field(min_length=1)]
    priority: Annotated[int, Field(ge=MIN_PRIORITY, le=MAX_PRIORITY)]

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


class RulePair(BaseModel):
    """Two different rules, unordered: the subject of a stacking acknowledgment.

    ``first`` is the smaller id, so ``RulePair.of(a, b) == RulePair.of(b, a)`` (hash
    too); build one with ``RulePair.of(a, b)`` or by keyword in either order.
    A stacking warning (#16) is acknowledged per pair, once for the whole
    deck (owner decision 2026-11-17); the deck holds a set of these (#17).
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
