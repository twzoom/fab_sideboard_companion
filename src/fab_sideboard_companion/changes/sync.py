"""Sync service (M1-M4): pick the target deck, stage a sync, confirm it.

The flow (T27): ``parse_exports``/``parse_inputs`` (``ImportFailed`` on bad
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

* **Target**: no question only when unambiguous; see ``pick_target``.
* **Split**: a text-only sync carries the last approved split over; a sync
  with a PDF infers it again (its matchups serve only that). The review shows
  the diff against the last approved version; of T18's split notes only
  ``UNUSED_SIDEBOARD`` and ``SIZE_MISMATCH`` are kept (the diff repeats the
  others).
* **Deck facts**: a text export's name and format replace the deck's; a
  PDF-only sync keeps both, even with another hero (a new deck from a PDF
  alone gets the hero's name and inferred format). Hero, name and format
  changes are staged and applied on confirm. A hero change clears the stored
  default loadout choice.
* **Versions**: confirming adds a version only when the decklist differs
  from the last approved one; deck facts, link, loadout choice and card data
  version are applied either way.
* **Link rule**: the deck updated or created takes the export's link,
  replacing its own; any other holder has it cleared (``LinkChange``, the
  review note) and keeps everything else. A PDF-only export has no link:
  no link changes.
"""

from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import UnknownCardError
from fab_sideboard_companion.changes.diff import diff
from fab_sideboard_companion.domain.decklist import DeckList, DeckListError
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
    find_deck_by_link,
    get_deck,
    latest_version,
    latest_version_id,
    list_decks,
    newest_deck_id,
    set_hero,
    set_link,
    set_loadout_choice,
    update_deck,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.changes.diff import DecklistDiff
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.enums import Format
    from fab_sideboard_companion.domain.loadout import LoadoutChoice
    from fab_sideboard_companion.importers import ParsedExports
    from fab_sideboard_companion.importers.fabrary.deck import SplitNote
    from fab_sideboard_companion.store.models import Deck

KEPT_SPLIT_NOTES = frozenset(
    {SplitNoteKind.UNUSED_SIDEBOARD, SplitNoteKind.SIZE_MISMATCH}
)
"""Split notes a sync review shows beside the diff (T25's boundary rule)."""


class SyncError(ValueError):
    """A sync can't be staged or confirmed; the message says why."""


class StaleSyncError(SyncError):
    """The deck changed since the choice or the stage: pick or stage again."""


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


class OptionKind(StrEnum):
    """What a ``TargetOption`` offers."""

    NEW = "new"
    """Create a new deck."""
    OPEN = "open"
    """Update the open deck."""
    LINKED = "linked"
    """Update the saved deck holding the export's link (not the open one)."""
    SAVED = "saved"
    """Update a saved deck (no deck is open and none holds the link)."""


@dataclass(frozen=True)
class TargetOption:
    """One answer to a ``DeckChoice``: pass ``target`` to ``stage_sync``."""

    kind: OptionKind
    target: SyncTarget
    deck_name: str | None = None

    def __post_init__(self) -> None:
        """Reject a new-deck option with a deck, or an update without one."""
        if (self.kind is OptionKind.NEW) != (self.target.deck_id is None):
            msg = f"{self.kind} option does not fit target {self.target}"
            raise ValueError(msg)
        if (self.deck_name is None) != (self.target.deck_id is None):
            msg = "An update option needs the deck name, a new-deck option none"
            raise ValueError(msg)

    @property
    def label(self) -> str:
        """Return the option as the UI shows it."""
        match self.kind:
            case OptionKind.NEW:
                return "New deck"
            case OptionKind.OPEN:
                return f"Update {self.deck_name} (the open deck)"
            case OptionKind.LINKED:
                return f"Update {self.deck_name} (holds the export's Fabrary link)"
            case OptionKind.SAVED:
                return f"Update {self.deck_name}"


class ChoiceReason(StrEnum):
    """Why ``pick_target`` asks (spec "Forked or copied decks")."""

    NO_MATCH = "no_match"
    """No deck is open and no saved deck holds the export's link."""
    NO_LINK = "no_link"
    """No deck is open and the export has no link (a PDF, or a text export
    without one)."""
    LINK_ELSEWHERE = "link_elsewhere"
    """A deck is open, but another saved deck holds the export's link."""
    FORK = "fork"
    """The open deck has another link and no saved deck holds the export's."""


_CHOICE_MESSAGES: Mapping[ChoiceReason, str] = {
    ChoiceReason.NO_MATCH: "No saved deck has this export's Fabrary link.",
    ChoiceReason.NO_LINK: (
        "The export has no Fabrary link, so it can't be matched to a saved deck."
    ),
    ChoiceReason.LINK_ELSEWHERE: (
        "The export's Fabrary link belongs to another saved deck, not the open one."
    ),
    ChoiceReason.FORK: (
        "The open deck has another Fabrary link (this export may be a fork or copy)."
    ),
}


@dataclass(frozen=True)
class DeckChoice:
    """The user picks where the sync goes; ``options`` in the order shown."""

    reason: ChoiceReason
    options: tuple[TargetOption, ...]

    @property
    def message(self) -> str:
        """Return why the user is asked."""
        return _CHOICE_MESSAGES[self.reason]


def _update(kind: OptionKind, deck: Deck) -> TargetOption:
    return TargetOption(kind, SyncTarget(_deck_id(deck)), deck.name)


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
    session: Session, parsed: ParsedExports, open_deck_id: int | None
) -> SyncTarget | DeckChoice:
    """Return where the sync goes, or the choice the user must make.

    No question only when unambiguous: with a deck open, the open deck when the
    export has no link (e.g. a PDF), its link is the open deck's, or the open
    deck has no link and no other deck holds it; with no deck open, the saved
    deck holding the link, or a new deck when nothing is saved. Otherwise a
    ``DeckChoice``: nothing open and no match (or no link): "new deck" or any
    saved deck (``list_decks`` order); open deck vs another deck holding the link:
    the open deck, the linked deck or "new deck"; the open deck has another
    link and no deck holds the export's (a fork): the open deck or "new deck".

    Raises:
        StaleSyncError: no deck has ``open_deck_id``.

    """
    link = parsed.deck_link
    holder = None if link is None else find_deck_by_link(session, link)
    if open_deck_id is None:
        return _pick_saved(session, holder, has_link=link is not None)
    open_deck = _load(session, open_deck_id, "open deck")
    if link is None or link == open_deck.fabrary_link:
        return SyncTarget(open_deck_id)
    if holder is not None:
        options = (
            _update(OptionKind.OPEN, open_deck),
            _update(OptionKind.LINKED, holder),
            _NEW_OPTION,
        )
        return DeckChoice(ChoiceReason.LINK_ELSEWHERE, options)
    if open_deck.fabrary_link is None:
        return SyncTarget(open_deck_id)
    options = (_update(OptionKind.OPEN, open_deck), _NEW_OPTION)
    return DeckChoice(ChoiceReason.FORK, options)


def _pick_saved(
    session: Session, holder: Deck | None, *, has_link: bool
) -> SyncTarget | DeckChoice:
    """Return the target when no deck is open (``holder`` holds the link)."""
    if holder is not None:
        return SyncTarget(_deck_id(holder))
    decks = list_decks(session)
    if not decks:
        return NEW_DECK
    saved = tuple(_update(OptionKind.SAVED, deck) for deck in decks)
    reason = ChoiceReason.NO_MATCH if has_link else ChoiceReason.NO_LINK
    return DeckChoice(reason, (_NEW_OPTION, *saved))


# --- Stage ------------------------------------------------------------------


@dataclass(frozen=True)
class DeckRef:
    """A saved deck, by id, with its name for messages."""

    deck_id: int
    name: str


@dataclass(frozen=True)
class DeckState:
    """What ``stage_sync`` saw of the target deck.

    ``confirm_sync`` compares it with the deck's state then and refuses a
    stage that no longer matches (``StaleSyncError``).
    """

    deck_id: int
    version_id: int
    name: str
    format: Format
    hero: CardKey
    fabrary_link: str | None
    loadout_choice: tuple[tuple[CardKey, int], ...] | None
    """The stored default loadout choice as sorted ``(key, count)`` pairs."""
    card_db_version: str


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
        format=deck.format,
        hero=deck.hero_key,
        fabrary_link=deck.fabrary_link,
        loadout_choice=None if choice is None else tuple(sorted(choice.items())),
        card_db_version=deck.card_db_version,
    )


@dataclass(frozen=True)
class LinkChange:
    """The target deck takes the export's ``link``.

    ``replaces`` is the target deck's own link it replaces (``None`` when it
    had none or is new); ``taken_from`` is the other deck that loses the link,
    ``None`` when no deck held it.
    """

    link: str
    replaces: str | None = None
    taken_from: DeckRef | None = None

    @property
    def note(self) -> str | None:
        """Return the review note about the deck losing the link, if any."""
        if self.taken_from is None:
            return None
        return (
            f"{self.taken_from.name} loses the Fabrary link {self.link}: the "
            "synced deck takes it. Nothing else changes on that deck."
        )


@dataclass(frozen=True)
class StagedSync:
    """A staged sync for the review; nothing is saved until ``confirm_sync``.

    ``before`` is the target deck as staged (``None`` for a new deck) and
    ``previous`` its last approved decklist; ``name``, ``format`` and
    ``decklist`` are the deck after the sync. ``diff`` compares ``decklist``
    with ``previous``; for a new deck it compares with an empty decklist of
    the same hero, so every card is "added" with its zones (the split to
    confirm) and there is no hero change. ``split_notes`` keeps only
    ``KEPT_SPLIT_NOTES``; ``warnings`` are the import's. ``deck_link`` is the
    export's link and ``link_holder`` the deck holding it when staged (maybe
    the target itself). ``loadout`` is ``derive_default`` of the new main
    equipment with ``kept_choice``: a ``NeedsChoice`` means the user must pick
    a default loadout (``confirm_sync``'s ``loadout_choice``).
    ``card_db_version`` is the version of the card data the decklist was
    built with; ``newest_deck_id`` the highest deck id when staged (a new
    deck's stage is stale once a newer deck exists).
    """

    target: SyncTarget
    before: DeckState | None
    previous: DeckList | None
    name: str
    format: Format
    decklist: DeckList
    diff: DecklistDiff
    split_notes: tuple[SplitNote, ...]
    warnings: tuple[str, ...]
    deck_link: str | None
    link_holder: DeckRef | None
    loadout: DerivedLoadout | NeedsChoice
    card_db_version: str
    newest_deck_id: int | None

    @property
    def is_new(self) -> bool:
        """Return whether confirming creates a new deck."""
        return self.before is None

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
    def name_change(self) -> tuple[str, str] | None:
        """Return ``(old name, new name)`` for an existing deck, or ``None``."""
        if self.before is None or self.before.name == self.name:
            return None
        return (self.before.name, self.name)

    @property
    def format_change(self) -> tuple[Format, Format] | None:
        """Return ``(old format, new format)`` for an existing deck, or ``None``."""
        if self.before is None or self.before.format == self.format:
            return None
        return (self.before.format, self.format)

    @property
    def link_change(self) -> LinkChange | None:
        """Return how the link moves on confirm; ``None`` when nothing changes.

        Nothing changes without a link (PDF only) or when the target deck
        already holds it.
        """
        if self.deck_link is None:
            return None
        if self.before is None:
            return LinkChange(self.deck_link, None, self.link_holder)
        holder = self.link_holder
        if holder is not None and holder.deck_id == self.before.deck_id:
            return None
        return LinkChange(self.deck_link, self.before.fabrary_link, self.link_holder)

    def deck_changes(self) -> tuple[str, ...]:
        """Return one line per deck-fact change: name, format, link.

        The hero change is the first line of ``diff.human_summary()``.
        """
        lines: list[str] = []
        if (name := self.name_change) is not None:
            lines.append(f"Name changed from {name[0]} to {name[1]}")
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
            if (note := link.note) is not None:
                lines.append(note)
        return tuple(lines)


def stage_sync(
    session: Session,
    database: CardDatabase,
    parsed: ParsedExports,
    target: SyncTarget,
) -> StagedSync:
    """Stage a sync of ``parsed`` into ``target``; save nothing.

    ``database`` must carry its ``version`` (``CardDatabase.load``). A
    text-only export is built with the deck's last approved decklist (the
    split carries over); with a PDF the split is inferred again.

    Raises:
        ImportFailed: building the deck failed (only ``previous``-related
            problems are left after ``parse_exports``).
        StaleSyncError: the target deck no longer exists.
        SyncError: the last approved version is missing or no longer fits
            the card data.
        ValueError: ``database`` has no ``version``.

    """
    version = database.version
    if not version:
        msg = "The card database has no version; load it with CardDatabase.load"
        raise ValueError(msg)
    before: DeckState | None = None
    previous: DeckList | None = None
    if target.deck_id is not None:
        deck = _load(session, target.deck_id, "deck")
        before = _state(session, deck)
        previous = _previous(session, deck, database)
    # build_deck uses ``previous`` only without a PDF (a PDF re-infers the split).
    imported = build_deck(database, parsed, previous)
    decklist = imported.decklist
    name, deck_format = imported.name, imported.format
    if before is not None and parsed.text is None:
        name, deck_format = before.name, before.format
    link = imported.deck_link
    holder = None if link is None else find_deck_by_link(session, link)
    kept = None
    if before is not None and decklist.hero == before.hero:
        kept = before.loadout_choice
    return StagedSync(
        target=target,
        before=before,
        previous=previous,
        name=name,
        format=deck_format,
        decklist=decklist,
        diff=diff(previous or DeckList(decklist.hero, database), decklist),
        split_notes=tuple(
            note for note in imported.split_notes if note.kind in KEPT_SPLIT_NOTES
        ),
        warnings=imported.warnings,
        deck_link=link,
        link_holder=None if holder is None else DeckRef(_deck_id(holder), holder.name),
        loadout=derive_default(
            decklist.default_loadout,
            database,
            decklist.hero,
            None if kept is None else dict(kept),
        ),
        card_db_version=version,
        newest_deck_id=newest_deck_id(session),
    )


def _previous(session: Session, deck: Deck, database: CardDatabase) -> DeckList:
    try:
        return latest_version(session, deck, database)
    except (DeckListError, UnknownCardError) as error:
        msg = (
            f"The last approved version of {deck.name} no longer fits the card "
            f"data {database.version}: {error}"
        )
        raise SyncError(msg) from error


# --- Confirm ----------------------------------------------------------------


@dataclass(frozen=True)
class SyncResult:
    """What a confirmed sync wrote: the deck, its newest version, the link move.

    ``version_id`` is the deck's newest version: the one added, or the last
    approved one when the decklist did not change (``version_added`` False).
    ``link_change`` is ``None`` when no link changed; its ``taken_from`` is
    the deck that lost the link (``link_note`` says so).
    """

    deck_id: int
    version_id: int
    version_added: bool
    link_change: LinkChange | None = None

    @property
    def link_note(self) -> str | None:
        """Return the note about the deck that lost the link, if any."""
        return None if self.link_change is None else self.link_change.note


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
        if _state(session, deck) != staged.before:
            msg = (
                f"{deck.name} changed since this sync was staged (a newer "
                "version, or another name, format, hero, link, loadout choice or "
                "card data version); stage it again"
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
    if staged.deck_link is not None:
        holder = find_deck_by_link(session, staged.deck_link)
        now = None if holder is None else _deck_id(holder)
        seen = None if staged.link_holder is None else staged.link_holder.deck_id
        if now != seen:
            msg = (
                f"The Fabrary link {staged.deck_link} moved to another deck "
                "since this sync was staged; stage it again"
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

    Creates the deck (new) or applies the staged hero, name and format
    changes; adds the decklist as the newest version unless it equals the
    last approved one; applies the link rule (``set_link``); sets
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
            was deleted, has a newer version, or changed name, format, hero,
            link, loadout choice or card data version; the export's link
            moved to another deck; for a new deck, a newer deck was saved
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
    else:
        deck = get_deck(session, staged.before.deck_id)
        if staged.hero_change is not None:
            set_hero(session, deck, final.hero)
        version_added = final != staged.previous
        if version_added:
            add_version(session, deck, final)
        update_deck(
            session,
            deck,
            name=staged.name,
            deck_format=staged.format,
            card_db_version=staged.card_db_version,
        )
    link = staged.link_change
    if link is not None:
        taken = set_link(session, deck, link.link)
        taken_ref = None if taken is None else DeckRef(_deck_id(taken), taken.name)
        link = LinkChange(link.link, link.replaces, taken_ref)
    if loadout_choice is not None or staged.hero_change is not None:
        set_loadout_choice(session, deck, loadout_choice)
    version_id = latest_version_id(session, deck)
    return SyncResult(_deck_id(deck), version_id, version_added, link)
