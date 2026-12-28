"""Shared profiles of opponent heroes, per format: ``opponent_profiles.toml``.

The file ships inside the package and the owner maintains it (game knowledge,
so nothing here is derived from card data). This module reads and validates it.
A hero without an entry gets an empty profile: class and talent rules cover new
heroes.

Entries that name card properties (``CardTag``) are written like inferred card
tags, ``prefix:value`` with a prefix of ``PREFIXES``, so they can be matched
against cards. A new tag prefix is accepted once it is in ``PREFIXES``. Only the
form is checked here; the slow test ``tests/domain/test_opponent_profiles.py``
checks heroes and tags against the downloaded card data.
"""

import tomllib
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)

from fab_sideboard_companion.domain.enums import Format
from fab_sideboard_companion.domain.tags import PREFIXES

if TYPE_CHECKING:
    from collections.abc import Mapping

PROFILES_FILE = Path(__file__).with_suffix(".toml")
"""The profile file shipped with the package."""


class Archetype(StrEnum):
    """How a hero plays, in a word."""

    AGGRO = "aggro"
    MIDRANGE = "midrange"
    CONTROL = "control"
    FATIGUE = "fatigue"
    ARCANE = "arcane"
    GO_WIDE = "go-wide"
    ON_HIT = "on-hit"


class Pace(StrEnum):
    """How fast a style tries to end the game."""

    SLOW = "slow"
    MEDIUM = "medium"
    FAST = "fast"


class Behavior(StrEnum):
    """Something a hero does in a game that cards can punish."""

    DRAWS_TWO = "draws-two"
    """Draws two or more cards in a turn."""
    ATTACKS_THREE = "attacks-three"
    """Attacks three or more times in a turn."""


class OpponentProfileError(ValueError):
    """The profile file can't be read or does not fit the models."""


def _card_tag(value: str) -> str:
    prefix, colon, slug = value.partition(":")
    if (
        prefix not in PREFIXES
        or not colon
        or not slug
        or slug.split() != [slug]
        or value != value.lower()
    ):
        msg = f"{value!r} is not a card tag (<prefix>:<value>, like kw:go-again)"
        raise ValueError(msg)
    return value


def _no_repeats[T](values: tuple[T, ...]) -> tuple[T, ...]:
    repeated = [str(value) for value, count in Counter(values).items() if count > 1]
    if repeated:
        msg = f"listed twice: {', '.join(repeated)}"
        raise ValueError(msg)
    return values


type CardTag = Annotated[str, AfterValidator(_card_tag)]
"""A card property written like an inferred tag, e.g. ``kw:go-again``."""

type CardTags = Annotated[tuple[CardTag, ...], AfterValidator(_no_repeats)]

_MODEL = ConfigDict(
    extra="forbid", frozen=True, str_min_length=1, str_strip_whitespace=True
)


class Style(BaseModel):
    """One way a hero is built and played."""

    model_config = _MODEL

    name: str
    archetype: Archetype
    pace: Pace


class HeroProfile(BaseModel):
    """What is known about one opponent hero; all empty without an entry.

    ``styles`` (``[[hero.style]]`` in the file) starts with the default, the
    most common one.
    """

    model_config = _MODEL

    archetypes: Annotated[tuple[Archetype, ...], AfterValidator(_no_repeats)] = Field(
        default=(), max_length=2
    )
    styles: tuple[Style, ...] = Field(default=(), alias="style")
    mechanics: CardTags = ()
    """Card properties the hero relies on."""
    weak_to: CardTags = ()
    """Disruption that hurts the hero."""
    ignores: CardTags = ()
    """Disruption the hero doesn't mind."""
    struggles_against: CardTags = ()
    """Threats the hero has trouble answering."""
    punishable: Annotated[tuple[Behavior, ...], AfterValidator(_no_repeats)] = ()

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        _no_repeats(tuple(style.name for style in self.styles))
        both = sorted(set(self.weak_to) & set(self.ignores))
        if both:
            msg = f"both in weak_to and ignores: {', '.join(both)}"
            raise ValueError(msg)
        return self


class _Entry(HeroProfile):
    """One ``[[hero]]`` table: an entry needs an archetype and a style."""

    name: str
    format: Format
    archetypes: Annotated[tuple[Archetype, ...], AfterValidator(_no_repeats)] = Field(
        min_length=1, max_length=2
    )
    styles: tuple[Style, ...] = Field(alias="style", min_length=1)


class _File(BaseModel):
    """The TOML file's content."""

    model_config = _MODEL

    schema_version: Literal[1]
    reviewed: str
    """The date or set the profiles were last reviewed."""
    hero: tuple[_Entry, ...] = ()

    @model_validator(mode="after")
    def _heroes_once(self) -> Self:
        _no_repeats(tuple(f"{entry.format} {entry.name}" for entry in self.hero))
        return self


_NO_PROFILE = HeroProfile()


@dataclass(frozen=True)
class OpponentProfiles:
    """The profiles of one file, by format and exact hero name."""

    reviewed: str
    heroes: Mapping[tuple[Format, str], HeroProfile]

    def profile(self, fmt: Format, hero: str) -> HeroProfile:
        """Return the profile of ``hero`` in ``fmt``, empty when it has none."""
        return self.heroes.get((fmt, hero), _NO_PROFILE)


def _problems(error: ValidationError, data: dict[str, Any]) -> str:
    """Return one line per problem, naming the hero instead of its position."""
    lines = []
    for problem in error.errors():
        where = [str(part) for part in problem["loc"]]
        match problem["loc"]:
            case ("hero", int(index), *_):
                entry = data["hero"][index]
                if isinstance(entry, dict) and "name" in entry:
                    where[:2] = [f"hero {entry['name']!r} ({entry.get('format')})"]
        lines.append(f"{'.'.join(where)}: {problem['msg']} ({problem['input']!r:.80})")
    return "\n".join(lines)


def load_opponent_profiles(path: Path = PROFILES_FILE) -> OpponentProfiles:
    """Read and validate a profile file (default: the shipped one).

    Raises:
        OpponentProfileError: if the file can't be read, is not UTF-8 TOML, has
            an unknown field or word, or lists a hero twice in a format.

    """
    try:
        data = tomllib.loads(path.read_bytes().decode("utf-8-sig"))
    except (OSError, ValueError) as error:
        msg = f"the opponent profile file {path} can't be loaded: {error}"
        raise OpponentProfileError(msg) from error
    try:
        content = _File.model_validate(data)
    except ValidationError as error:
        msg = f"the opponent profile file {path} can't be loaded:\n"
        raise OpponentProfileError(msg + _problems(error, data)) from error
    return OpponentProfiles(
        reviewed=content.reviewed,
        heroes=MappingProxyType(
            {(entry.format, entry.name): entry for entry in content.hero}
        ),
    )
