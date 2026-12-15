"""How a hero is named: selected alias, else unambiguous short name, else full name.

Stored data keeps hero identity by full card name; these labels are for display
only. ``HeroNamer.label`` gives a hero's label, ``HeroAliases`` is the app-wide
alias list.

* **Short name** (``short_name``): the moniker, the text before the comma; for a
  comma-less name the first word (owner decision: Dorinthea, Dash, Kassai,
  Gravy). The owner's exceptions (``SHORT_NAME_EXCEPTIONS``): Data Doll MKII and
  Dr. Mortimer keep the whole name, Professor Teklovossen reads Teklovossen.
* **Ambiguous** short names give the full name: another hero legal in the format
  shares it (unreleased heroes don't count against released ones, with no
  exception, so an unreleased hero's label may equal a released one's), or it is
  another hero's selected alias (the labels are what the user reads; the matchup
  import looks at every alias instead).
* **Aliases**: a hero has any number of them, at most one is selected and
  replaces the short or full name as the label. No two heroes have the same one
  (compared loosely, as the matchup import does), and one equal to another
  hero's alias, full name or short name is refused (owner decision), as is
  ``MIRROR``. ``DEFAULT_ALIASES`` are prefilled, selected, and can be changed or
  removed. ``MIRROR`` is built in: the matchup import reads it as the open
  deck's own hero; it is never stored or shown.
* **One hero, two spellings** (``HERO_SPELLINGS``): a card-data mistake spells
  one Arakni in two ways; both are one hero (owner decision). Aliases are stored
  under the canonical name and "another hero" compares canonical names.

**JSON form** (stored by ``store.repo``; ``to_json`` / ``from_json``)::

    {"aliases": {"Arakni, Marionette": ["Mario", "Marionette"]},
     "selected": {"Arakni, Marionette": "Mario"}}
"""

import json
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

from fab_sideboard_companion.cards.names import loose_name
from fab_sideboard_companion.domain.targets import parse_target

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Iterable, Mapping

    from fab_sideboard_companion.domain.cards import Card


HERO_SPELLINGS: Mapping[str, str] = MappingProxyType(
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

DEFAULT_ALIASES: Mapping[str, str] = MappingProxyType(
    {
        "Arakni, Marionette": "Mario",
        "Arakni, Huntsman": "Huntsman",
        "Arakni, 5L!p3d 7hRu 7h3 cR4X": "Slippy",
    }
)
"""The prefilled aliases (each one selected), by canonical full name."""

MIRROR = "mirror"
"""The built-in alias of the open deck's own hero (matchup import only)."""

MAX_ALIAS_LENGTH = 30
"""Most characters an alias may have."""


def canonical_hero(name: str) -> str:
    """Return the canonical name of a misspelled hero, any other name as it is."""
    return HERO_SPELLINGS.get(name, name)


def short_name(full_name: str) -> str:
    """Return a hero's short name, whether or not another hero shares it."""
    if full_name in SHORT_NAME_EXCEPTIONS:
        return SHORT_NAME_EXCEPTIONS[full_name]
    if "," in full_name:
        return full_name.partition(",")[0].strip()
    return full_name.split(maxsplit=1)[0]


class AliasError(ValueError):
    """A refused alias; the message is meant to be shown to the user."""


def _checked_alias(alias: str) -> str:
    text = alias.strip()
    if not text:
        msg = "An alias must not be empty."
        raise AliasError(msg)
    if len(text.splitlines()) > 1:
        msg = "An alias must be a single line."
        raise AliasError(msg)
    if len(text) > MAX_ALIAS_LENGTH:
        msg = f"An alias can have at most {MAX_ALIAS_LENGTH} characters."
        raise AliasError(msg)
    if loose_name(text) == MIRROR:
        msg = f'"{text}" is built in: it always means the deck\'s own hero.'
        raise AliasError(msg)
    return text


class _StoredAliases(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    aliases: dict[str, list[str]]
    selected: dict[str, str]


@dataclass(frozen=True, slots=True)
class HeroAliases:
    """The app-wide aliases: ``by_hero`` maps a canonical full name to its aliases.

    ``selected`` maps a hero to its one selected alias, which is one of its
    ``by_hero`` aliases. Building one trims the aliases and canonicalizes the
    names, and raises ``AliasError`` for an alias breaking the text rules, a
    repeated alias of one hero, two heroes with loosely equal aliases, a hero
    without aliases or a selection that is not one of its hero's aliases. Only
    ``with_alias`` compares with card names.
    """

    by_hero: Mapping[str, tuple[str, ...]]
    selected: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Check and normalize both maps (see the class docstring)."""
        by_hero: dict[str, tuple[str, ...]] = {}
        owners: dict[str, str] = {}
        for name, aliases in self.by_hero.items():
            hero = canonical_hero(name)
            if hero in by_hero:
                msg = f"{hero} is listed twice."
                raise AliasError(msg)
            if isinstance(aliases, str):
                msg = f"The aliases of {hero} must be a list, not one text."
                raise TypeError(msg)
            if not aliases:
                msg = f"{hero} has no aliases."
                raise AliasError(msg)
            texts: list[str] = []
            for alias in aliases:
                text = _checked_alias(alias)
                loose = loose_name(text)
                if loose in owners:
                    msg = f'"{text}" is the alias of {owners[loose]} and {hero}.'
                    raise AliasError(msg)
                owners[loose] = hero
                texts.append(text)
            by_hero[hero] = tuple(texts)
        chosen: dict[str, str] = {}
        for name, alias in self.selected.items():
            hero = canonical_hero(name)
            text = alias.strip()
            if text not in by_hero.get(hero, ()):
                msg = f'"{text}" is not an alias of {hero}.'
                raise AliasError(msg)
            chosen[hero] = text
        object.__setattr__(self, "by_hero", MappingProxyType(by_hero))
        object.__setattr__(self, "selected", MappingProxyType(chosen))

    def __hash__(self) -> int:
        """Hash the aliases (the read-only maps themselves are unhashable)."""
        return hash(
            (tuple(sorted(self.by_hero.items())), tuple(sorted(self.selected.items())))
        )

    @classmethod
    def selecting(cls, by_hero: Mapping[str, str]) -> HeroAliases:
        """Return aliases of one alias per hero, each one selected."""
        return cls({hero: (text,) for hero, text in by_hero.items()}, by_hero)

    def aliases(self, hero: str) -> tuple[str, ...]:
        """Return the hero's aliases in the order they were added."""
        return self.by_hero.get(canonical_hero(hero), ())

    def selected_alias(self, hero: str) -> str | None:
        """Return the hero's selected alias, None when none is selected."""
        return self.selected.get(canonical_hero(hero))

    def with_alias(self, hero: str, alias: str, heroes: Iterable[str]) -> HeroAliases:
        """Return a copy with an alias added; one the hero has is a no-op.

        Args:
            hero: full name of the hero.
            alias: the new alias, trimmed here.
            heroes: the full names of every hero of the card data.

        Raises:
            AliasError: the alias is empty, too long, more than one line,
                ``MIRROR``, or equals (loosely, ignoring case) another hero's
                alias, full name or short name.

        """
        hero = canonical_hero(hero)
        text = _checked_alias(alias)
        wanted = loose_name(text)
        if any(loose_name(own) == wanted for own in self.aliases(hero)):
            return self
        for other in sorted({*heroes, *self.by_hero}):
            if canonical_hero(other) == hero:
                continue
            for theirs in self.aliases(other):
                if loose_name(theirs) == wanted:
                    msg = f'"{text}" is already an alias of {other}.'
                    raise AliasError(msg)
            if loose_name(other) == wanted:
                msg = f'"{text}" is the name of another hero.'
                raise AliasError(msg)
            if loose_name(short_name(other)) == wanted:
                msg = f'"{text}" is the short name of {other}.'
                raise AliasError(msg)
        return HeroAliases(
            {**self.by_hero, hero: (*self.aliases(hero), text)}, self.selected
        )

    def without_alias(self, hero: str, alias: str) -> HeroAliases:
        """Return a copy without the alias (the hero may not have it).

        Removing the selected alias unselects it; removing a hero's last alias
        drops the hero.
        """
        hero = canonical_hero(hero)
        wanted = loose_name(alias)
        kept = tuple(a for a in self.aliases(hero) if loose_name(a) != wanted)
        by_hero = {name: texts for name, texts in self.by_hero.items() if name != hero}
        if kept:
            by_hero[hero] = kept
        selected = {
            name: text
            for name, text in self.selected.items()
            if name != hero or text in kept
        }
        return HeroAliases(by_hero, selected)

    def with_selected(self, hero: str, alias: str | None) -> HeroAliases:
        """Return a copy with the hero's alias selected, ``None`` unselects it.

        Selecting another alias unselects the first.

        Raises:
            AliasError: the hero does not have the alias.

        """
        hero = canonical_hero(hero)
        selected = {name: text for name, text in self.selected.items() if name != hero}
        if alias is not None:
            wanted = loose_name(alias)
            match = [a for a in self.aliases(hero) if loose_name(a) == wanted]
            if not match:
                msg = f'"{alias}" is not an alias of {hero}.'
                raise AliasError(msg)
            selected[hero] = match[0]
        return HeroAliases(self.by_hero, selected)

    def to_json(self) -> str:
        """Return the JSON form (see the module docstring)."""
        return json.dumps(
            {
                "aliases": {name: list(texts) for name, texts in self.by_hero.items()},
                "selected": dict(self.selected),
            }
        )

    @classmethod
    def from_json(cls, text: str) -> HeroAliases:
        """Load and validate aliases from their JSON form.

        Card data is not consulted: an alias of a hero gone from it stays.

        Raises:
            ValueError: bad JSON, a missing or extra key, a wrong type, or
                anything building a ``HeroAliases`` refuses.

        """
        stored = _StoredAliases.model_validate_json(text)
        return cls(
            {name: tuple(texts) for name, texts in stored.aliases.items()},
            stored.selected,
        )


DEFAULT_HERO_ALIASES = HeroAliases.selecting(DEFAULT_ALIASES)
"""The aliases until the user saves others."""


class HeroNamer:
    """Labels for the heroes of one format on one day."""

    def __init__(
        self, heroes: Iterable[Card], aliases: HeroAliases, today: dt.date
    ) -> None:
        """Take the heroes legal and not banned in the format.

        Args:
            heroes: the hero cards competing for short names.
            aliases: the app-wide aliases.
            today: the day that decides which heroes are released.

        """
        self._aliases = aliases
        self._released: dict[str, bool] = {}
        for card in heroes:
            hero = canonical_hero(card.key.name)
            released = card.released_by(today)
            self._released[hero] = self._released.get(hero, False) or released

    def label(self, full_name: str) -> str:
        """Return the selected alias, else the unambiguous short name, else the name.

        A hero not among the namer's heroes is never shortened. A matchup
        target's key name gives its label ("Wizard (class)").
        """
        target = parse_target(full_name)
        if target is not None:
            return target.label
        alias = self._aliases.selected_alias(full_name)
        if alias is not None:
            return alias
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
        """Whether another hero shares ``short`` or has it as its selected alias."""
        wanted = short.casefold()
        if any(
            other != hero and alias.casefold() == wanted
            for other, alias in self._aliases.selected.items()
        ):
            return True
        released = self._released[hero]
        return any(
            other != hero
            and (other_released or not released)
            and short_name(other).casefold() == wanted
            for other, other_released in self._released.items()
        )
