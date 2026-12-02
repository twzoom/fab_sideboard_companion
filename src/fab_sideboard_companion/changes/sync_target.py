"""Sync target (M1-M4): pick the deck a sync goes into.

Staging is ``sync_stage``, confirming ``sync_confirm``.

Rules (spec "Deck import & sync", owner decisions 2026-11-13):

* **Target**: the one saved deck with the export's hero holding the export's
  link, else the user's choice of "new deck" or a saved deck with the same
  hero (decks holding the link first, newest first); the open deck only
  preselects. See ``pick_target``.
* **No hero swaps**: ``pick_target`` answers a link held only by decks with
  another hero with a "new deck"-only choice (``ChoiceReason.LINK_OTHER_HERO``;
  the new deck takes the link) and never lists other-hero decks. The sync engine
  (``sync_stage``, ``sync_confirm``) still stages and confirms a hero change
  when given such a target (kept, hidden; owner decision 2026-11-13).
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from fab_sideboard_companion.importers.fabrary.deck import FORMAT_TITLES
from fab_sideboard_companion.store.repo import find_decks_by_link, list_decks

if TYPE_CHECKING:
    from collections.abc import Mapping
    from datetime import datetime

    from sqlmodel import Session

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.enums import Format
    from fab_sideboard_companion.importers import ParsedExports
    from fab_sideboard_companion.store.models import Deck


@dataclass(frozen=True)
class SyncTarget:
    """Where a sync goes: the deck ``deck_id``, or a new deck when ``None``."""

    deck_id: int | None = None

    @property
    def is_new(self) -> bool:
        """Return whether the sync creates a new deck."""
        return self.deck_id is None


NEW_DECK = SyncTarget()
"""The target of a sync that creates a deck."""


@dataclass(frozen=True)
class DeckRef:
    """A saved deck, by id, with its name for messages."""

    deck_id: int
    name: str


class OptionKind(StrEnum):
    """What a ``TargetOption`` offers."""

    NEW = "new"
    """Create a new deck."""
    SAVED = "saved"
    """Sync into a saved deck with the import's hero (the dropdown)."""


@dataclass(frozen=True)
class TargetOption:
    """One answer to a ``DeckChoice``: pass ``target`` to ``stage_sync``.

    A ``SAVED`` option names its deck, that deck's format (for the label) and
    when it was last modified (aware UTC); ``link_match`` marks a deck holding
    the export's link. A new-deck option has none of them.
    """

    kind: OptionKind
    target: SyncTarget
    deck_name: str | None = None
    deck_format: Format | None = None
    link_match: bool = False
    modified_at: datetime | None = None

    def __post_init__(self) -> None:
        """Reject a new-deck option with a deck, or an update without one."""
        if (self.kind is OptionKind.NEW) != (self.target.deck_id is None):
            msg = f"{self.kind} option does not fit target {self.target}"
            raise ValueError(msg)
        is_new = self.target.deck_id is None
        fields = (self.deck_name, self.deck_format, self.modified_at)
        if any(value is None for value in fields) != is_new or (
            is_new and any(value is not None for value in fields)
        ):
            msg = (
                "An update option needs the deck name, format and modified time, "
                "a new-deck option none of them"
            )
            raise ValueError(msg)
        if is_new and self.link_match:
            msg = "A new-deck option can't be a link match"
            raise ValueError(msg)

    @property
    def label(self) -> str:
        """Return the option as the UI shows it ("New deck", "Name (Format)")."""
        if self.deck_name is None or self.deck_format is None:
            return "New deck"
        return f"{self.deck_name} ({FORMAT_TITLES[self.deck_format]})"


class ChoiceReason(StrEnum):
    """Why ``pick_target`` asks (spec "Import target")."""

    NO_MATCH = "no_match"
    """No saved deck holds the export's link."""
    NO_LINK = "no_link"
    """The export has no link (a PDF, or a card list txt without one)."""
    LINK_OTHER_HERO = "link_other_hero"
    """Only saved decks with another hero hold the export's link: the only
    answer is "new deck" (``DeckChoice.hero_mismatch`` says which deck)."""
    LINK_MATCH = "link_match"
    """Two or more saved decks with the export's hero hold its link: they are
    listed first (newest first) and the newest is preselected."""


@dataclass(frozen=True)
class HeroMismatch:
    """The saved ``deck`` holding the export's link has ``deck_hero``, not ``hero``.

    ``deck`` is the most recently modified deck holding the link.
    """

    deck: DeckRef
    deck_hero: CardKey
    hero: CardKey


_MIN_LINK_MATCHES = 2

_CHOICE_MESSAGES: Mapping[ChoiceReason, str] = {
    ChoiceReason.NO_MATCH: "No saved deck has this export's Fabrary link.",
    ChoiceReason.NO_LINK: (
        "The export has no Fabrary link, so it can't be matched to a saved deck."
    ),
}


@dataclass(frozen=True)
class DeckChoice:
    """The user picks where the sync goes: a new deck or a saved deck.

    ``options`` is "new deck" first, then the decks holding the export's link
    (``link_match``, newest first; only for ``LINK_MATCH``), then the saved
    decks with the import's hero (and the stated format) in ``list_decks``
    order: the dropdown is ``deck_options``. ``preselected`` is the deck the
    dropdown starts on (``LINK_MATCH``: the first link match; else the open
    deck when it is an option), ``None`` for none; it never decides.
    ``hero_mismatch`` is set exactly for ``LINK_OTHER_HERO``, whose only option
    is "new deck".
    """

    reason: ChoiceReason
    options: tuple[TargetOption, ...]
    preselected: SyncTarget | None = None
    hero_mismatch: HeroMismatch | None = None

    def __post_init__(self) -> None:
        """Reject a bad ``preselected`` or a ``hero_mismatch`` that doesn't fit."""
        if self.preselected is not None and self.preselected not in {
            option.target for option in self.deck_options
        }:
            msg = f"preselected {self.preselected} is not a saved-deck option"
            raise ValueError(msg)
        self._check_link_matches()
        other_hero = self.reason is ChoiceReason.LINK_OTHER_HERO
        if other_hero != (self.hero_mismatch is not None):
            msg = "hero_mismatch is set exactly for LINK_OTHER_HERO"
            raise ValueError(msg)
        if other_hero and self.options != (_NEW_OPTION,):
            msg = 'A LINK_OTHER_HERO choice offers only "new deck"'
            raise ValueError(msg)

    def _check_link_matches(self) -> None:
        """Reject link-match options that don't fit ``reason`` or the order."""
        saved = self.deck_options
        matches = tuple(option for option in saved if option.link_match)
        if self.reason is not ChoiceReason.LINK_MATCH:
            if matches:
                msg = "Only a LINK_MATCH choice has link-match options"
                raise ValueError(msg)
            return
        if len(matches) < _MIN_LINK_MATCHES or saved[: len(matches)] != matches:
            msg = "A LINK_MATCH choice lists two or more link matches first"
            raise ValueError(msg)
        if self.preselected != matches[0].target:
            msg = "A LINK_MATCH choice preselects its first link match"
            raise ValueError(msg)

    @property
    def message(self) -> str:
        """Return why the user is asked."""
        if self.reason is ChoiceReason.LINK_MATCH:
            count = sum(option.link_match for option in self.deck_options)
            return (
                f"{count} saved decks have this export's Fabrary link. The most "
                "recently modified one is preselected."
            )
        mismatch = self.hero_mismatch
        if mismatch is None:
            return _CHOICE_MESSAGES[self.reason]
        name = mismatch.deck.name
        return (
            f"The export's Fabrary link belongs to {name}, a {mismatch.deck_hero} "
            f"deck, but the export's hero is {mismatch.hero}. A sync can't change "
            "a deck's hero: import it as a new deck. The new deck takes the link; "
            f"{name} is not changed."
        )

    @property
    def deck_options(self) -> tuple[TargetOption, ...]:
        """Return the saved-deck options (the dropdown), maybe none."""
        return tuple(o for o in self.options if o.kind is OptionKind.SAVED)


def _saved_option(deck: Deck, *, link_match: bool = False) -> TargetOption:
    return TargetOption(
        OptionKind.SAVED,
        SyncTarget(deck_id_of(deck)),
        deck.name,
        deck.format,
        link_match,
        deck.modified_at,
    )


_NEW_OPTION = TargetOption(OptionKind.NEW, NEW_DECK)


def copy_sources(session: Session, parsed: ParsedExports) -> tuple[TargetOption, ...]:
    """Return the saved decks a new deck of the export can copy its plan from.

    Every deck with the export's hero, in any format, most recently modified first.
    """
    decks = [d for d in list_decks(session) if d.hero_key == parsed.hero_key]
    decks.sort(key=lambda d: d.modified_at, reverse=True)
    return tuple(_saved_option(deck) for deck in decks)


def deck_id_of(deck: Deck) -> int:
    """Return the saved deck's id; ``ValueError`` before it is flushed."""
    if deck.id is None:
        msg = "The deck must be saved (flushed) first"
        raise ValueError(msg)
    return deck.id


def pick_target(
    session: Session, parsed: ParsedExports, open_deck_id: int | None = None
) -> SyncTarget | DeckChoice:
    """Return where the sync goes, or the choice the user must make.

    Exactly one saved deck with the export's hero holds the export's link: that
    deck, no question. Two or more do: a ``LINK_MATCH`` choice listing them
    first (most recently modified first) with the newest preselected. The link
    held only by decks with another hero: a ``LINK_OTHER_HERO`` choice whose
    only option is "new deck" (the new deck takes the link). Nothing saved: a
    new deck, no question. Otherwise a ``DeckChoice``: "new deck" or a saved
    deck with the import's hero and, when the exports state one (a card list
    txt), its format; a registration-pdf-only import lists every deck with the
    hero. With no such deck the only option is "new deck". ``open_deck_id``
    only preselects that deck in the dropdown when it is an option (an unknown
    id is ignored); the open deck never decides the target.
    """
    link = parsed.deck_link
    matches = [] if link is None else find_decks_by_link(session, link)
    same_hero = [deck for deck in matches if deck.hero_key == parsed.hero_key]
    if len(same_hero) == 1:
        return SyncTarget(deck_id_of(same_hero[0]))
    if matches and not same_hero:
        newest = matches[0]
        ref = DeckRef(deck_id_of(newest), newest.name)
        mismatch = HeroMismatch(ref, newest.hero_key, parsed.hero_key)
        return DeckChoice(
            ChoiceReason.LINK_OTHER_HERO, (_NEW_OPTION,), hero_mismatch=mismatch
        )
    decks = list_decks(session)
    if not decks:
        return NEW_DECK
    stated = parsed.stated_format
    linked = tuple(_saved_option(deck, link_match=True) for deck in same_hero)
    linked_ids = {deck.id for deck in same_hero}
    saved = tuple(
        _saved_option(deck)
        for deck in decks
        if deck.id not in linked_ids
        and deck.hero_key == parsed.hero_key
        and stated in {None, deck.format}
    )
    if linked:
        return DeckChoice(
            ChoiceReason.LINK_MATCH, (_NEW_OPTION, *linked, *saved), linked[0].target
        )
    open_target = None if open_deck_id is None else SyncTarget(open_deck_id)
    preselected = open_target if any(o.target == open_target for o in saved) else None
    reason = ChoiceReason.NO_LINK if link is None else ChoiceReason.NO_MATCH
    return DeckChoice(reason, (_NEW_OPTION, *saved), preselected)
