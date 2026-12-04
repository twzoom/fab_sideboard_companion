"""How a hero is named: nickname, else unambiguous short name, else full name.

Stored data keeps hero identity by full card name; these labels are for display
only. ``HeroNamer.label`` gives a hero's label, ``HeroNicknames`` is the
app-wide nickname list.

* **Short name** (``short_name``): the moniker, the text before the comma; for a
  comma-less name the first word (owner decision: Dorinthea, Dash, Kassai,
  Gravy). The owner's exceptions (``SHORT_NAME_EXCEPTIONS``): Data Doll MKII and
  Dr. Mortimer keep the whole name, Professor Teklovossen reads Teklovossen.
* **Ambiguous** short names give the full name: another hero legal in the format
  shares it (unreleased heroes don't count against released ones, with no
  exception, so an unreleased hero's label may equal a released one's), or it is
  another hero's nickname.
* **Nicknames** replace the short or full name. No two heroes have the same one,
  and one equal (case-insensitive) to another hero's nickname, full name or
  short name is refused (owner decision). ``DEFAULT_NICKNAMES`` are prefilled
  and can be changed or removed.
* **One hero, two spellings** (``HERO_ALIASES``): a card-data mistake spells one
  Arakni in two ways; both are one hero (owner decision). Nicknames are stored
  under the canonical name and "another hero" compares canonical names.

**JSON form** (stored by ``store.repo``; ``to_json`` / ``from_json``)::

    {"nicknames": {"Arakni, Marionette": "Mario",
                   "Arakni, Huntsman": "Huntsman"}}
"""

import json
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

from fab_sideboard_companion.domain.targets import parse_target

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Iterable, Mapping

    from fab_sideboard_companion.domain.cards import Card


HERO_ALIASES: Mapping[str, str] = MappingProxyType(
    {"Arakni, 5L!p3d 7hRu 73h cR4X": "Arakni, 5L!p3d 7hRu 7h3 cR4X"}
)
"""Misspelled hero name to the canonical name of the same card."""

SHORT_NAME_EXCEPTIONS: Mapping[str, str] = MappingProxyType(
    {
        "Data Doll MKII": "Data Doll MKII",
        "Dr. Mortimer": "Dr. Mortimer",
        "Professor Teklovossen": "Teklovossen",
    }
)
"""Full name to short name, for the names the general rule gets wrong."""

DEFAULT_NICKNAMES: Mapping[str, str] = MappingProxyType(
    {
        "Arakni, Marionette": "Mario",
        "Arakni, Huntsman": "Huntsman",
        "Arakni, 5L!p3d 7hRu 7h3 cR4X": "Slippy",
    }
)
"""The prefilled nicknames, by canonical full name."""

MAX_NICKNAME_LENGTH = 30
"""Most characters a nickname may have."""


def canonical_hero(name: str) -> str:
    """Return the canonical name of an alias, any other name as it is."""
    return HERO_ALIASES.get(name, name)


def short_name(full_name: str) -> str:
    """Return a hero's short name, whether or not another hero shares it."""
    if full_name in SHORT_NAME_EXCEPTIONS:
        return SHORT_NAME_EXCEPTIONS[full_name]
    if "," in full_name:
        return full_name.partition(",")[0].strip()
    return full_name.split(maxsplit=1)[0]


class NicknameError(ValueError):
    """A refused nickname; the message is meant to be shown to the user."""


def _checked_nickname(nickname: str) -> str:
    text = nickname.strip()
    if not text:
        msg = "A nickname must not be empty."
        raise NicknameError(msg)
    if len(text.splitlines()) > 1:
        msg = "A nickname must be a single line."
        raise NicknameError(msg)
    if len(text) > MAX_NICKNAME_LENGTH:
        msg = f"A nickname can have at most {MAX_NICKNAME_LENGTH} characters."
        raise NicknameError(msg)
    return text


class _StoredNicknames(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    nicknames: dict[str, str]


@dataclass(frozen=True, slots=True)
class HeroNicknames:
    """The app-wide nicknames: ``by_hero`` maps a canonical full name to one.

    Building one trims the nicknames and canonicalizes the names, and raises
    ``ValueError`` for a nickname breaking the text rules, two names of one hero
    or two equal nicknames. Only ``with_nickname`` compares with card names.
    """

    by_hero: Mapping[str, str]

    def __post_init__(self) -> None:
        """Check and normalize ``by_hero`` (see the class docstring)."""
        by_hero: dict[str, str] = {}
        taken: set[str] = set()
        for name, nickname in self.by_hero.items():
            hero = canonical_hero(name)
            text = _checked_nickname(nickname)
            if hero in by_hero:
                msg = f"{hero} has two nicknames."
                raise NicknameError(msg)
            if text.casefold() in taken:
                msg = f'Two heroes have the nickname "{text}".'
                raise NicknameError(msg)
            by_hero[hero] = text
            taken.add(text.casefold())
        object.__setattr__(self, "by_hero", MappingProxyType(by_hero))

    def __hash__(self) -> int:
        """Hash the nicknames (the read-only map itself is unhashable)."""
        return hash(tuple(sorted(self.by_hero.items())))

    def nickname(self, hero: str) -> str | None:
        """Return the hero's nickname, None when it has none."""
        return self.by_hero.get(canonical_hero(hero))

    def with_nickname(
        self, hero: str, nickname: str, heroes: Iterable[str]
    ) -> HeroNicknames:
        """Return a copy with the hero's nickname added or replaced.

        Args:
            hero: full name of the hero.
            nickname: the new nickname, trimmed here.
            heroes: the full names of every hero of the card data.

        Raises:
            NicknameError: the nickname is empty, too long or more than one
                line, or equals (case-insensitive) another hero's nickname,
                full name or short name.

        """
        hero = canonical_hero(hero)
        text = _checked_nickname(nickname)
        wanted = text.casefold()
        for other in sorted({*heroes, *self.by_hero}):
            if canonical_hero(other) == hero:
                continue
            theirs = self.nickname(other)
            if theirs is not None and theirs.casefold() == wanted:
                msg = f'"{text}" is already the nickname of {other}.'
                raise NicknameError(msg)
            if other.casefold() == wanted:
                msg = f'"{text}" is the name of another hero.'
                raise NicknameError(msg)
            if short_name(other).casefold() == wanted:
                msg = f'"{text}" is the short name of {other}.'
                raise NicknameError(msg)
        return HeroNicknames({**self.by_hero, hero: text})

    def without(self, hero: str) -> HeroNicknames:
        """Return a copy without the hero's nickname (it may have none)."""
        removed = canonical_hero(hero)
        return HeroNicknames(
            {name: text for name, text in self.by_hero.items() if name != removed}
        )

    def to_json(self) -> str:
        """Return the JSON form (see the module docstring)."""
        return json.dumps({"nicknames": dict(self.by_hero)})

    @classmethod
    def from_json(cls, text: str) -> HeroNicknames:
        """Load and validate nicknames from their JSON form.

        Card data is not consulted: a nickname of a hero gone from it stays.

        Raises:
            ValueError: bad JSON, a missing or extra key, a wrong type, or
                anything building a ``HeroNicknames`` refuses.

        """
        return cls(_StoredNicknames.model_validate_json(text).nicknames)


DEFAULT_HERO_NICKNAMES = HeroNicknames(DEFAULT_NICKNAMES)
"""The nicknames until the user saves others."""


class HeroNamer:
    """Labels for the heroes of one format on one day."""

    def __init__(
        self, heroes: Iterable[Card], nicknames: HeroNicknames, today: dt.date
    ) -> None:
        """Take the heroes legal and not banned in the format.

        Args:
            heroes: the hero cards competing for short names.
            nicknames: the app-wide nicknames.
            today: the day that decides which heroes are released.

        """
        self._nicknames = nicknames
        self._released: dict[str, bool] = {}
        for card in heroes:
            hero = canonical_hero(card.key.name)
            released = card.released_by(today)
            self._released[hero] = self._released.get(hero, False) or released

    def label(self, full_name: str) -> str:
        """Return the nickname, else the unambiguous short name, else the name.

        A hero not among the namer's heroes is never shortened. A matchup
        target's key name gives its label ("Wizard (class)").
        """
        target = parse_target(full_name)
        if target is not None:
            return target.label
        nickname = self._nicknames.nickname(full_name)
        if nickname is not None:
            return nickname
        hero = canonical_hero(full_name)
        if hero not in self._released:
            return full_name
        short = short_name(hero)
        return full_name if self._is_ambiguous(hero, short) else short

    def title(self, full_name: str) -> str:
        """Return the label, for a matchup target without its marker."""
        target = parse_target(full_name)
        return self.label(full_name) if target is None else target.title

    def sort_key(self, full_name: str) -> tuple[str, str]:
        """Return the key sorting opponents by title, ignoring case first."""
        return self.title(full_name).casefold(), self.label(full_name)

    def _is_ambiguous(self, hero: str, short: str) -> bool:
        """Whether another hero shares ``short`` or has it as its nickname."""
        wanted = short.casefold()
        if any(
            other != hero and nickname.casefold() == wanted
            for other, nickname in self._nicknames.by_hero.items()
        ):
            return True
        released = self._released[hero]
        return any(
            other != hero
            and (other_released or not released)
            and short_name(other).casefold() == wanted
            for other, other_released in self._released.items()
        )
