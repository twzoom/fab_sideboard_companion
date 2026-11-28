"""Sync service (M1-M4): pick the target deck, stage a sync, confirm it.

The flow: ``parse_exports``/``parse_inputs`` (``ImportFailed`` on bad
input) -> ``pick_target`` -> when it returns a ``DeckChoice``, the user picks
one of its ``options`` -> ``stage_sync`` with the chosen ``SyncTarget`` -> the
review shows the ``StagedSync`` -> ``confirm_sync`` -> the caller commits.

Everything kept across UI reruns is plain immutable data holding deck ids,
never ``Deck`` rows: ``SyncTarget``, ``DeckChoice`` and ``StagedSync``.
``stage_sync`` saves nothing. ``confirm_sync`` writes in the caller's
transaction and never commits; it refuses a stage that no longer matches the
deck or the card data (``StaleSyncError``: re-stage), a bad correction and a
missing or illegal loadout choice (``SyncError``). Drop the stage after a
confirm: a second confirm of it is stale or a harmless no-op.

Rules (spec "Deck import & sync", owner decisions 2026-11-13):

* **Target**: the one saved deck with the export's hero holding the export's
  link, else the user's choice of "new deck" or a saved deck with the same
  hero (decks holding the link first, newest first); the open deck only
  preselects. See ``pick_target``.
* **No hero swaps**: ``pick_target`` answers a link held only by decks with
  another hero with a "new deck"-only choice (``ChoiceReason.LINK_OTHER_HERO``;
  the new deck takes the link) and never lists other-hero decks. The engine below
  still stages and confirms a hero change when given such a target (kept,
  hidden; owner decision 2026-11-13).
* **Split**: a card-list-txt-only sync carries the last approved split over; a sync
  with a PDF follows the deck's ``pdf_split_mode``: ``INFER`` infers it again
  from the matchups (they serve only that) unless the decklist registration pdf has none (then the
  saved split carries over, like ``KEEP``, and the review says why), ``KEEP``
  carries it over like a card list txt sync; a new deck infers unless the review chose ``KEEP`` (a decklist registration pdf without
  matchups: everything in main). The review shows the diff against the
  last approved version; of the importer's split notes only ``UNUSED_SIDEBOARD`` and
  ``SIZE_MISMATCH`` are kept (the diff repeats the others; ``KEEP`` gives
  none of the two, the matchups don't judge a kept split).
* **Deck facts**: a card list txt's name becomes the deck's Fabrary name and
  its format replaces the deck's; the deck's own name never changes on a sync
  (a new deck's own name starts as the import's name). A registration-pdf-only
  sync keeps the Fabrary name and format, even with another hero (a new deck
  from a PDF alone gets the hero's name and no Fabrary name; its format is the
  hero's one legal format, else the user's pick, ``FormatNeededError``).
  Hero, Fabrary name and format changes are staged and applied on confirm. A
  hero change clears the stored default loadout choice.
* **Versions**: confirming adds a version only when the decklist differs
  from the last approved one; deck facts, link, loadout choice and card data
  version are applied either way.
* **Link rule**: the deck updated or created takes the export's link,
  replacing its own; other decks keep theirs (several decks may share a link).
  A registration-pdf-only export has no link: no link changes.
"""

from collections import Counter
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import TYPE_CHECKING, Unpack

from fab_sideboard_companion.cards.database import UnknownCardError
from fab_sideboard_companion.changes.diff import diff
from fab_sideboard_companion.domain.decklist import DeckList, DeckListError
from fab_sideboard_companion.domain.enums import PdfSplitMode
from fab_sideboard_companion.domain.loadout import (
    DerivedLoadout,
    NeedsChoice,
    derive_default,
)
from fab_sideboard_companion.importers import build_deck
from fab_sideboard_companion.importers.fabrary.deck import (
    FORMAT_TITLES,
    SplitNoteKind,
)
from fab_sideboard_companion.store.models import decode_choice
from fab_sideboard_companion.store.repo import (
    DeckNotFoundError,
    NoDeckVersionError,
    add_version,
    create_deck,
    find_decks_by_link,
    get_deck,
    latest_version_id,
    list_decks,
    load_latest,
    newest_deck_id,
    set_fabrary_name,
    set_hero,
    set_link,
    set_loadout_choice,
    set_pdf_split_mode,
    update_deck,
)

if TYPE_CHECKING:
    from collections.abc import Mapping
    from datetime import datetime

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.changes.diff import DecklistDiff
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.enums import Format
    from fab_sideboard_companion.domain.loadout import LoadoutChoice
    from fab_sideboard_companion.importers import ParsedExports
    from fab_sideboard_companion.importers.fabrary.deck import FormatChoice, SplitNote
    from fab_sideboard_companion.store.models import Deck
    from fab_sideboard_companion.store.repo import LeftOutCard, StoredDeckList

KEPT_SPLIT_NOTES = frozenset(
    {SplitNoteKind.UNUSED_SIDEBOARD, SplitNoteKind.SIZE_MISMATCH}
)
"""Split notes a sync review shows beside the diff (the diff's boundary rule)."""
SPLIT_MODE_TITLES = {
    PdfSplitMode.INFER: "Infer from Fabrary's matchups",
    PdfSplitMode.KEEP: "Keep my saved split",
}
"""The split modes as the deck settings name them."""


class SyncError(ValueError):
    """A sync can't be staged or confirmed; the message says why."""


class StaleSyncError(SyncError):
    """The deck changed since the choice or the stage: pick or stage again."""


class FormatNeededError(SyncError):
    """A new deck's format is open: stage again with one of ``options`` as ``fmt``."""

    def __init__(self, options: tuple[Format, ...]) -> None:
        """Keep the formats to pick from."""
        self.options = options
        titles = ", ".join(FORMAT_TITLES[fmt] for fmt in options)
        super().__init__(
            "The decklist registration pdf doesn't tell the deck's format; choose "
            f"one of: {titles}"
        )


# --- Target -----------------------------------------------------------------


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
        SyncTarget(_deck_id(deck)),
        deck.name,
        deck.format,
        link_match,
        deck.modified_at,
    )


_NEW_OPTION = TargetOption(OptionKind.NEW, NEW_DECK)


def _deck_id(deck: Deck) -> int:
    if deck.id is None:
        msg = "The deck must be saved (flushed) first"
        raise ValueError(msg)
    return deck.id


def _load(session: Session, deck_id: int, what: str) -> Deck:
    try:
        return get_deck(session, deck_id)
    except DeckNotFoundError as error:
        msg = f"The {what} (id {deck_id}) no longer exists; choose the deck again"
        raise StaleSyncError(msg) from error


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
        return SyncTarget(_deck_id(same_hero[0]))
    if matches and not same_hero:
        newest = matches[0]
        ref = DeckRef(_deck_id(newest), newest.name)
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


# --- Stage ------------------------------------------------------------------


@dataclass(frozen=True)
class DeckState:
    """What ``stage_sync`` saw of the target deck.

    ``confirm_sync`` compares it with the deck's state then and refuses a
    stage that no longer matches (``StaleSyncError``).
    """

    deck_id: int
    version_id: int
    name: str = field(compare=False)
    """The own name, shown only: a rename after staging is not stale."""
    fabrary_name: str | None
    format: Format
    hero: CardKey
    fabrary_link: str | None
    loadout_choice: tuple[tuple[CardKey, int], ...] | None
    """The stored default loadout choice as sorted ``(key, count)`` pairs."""
    card_db_version: str
    pdf_split_mode: PdfSplitMode


def _state(session: Session, deck: Deck) -> DeckState:
    """Return the deck's state; ``SyncError`` when it has no version."""
    try:
        version_id = latest_version_id(session, deck)
    except NoDeckVersionError as error:
        raise SyncError(str(error)) from error
    choice = decode_choice(deck.default_loadout_choice)
    return DeckState(
        deck_id=_deck_id(deck),
        version_id=version_id,
        name=deck.name,
        fabrary_name=deck.fabrary_name,
        format=deck.format,
        hero=deck.hero_key,
        fabrary_link=deck.fabrary_link,
        loadout_choice=None if choice is None else tuple(sorted(choice.items())),
        card_db_version=deck.card_db_version,
        pdf_split_mode=deck.pdf_split_mode,
    )


@dataclass(frozen=True)
class LinkChange:
    """The target deck takes the export's ``link``.

    ``replaces`` is the target deck's own link it replaces (``None`` when it
    had none or is new). Other decks keep theirs.
    """

    link: str
    replaces: str | None = None


@dataclass(frozen=True)
class StagedSync:
    """A staged sync for the review; nothing is saved until ``confirm_sync``.

    ``before`` is the target deck as staged (``None`` for a new deck) and
    ``previous`` its last approved decklist; ``name`` (the own name: a new
    deck's starts as the import's name, an existing deck's never changes),
    ``fabrary_name`` (the card list txt's name; unchanged without one),
    ``format`` and ``decklist`` are the deck after the sync. ``diff`` compares ``decklist``
    with ``previous``; for a new deck it compares with an empty decklist of
    the same hero, so every card is "added" with its zones (the split to
    confirm) and there is no hero change. ``split_notes`` keeps only
    ``KEPT_SPLIT_NOTES``; ``warnings`` are the import's. ``split_mode`` is how
    a sync with a PDF set the split and what ``confirm_sync`` saves: the
    review's choice, else the target deck's ``pdf_split_mode`` (``INFER`` for
    a new deck; a new ``KEEP`` deck starts from the inferred split), ``None`` without a PDF (see ``split_label``; an
    existing ``INFER`` deck keeps its split when the decklist registration pdf has no matchups);
    ``pdf_has_matchups`` whether that PDF has any (False without a PDF).
    ``deck_link`` is the
    export's link. ``loadout`` is ``derive_default`` of the new main
    equipment with ``kept_choice``: a ``NeedsChoice`` means the user must pick
    a default loadout (``confirm_sync``'s ``loadout_choice``).
    ``card_db_version`` is the version of the card data the decklist was
    built with; ``newest_deck_id`` the highest deck id when staged (a new
    deck's stage is stale once a newer deck exists). ``left_out`` are the
    stored cards ``previous`` lacks because the card data can't read them: the
    sync drops them. ``format_options`` are the formats the user chose
    ``format`` from (a new deck whose format was open), else ``()``.
    """

    target: SyncTarget
    before: DeckState | None
    previous: DeckList | None
    name: str
    fabrary_name: str | None
    format: Format
    decklist: DeckList
    diff: DecklistDiff
    split_notes: tuple[SplitNote, ...]
    warnings: tuple[str, ...]
    split_mode: PdfSplitMode | None
    pdf_has_matchups: bool
    deck_link: str | None
    loadout: DerivedLoadout | NeedsChoice
    card_db_version: str
    newest_deck_id: int | None
    left_out: tuple[LeftOutCard, ...] = ()
    format_options: tuple[Format, ...] = ()

    @property
    def is_new(self) -> bool:
        """Return whether confirming creates a new deck."""
        return self.before is None

    @property
    def split_label(self) -> str:
        """Return where the staged main/sideboard split comes from, for the review."""
        if self.split_mode is None:
            if self.before is not None:
                return "Split: kept from your saved split"
            return "Split: everything in main (a card list txt doesn't mark sideboard cards)"
        if self.before is not None:
            return self._existing_pdf_label()
        base = (
            "Split: inferred from Fabrary's matchups"
            if self.pdf_has_matchups
            else "Split: the decklist registration pdf has no matchups, everything in main"
        )
        if self.split_mode is PdfSplitMode.KEEP:
            return base + ", yours to change"
        if self.pdf_has_matchups:
            return base
        return (
            base
            + "; choose Keep my saved split in Deck settings to mark sideboard cards"
        )

    def _existing_pdf_label(self) -> str:
        if self.split_mode is PdfSplitMode.KEEP:
            return "Split: kept from your saved split"
        if self.pdf_has_matchups:
            return "Split: inferred from Fabrary's matchups"
        return "Split: kept from your saved split (the decklist registration pdf has no matchups)"

    @property
    def is_empty(self) -> bool:
        """Return whether an existing deck's sync changes nothing to review.

        No decklist, deck-fact or link change and no loadout to pick: the UI
        can say "No changes" (still showing split notes and warnings).
        Confirming it still records the card data version (no new version
        is added).
        """
        return (
            self.before is not None
            and not self.left_out
            and self.diff.is_empty
            and not self.deck_changes()
            and isinstance(self.loadout, DerivedLoadout)
        )

    @property
    def kept_choice(self) -> dict[CardKey, int] | None:
        """Return the stored loadout choice the sync keeps (a fresh dict).

        ``None`` for a new deck, a deck without a choice, or a hero change
        (it clears the choice; owner decision 2026-11-13).
        """
        if self.before is None or self.hero_change is not None:
            return None
        choice = self.before.loadout_choice
        return None if choice is None else dict(choice)

    @property
    def hero_change(self) -> tuple[CardKey, CardKey] | None:
        """Return ``(old hero, new hero)``, or ``None``."""
        return self.diff.hero_changed

    @property
    def fabrary_name_change(self) -> tuple[str | None, str | None] | None:
        """Return ``(old, new)`` Fabrary name for an existing deck, or ``None``."""
        if self.before is None or self.before.fabrary_name == self.fabrary_name:
            return None
        return (self.before.fabrary_name, self.fabrary_name)

    @property
    def format_change(self) -> tuple[Format, Format] | None:
        """Return ``(old format, new format)`` for an existing deck, or ``None``."""
        if self.before is None or self.before.format == self.format:
            return None
        return (self.before.format, self.format)

    @property
    def split_mode_change(self) -> PdfSplitMode | None:
        """Return the PDF split mode to save, or ``None`` when it stays.

        Set when the review chose a mode other than the deck's stored one (a
        new deck's is ``INFER``).
        """
        if self.split_mode is None:
            return None
        stored = (
            PdfSplitMode.INFER if self.before is None else self.before.pdf_split_mode
        )
        return None if self.split_mode is stored else self.split_mode

    @property
    def link_change(self) -> LinkChange | None:
        """Return how the link moves on confirm; ``None`` when nothing changes.

        Nothing changes without a link (registration pdf only) or when the target deck
        already holds it.
        """
        if self.deck_link is None:
            return None
        if self.before is None:
            return LinkChange(self.deck_link)
        if self.before.fabrary_link == self.deck_link:
            return None
        return LinkChange(self.deck_link, self.before.fabrary_link)

    @property
    def link_warning(self) -> str | None:
        """Return the warning when an existing deck's own link is replaced.

        Set when the synced deck already has another Fabrary link (e.g. a
        deck picked from the dropdown): the review shows it as a WARNING,
        beside the plain ``deck_changes`` line. ``None`` otherwise.
        """
        link = self.link_change
        if link is None or link.replaces is None:
            return None
        return (
            f"This deck's Fabrary link will change from {link.replaces} to {link.link}"
        )

    def deck_changes(self) -> tuple[str, ...]:
        """Return one line per deck-fact change: Fabrary name, format, link.

        Then one line per stored card the sync drops (``left_out``). The hero
        change is the first line of ``diff.human_summary()``.
        """
        lines: list[str] = []
        if (name := self.fabrary_name_change) is not None:
            if name[0] is None:
                lines.append(f"Fabrary name set to {name[1]}")
            else:
                lines.append(f"Fabrary name changed from {name[0]} to {name[1]}")
        if (fmt := self.format_change) is not None:
            old, new = FORMAT_TITLES[fmt[0]], FORMAT_TITLES[fmt[1]]
            lines.append(f"Format changed from {old} to {new}")
        link = self.link_change
        if link is not None:
            if link.replaces is not None:
                lines.append(
                    f"Fabrary link changed from {link.replaces} to {link.link}"
                )
            elif self.before is not None:
                lines.append(f"Fabrary link set to {link.link}")
        if self.before is not None and self.split_mode_change is not None:
            lines.append(
                f"PDF split mode changed to {SPLIT_MODE_TITLES[self.split_mode_change]}"
            )
        lines.extend(
            f"{card.key}: dropped by this sync, {card.problem(self.card_db_version)}"
            for card in self.left_out
        )
        return tuple(lines)


@dataclass(frozen=True)
class _StageOptions:
    """What ``stage_sync`` and ``stage_hero_change`` add to the plain stage."""

    allow_hero_change: bool = False
    split_mode: PdfSplitMode | None = None
    fmt: Format | None = None


def stage_sync(
    session: Session,
    database: CardDatabase,
    parsed: ParsedExports,
    target: SyncTarget,
    *,
    split_mode: PdfSplitMode | None = None,
    **choice: Unpack[FormatChoice],
) -> StagedSync:
    """Stage a sync of ``parsed`` into ``target``; save nothing.

    ``database`` must carry its ``version`` (``CardDatabase.load``). A
    card-list-txt-only export is built with the deck's last approved decklist (the
    split carries over). With a PDF the deck's ``pdf_split_mode`` decides:
    ``INFER`` infers the split again from the matchups (a PDF without matchups
    carries the last approved split over instead), ``KEEP`` carries the
    last approved split over as a card list txt sync does. A new deck infers
    unless the review chose ``KEEP`` (then it builds the same inferred split and
    only the saved mode differs). ``split_mode`` is the review's choice: with a
    PDF it replaces the deck's stored mode (saved on confirm), without one it
    is ignored.

    The format is the card list txt's. From a decklist registration pdf alone an
    existing deck keeps its format, and a new deck takes ``parsed.format``; when
    that is open, ``fmt`` is the user's pick from ``parsed.format_options``.
    ``fmt`` is ignored when no choice is open.

    A sync never changes a deck's hero: an existing ``target`` with another
    hero than the export's is refused (``stage_hero_change`` is the hidden
    engine support for a hero swap, plan "Future"; ``pick_target`` never
    offers such a target).

    Raises:
        ImportFailed: building the deck failed (only ``previous``-related
            problems are left after ``parse_exports``).
        StaleSyncError: the target deck no longer exists.
        FormatNeededError: a new deck's format is open and ``fmt`` is not given.
        SyncError: ``fmt`` is not one of the open choices; the target deck has
            another hero; the last approved version is missing, or its hero no longer fits the card data (other cards that
            don't are left out, see ``StagedSync.left_out``).
        ValueError: ``database`` has no ``version``.

    """
    options = _StageOptions(split_mode=split_mode, fmt=choice.get("fmt"))
    return _stage(session, database, parsed, target, options)


def stage_hero_change(
    session: Session, database: CardDatabase, parsed: ParsedExports, target: SyncTarget
) -> StagedSync:
    """Stage a sync that may swap the target deck's hero (hidden; see ``stage_sync``)."""
    return _stage(
        session, database, parsed, target, _StageOptions(allow_hero_change=True)
    )


def _deck_format(
    parsed: ParsedExports, before: DeckState | None, chosen: Format | None
) -> Format:
    """Return the format of the deck after the sync (see ``stage_sync``)."""
    if parsed.text is not None:
        return parsed.text.format
    if before is not None:
        return before.format
    if parsed.format is not None:
        return parsed.format
    if chosen is None:
        raise FormatNeededError(parsed.format_options)
    if chosen not in parsed.format_options:
        titles = ", ".join(FORMAT_TITLES[fmt] for fmt in parsed.format_options)
        msg = f"{FORMAT_TITLES[chosen]} is not one of the formats to choose: {titles}"
        raise SyncError(msg)
    return chosen


def _stage(
    session: Session,
    database: CardDatabase,
    parsed: ParsedExports,
    target: SyncTarget,
    options: _StageOptions,
) -> StagedSync:
    split_mode = options.split_mode
    allow_hero_change = options.allow_hero_change
    version = database.version
    if not version:
        msg = "The card database has no version; load it with CardDatabase.load"
        raise ValueError(msg)
    before: DeckState | None = None
    previous: DeckList | None = None
    left_out: tuple[LeftOutCard, ...] = ()
    if target.deck_id is not None:
        deck = _load(session, target.deck_id, "deck")
        before = _state(session, deck)
        if before.hero != parsed.hero_key and not allow_hero_change:
            msg = (
                f"{deck.name} is a {before.hero} deck, but the export's hero is "
                f"{parsed.hero_key}. A sync can't change a deck's hero: import it "
                "as a new deck."
            )
            raise SyncError(msg)
        stored = _previous(session, deck, database)
        previous, left_out = stored.decklist, stored.left_out
    staged_mode: PdfSplitMode | None = None
    if parsed.pdf is not None:
        if split_mode is not None:
            staged_mode = split_mode
        else:
            staged_mode = (
                PdfSplitMode.INFER if before is None else before.pdf_split_mode
            )
    keep_split = before is not None and (
        staged_mode is PdfSplitMode.KEEP
        or (
            staged_mode is PdfSplitMode.INFER
            and parsed.pdf is not None
            and not parsed.pdf.matchups
        )
    )
    deck_format = _deck_format(parsed, before, options.fmt)
    open_choice = before is None and parsed.format is None
    imported = build_deck(
        database, parsed, previous, keep_split=keep_split, fmt=deck_format
    )
    decklist = imported.decklist
    name = imported.name
    fabrary_name = None if parsed.text is None else parsed.text.name.strip() or None
    if before is not None:
        name = before.name
        if fabrary_name is None:
            fabrary_name = before.fabrary_name
    link = imported.deck_link
    kept = None
    if before is not None and decklist.hero == before.hero:
        kept = before.loadout_choice
    return StagedSync(
        target=target,
        before=before,
        previous=previous,
        name=name,
        fabrary_name=fabrary_name,
        format=deck_format,
        decklist=decklist,
        diff=diff(previous or DeckList(decklist.hero, database), decklist),
        split_notes=tuple(
            note for note in imported.split_notes if note.kind in KEPT_SPLIT_NOTES
        ),
        warnings=imported.warnings,
        split_mode=staged_mode,
        pdf_has_matchups=parsed.pdf is not None and bool(parsed.pdf.matchups),
        deck_link=link,
        loadout=derive_default(
            decklist.default_loadout,
            database,
            decklist.hero,
            None if kept is None else dict(kept),
        ),
        card_db_version=version,
        newest_deck_id=newest_deck_id(session),
        left_out=left_out,
        format_options=parsed.format_options if open_choice else (),
    )


def _previous(session: Session, deck: Deck, database: CardDatabase) -> StoredDeckList:
    try:
        return load_latest(session, deck, database)
    except (DeckListError, UnknownCardError) as error:
        msg = (
            f"The last approved version of {deck.name} no longer fits the card "
            f"data {database.version}: {error}"
        )
        raise SyncError(msg) from error


# --- Confirm ----------------------------------------------------------------


@dataclass(frozen=True)
class SyncResult:
    """What a confirmed sync wrote: the deck, its newest version, the link change.

    ``version_id`` is the deck's newest version: the one added, or the last
    approved one when the decklist did not change (``version_added`` False;
    a stage with left-out cards always adds one).
    ``link_change`` is ``None`` when no link changed.
    """

    deck_id: int
    version_id: int
    version_added: bool
    link_change: LinkChange | None = None


def _check_current(
    session: Session, database: CardDatabase, staged: StagedSync
) -> None:
    """Raise ``StaleSyncError`` when the stage no longer matches the store."""
    if database.version != staged.card_db_version:
        msg = (
            f"This sync was staged with card data {staged.card_db_version}, not "
            f"{database.version}; stage it again"
        )
        raise StaleSyncError(msg)
    if staged.before is not None:
        deck = _load(session, staged.before.deck_id, "deck")
        now = _state(session, deck)
        if staged.split_mode is None:  # no PDF: the split mode played no part
            now = replace(now, pdf_split_mode=staged.before.pdf_split_mode)
        if now != staged.before:
            msg = (
                f"{deck.name} changed since this sync was staged (a newer "
                "version, or another Fabrary name, format, hero, link, loadout choice, "
                "PDF split mode (with a PDF) or card data version); stage it again"
            )
            raise StaleSyncError(msg)
    else:
        newest = newest_deck_id(session)
        seen = staged.newest_deck_id
        if newest is not None and (seen is None or newest > seen):
            msg = (
                "A deck was saved since this new deck was staged (was it "
                "confirmed already?); stage it again"
            )
            raise StaleSyncError(msg)


def _pair_totals(deck: DeckList) -> dict[str, Counter[CardKey]]:
    return {
        "deck cards (main + sideboard)": deck.main + deck.side_cards,
        "equipment (main + sideboard)": deck.default_loadout + deck.side_equipment,
        "Demi-Heroes": deck.demi_heroes,
    }


def _check_correction(staged: DeckList, corrected: DeckList) -> None:
    """Raise ``SyncError`` unless ``corrected`` only moves cards main <-> side."""
    if corrected.hero != staged.hero:
        msg = (
            f"The corrected decklist's hero {corrected.hero} is not the staged "
            f"hero {staged.hero}"
        )
        raise SyncError(msg)
    before, after = _pair_totals(staged), _pair_totals(corrected)
    problems = [
        f"{key}: {after[what][key]} {what}, staged {counts[key]}"
        for what, counts in before.items()
        for key in sorted(set(counts) | set(after[what]))
        if counts[key] != after[what][key]
    ]
    if problems:
        msg = (
            "A correction may only move cards between main and sideboard: "
            + "; ".join(problems)
        )
        raise SyncError(msg)


def _check_choice(
    database: CardDatabase, decklist: DeckList, choice: LoadoutChoice
) -> None:
    """Raise ``SyncError`` unless ``choice`` is a legal default loadout.

    Legal: not empty, and ``derive_default`` equips exactly the chosen items
    (none dropped as not in the main equipment, none ignored as not fitting).
    """
    chosen = Counter(choice)
    if not chosen or any(count < 1 for count in chosen.values()):
        msg = "A default loadout choice needs at least one item, each count >= 1"
        raise SyncError(msg)
    result = derive_default(decklist.default_loadout, database, decklist.hero, choice)
    if (
        not isinstance(result, DerivedLoadout)
        or result.dropped
        or Counter(result.loadout.items) != chosen
    ):
        listed = ", ".join(f"{key} x{count}" for key, count in sorted(chosen.items()))
        msg = (
            "The default loadout choice must be part of the main-deck equipment "
            f"and fit the hero's slots: {listed}"
        )
        raise SyncError(msg)


def _check_loadout(
    database: CardDatabase,
    staged: StagedSync,
    final: DeckList,
    choice: LoadoutChoice | None,
) -> None:
    """Raise ``SyncError`` for an illegal choice, or none where one is needed."""
    if choice is not None:
        _check_choice(database, final, choice)
        return
    result = derive_default(
        final.default_loadout, database, final.hero, staged.kept_choice
    )
    if isinstance(result, NeedsChoice):
        msg = (
            "The main-deck equipment overflows the hero's slots: pick a default "
            "loadout (loadout_choice)"
        )
        raise SyncError(msg)


def confirm_sync(
    session: Session,
    database: CardDatabase,
    staged: StagedSync,
    *,
    decklist: DeckList | None = None,
    loadout_choice: LoadoutChoice | None = None,
) -> SyncResult:
    """Apply ``staged`` in the caller's transaction; flush, never commit.

    Creates the deck (new, with its Fabrary name) or applies the staged hero,
    Fabrary name and format changes (the own name never changes); adds the decklist as the newest version unless it equals the
    last approved one and the stage left no stored card out; applies the link rule (``set_link``); sets
    ``card_db_version``. ``database`` is the card data the stage was built
    with. ``decklist`` is the user's corrected split: the same cards per key
    as ``staged.decklist``, only moved between main and sideboard (deck
    cards, or equipment). ``loadout_choice`` is stored as the deck's default
    loadout choice when given; without one the stored choice stays, except
    that a hero change clears it. A choice is required when the final main
    equipment needs one (``NeedsChoice`` with ``staged.kept_choice``). Every
    check runs before the first write. On any error the caller rolls back.

    Raises:
        StaleSyncError: ``database`` is another card data version; the deck
            was deleted, has a newer version, or changed Fabrary name, format,
            hero, link, loadout choice, PDF split mode or card data version;
            for a new deck, a newer deck was saved
            (e.g. this stage was confirmed already).
        SyncError: the correction changes more than the split; the loadout
            choice is empty, not part of the main equipment or does not fit;
            no choice is given where one is needed.

    """
    _check_current(session, database, staged)
    final = staged.decklist
    if decklist is not None:
        _check_correction(staged.decklist, decklist)
        final = decklist
    _check_loadout(database, staged, final, loadout_choice)
    version_added = True
    if staged.before is None:
        deck = create_deck(
            session,
            name=staged.name,
            deck_format=staged.format,
            decklist=final,
            card_db_version=staged.card_db_version,
        )
        if staged.fabrary_name is not None:
            set_fabrary_name(session, deck, staged.fabrary_name)
    else:
        deck = get_deck(session, staged.before.deck_id)
        if staged.hero_change is not None:
            set_hero(session, deck, final.hero)
        version_added = final != staged.previous or bool(staged.left_out)
        if version_added:
            add_version(session, deck, final)
        update_deck(
            session,
            deck,
            deck_format=staged.format,
            card_db_version=staged.card_db_version,
        )
        if staged.fabrary_name_change is not None:
            set_fabrary_name(session, deck, staged.fabrary_name)
    if staged.split_mode_change is not None:
        set_pdf_split_mode(session, deck, staged.split_mode_change)
    link = staged.link_change
    if link is not None:
        set_link(session, deck, link.link)
    if loadout_choice is not None or staged.hero_change is not None:
        set_loadout_choice(session, deck, loadout_choice)
    version_id = latest_version_id(session, deck)
    return SyncResult(_deck_id(deck), version_id, version_added, link)
