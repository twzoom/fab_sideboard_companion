"""The formula of a combined tag: other tags joined with AND and OR.

A ``TagFormula`` is stored intent: it names tags, never cards. ``DeckTags``
evaluates it on a card's tags every time tags are resolved. The parts are tag
names as stored (inferred, role or other combined tags, matched exactly) or one
bracketed group; for more levels, name a combined tag.

A name nothing has is no error: it matches no card (a role tag taken off its
last card stays in the formula).

**JSON form** (``to_json`` / ``from_json``)::

    {"op": "all",
     "parts": ["talent:draconic", {"op": "any", "parts": ["type:attack", "slow"]}],
     "version": 1}

``version`` is ``FORMULA_JSON_VERSION``; any other value fails to load.
"""

from typing import TYPE_CHECKING, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

if TYPE_CHECKING:
    from collections.abc import Callable, Set as AbstractSet

FORMULA_JSON_VERSION: Literal[1] = 1
"""Stored formula version; bump it (and convert old formulas) on a format change."""

MAX_PARTS = 20
"""Most parts of a formula or of one of its groups."""

MAX_DEPTH = 2
"""Most levels: the formula and the groups in it."""


class TagFormula(BaseModel):
    """Tags and groups joined by one operator: ``all`` is AND, ``any`` is OR.

    Not ``strict`` (unlike ``rules.MODEL_CONFIG``): it is also an API body, and
    FastAPI validates parsed JSON, where the tuple arrives as a list.
    """

    model_config = ConfigDict(
        frozen=True, extra="forbid", revalidate_instances="always"
    )

    op: Literal["all", "any"]
    parts: tuple[str | TagFormula, ...] = Field(min_length=1, max_length=MAX_PARTS)

    @field_validator("parts")
    @classmethod
    def _check_parts(
        cls, parts: tuple[str | TagFormula, ...]
    ) -> tuple[str | TagFormula, ...]:
        """Trim the names; refuse a blank one and a part listed twice."""
        trimmed = tuple(p.strip() if isinstance(p, str) else p for p in parts)
        if "" in trimmed:
            msg = "a tag in a formula must not be blank"
            raise ValueError(msg)
        if len(set(trimmed)) != len(trimmed):
            msg = "a formula lists the same tag or group twice"
            raise ValueError(msg)
        return trimmed

    @model_validator(mode="after")
    def _check_depth(self) -> Self:
        if self.depth > MAX_DEPTH:
            msg = "a group in a formula can't hold another group"
            raise ValueError(msg)
        return self

    @property
    def depth(self) -> int:
        """The levels: 1 without a group."""
        groups = (p for p in self.parts if isinstance(p, TagFormula))
        return 1 + max((group.depth for group in groups), default=0)

    def matches(self, tags: AbstractSet[str]) -> bool:
        """Return whether a card with ``tags`` is in the combined tag."""
        found = (
            part in tags if isinstance(part, str) else part.matches(tags)
            for part in self.parts
        )
        return all(found) if self.op == "all" else any(found)

    def names(self) -> frozenset[str]:
        """Return every tag the formula names, those in its groups included."""
        named: set[str] = set()
        for part in self.parts:
            named |= {part} if isinstance(part, str) else part.names()
        return frozenset(named)

    def renamed(self, old: str, new: str) -> TagFormula:
        """Return the formula with ``old`` named ``new``; unchanged: the same object.

        A part the rename makes a duplicate is dropped.
        """
        if old not in self.names():
            return self
        parts = (
            (new if part == old else part)
            if isinstance(part, str)
            else part.renamed(old, new)
            for part in self.parts
        )
        return TagFormula(op=self.op, parts=tuple(dict.fromkeys(parts)))

    def text(self, label: Callable[[str], str] = str) -> str:
        """Return the formula to read, ``a AND (b OR c)``; ``label`` words a tag."""
        words = (
            label(part) if isinstance(part, str) else f"({part.text(label)})"
            for part in self.parts
        )
        return (" AND " if self.op == "all" else " OR ").join(words)

    def to_json(self) -> str:
        """Return the stored JSON form (see the module docstring)."""
        stored = _StoredFormula(
            op=self.op, parts=self.parts, version=FORMULA_JSON_VERSION
        )
        return stored.model_dump_json()

    @classmethod
    def from_json(cls, data: str) -> TagFormula:
        """Load and validate a formula from its JSON form.

        Raises:
            pydantic.ValidationError: malformed, unknown-version or invalid JSON.

        """
        stored = _StoredFormula.model_validate_json(data)
        return cls(op=stored.op, parts=stored.parts)


class _StoredFormula(TagFormula):
    """The JSON form: the formula and its version (required when loading)."""

    version: Literal[1]
