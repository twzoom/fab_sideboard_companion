"""Sync staging (M1-M4): build what a sync would change; save nothing.

The flow: ``parse_exports``/``parse_inputs`` (``ImportFailed`` on bad
input) -> ``pick_target`` -> when it returns a ``DeckChoice``, the user picks
one of its ``options`` -> ``stage_sync`` with the chosen ``SyncTarget`` -> the
review shows the ``StagedSync`` -> ``confirm_sync`` -> the caller commits.
``pick_target`` is in ``sync_target``, ``confirm_sync`` in ``sync_confirm``.
For the hidden hero-change support see "No hero swaps" in ``sync_target``.

Everything kept across UI reruns is plain immutable data holding deck ids,
never ``Deck`` rows: ``SyncTarget``, ``DeckChoice`` and ``StagedSync``.
``stage_sync`` saves nothing.

Rules (spec "Deck import & sync", owner decisions 2026-11-13):

* **Split**: a card-list-txt-only sync carries the last approved split over; a sync
  with a PDF follows the deck's ``pdf_split_mode``: ``INFER`` infers it again
  from the matchups (they serve only that) unless the decklist registration pdf has none (then the
  saved split carries over, like ``KEEP``, and the review says why), ``KEEP``
  carries it over like a card list txt sync. When the two give different
  decklists, the stage holds the other one too (``other_split``) and the review
  asks. A new deck infers (a decklist registration pdf without matchups:
  everything in main) and is saved as ``KEEP``. The review shows the diff against the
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
* **Link rule**: the deck updated or created takes the export's link,
  replacing its own; other decks keep theirs (several decks may share a link).
  A registration-pdf-only export has no link: no link changes.
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Unpack

from fab_sideboard_companion.cards.database import UnknownCardError
from fab_sideboard_companion.changes.diff import diff
from fab_sideboard_companion.changes.sync_target import deck_id_of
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
    FormatChoice,
    SplitNoteKind,
)
from fab_sideboard_companion.store.models import (
    decode_choice,
    decode_modular_zones,
)
from fab_sideboard_companion.store.plan_copy import count_plan
from fab_sideboard_companion.store.repo import (
    DeckNotFoundError,
    NoDeckVersionError,
    get_deck,
    latest_version_id,
    load_latest,
    newest_deck_id,
)

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.changes.diff import DecklistDiff
    from fab_sideboard_companion.changes.sync_target import SyncTarget
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.enums import Format
    from fab_sideboard_companion.domain.loadout import ModularZones
    from fab_sideboard_companion.importers import ParsedExports
    from fab_sideboard_companion.importers.fabrary.deck import SplitNote
    from fab_sideboard_companion.store.models import Deck
    from fab_sideboard_companion.store.plan_copy import PlanCopy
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


def load_deck(session: Session, deck_id: int, what: str) -> Deck:
    """Return the deck; ``StaleSyncError`` when it no longer exists."""
    try:
        return get_deck(session, deck_id)
    except DeckNotFoundError as error:
        msg = f"The {what} (id {deck_id}) no longer exists; choose the deck again"
        raise StaleSyncError(msg) from error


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
    modular_zones: ModularZones = ()
    """The stored slots of modular equipment."""


def deck_state(session: Session, deck: Deck) -> DeckState:
    """Return the deck's state; ``SyncError`` when it has no version."""
    try:
        version_id = latest_version_id(session, deck)
    except NoDeckVersionError as error:
        raise SyncError(str(error)) from error
    choice = decode_choice(deck.default_loadout_choice)
    return DeckState(
        deck_id=deck_id_of(deck),
        version_id=version_id,
        name=deck.name,
        fabrary_name=deck.fabrary_name,
        format=deck.format,
        hero=deck.hero_key,
        fabrary_link=deck.fabrary_link,
        loadout_choice=None if choice is None else tuple(sorted(choice.items())),
        card_db_version=deck.card_db_version,
        pdf_split_mode=deck.pdf_split_mode,
        modular_zones=decode_modular_zones(deck.default_modular_zones),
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
class SplitOption:
    """The decklist a sync gives with the other PDF split mode."""

    mode: PdfSplitMode
    decklist: DeckList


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
    a new deck, which ``confirm_sync`` saves as ``KEEP``), ``None`` without a PDF (see ``split_label``; an
    existing ``INFER`` deck keeps its split when the decklist registration pdf has no matchups);
    ``other_split`` is what the other mode would give, only when it is another
    decklist (an existing deck and a PDF with matchups);
    ``pdf_has_matchups`` whether that PDF has any (False without a PDF).
    ``deck_link`` is the
    export's link. ``loadout`` is ``derive_default`` of the new main
    equipment with ``kept_choice``: a ``NeedsChoice`` means the user must pick
    a default loadout, now or later on the deck page.
    ``card_db_version`` is the version of the card data the decklist was
    built with; ``newest_deck_id`` the highest deck id when staged (a new
    deck's stage is stale once a newer deck exists). ``left_out`` are the
    stored cards ``previous`` lacks because the card data can't read them: the
    sync drops them. ``format_options`` are the formats the user chose
    ``format`` from (a new deck whose format was open), else ``()``.
    ``copy_from`` is the saved deck a new deck copies its plan from
    (``copy_source_name`` its name, ``copy_counts`` what it holds when staged;
    ``confirm_sync`` copies what is stored then), else ``None``.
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
    copy_from: int | None = None
    copy_source_name: str | None = None
    copy_counts: PlanCopy | None = None
    other_split: SplitOption | None = None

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
        if self.pdf_has_matchups:
            return "Split: inferred from Fabrary's matchups"
        return (
            "Split: the decklist registration pdf has no matchups, everything in main"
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

        No decklist, deck-fact or link change: the UI can say "No changes"
        (still showing split notes and warnings) unless ``other_split`` is set.
        Confirming it still records the card data version (no new version
        is added).
        """
        return (
            self.before is not None
            and not self.left_out
            and self.diff.is_empty
            and not self.deck_changes()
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
    def kept_zones(self) -> ModularZones:
        """Return the stored modular slots the sync keeps (a hero change none)."""
        if self.before is None or self.hero_change is not None:
            return ()
        return self.before.modular_zones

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

        Set when the review of an existing deck chose a mode other than the
        stored one (a new deck is always saved as ``KEEP``).
        """
        if self.split_mode is None or self.before is None:
            return None
        if self.split_mode is self.before.pdf_split_mode:
            return None
        return self.split_mode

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
        if self.split_mode_change is not None:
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
    copy_from: int | None = None


class StageChoice(FormatChoice, total=False):
    """The optional keywords of ``stage_sync``: ``fmt`` and ``copy_from``."""

    copy_from: int | None
    """The saved deck a new deck copies its plan from."""


def stage_sync(
    session: Session,
    database: CardDatabase,
    parsed: ParsedExports,
    target: SyncTarget,
    *,
    split_mode: PdfSplitMode | None = None,
    **choice: Unpack[StageChoice],
) -> StagedSync:
    """Stage a sync of ``parsed`` into ``target``; save nothing.

    ``database`` must carry its ``version`` (``CardDatabase.load``). A
    card-list-txt-only export is built with the deck's last approved decklist (the
    split carries over). With a PDF the deck's ``pdf_split_mode`` decides:
    ``INFER`` infers the split again from the matchups (a PDF without matchups
    carries the last approved split over instead), ``KEEP`` carries the
    last approved split over as a card list txt sync does. A new deck infers.
    ``split_mode`` is the review's choice: with a PDF it replaces an existing
    deck's stored mode (saved on confirm), else it is ignored.

    The format is the card list txt's. From a decklist registration pdf alone an
    existing deck keeps its format, and a new deck takes ``parsed.format``; when
    that is open, ``fmt`` is the user's pick from ``parsed.format_options``.
    ``fmt`` is ignored when no choice is open.

    ``copy_from`` (a new deck only) is a saved deck with the export's hero whose
    plan the new deck copies on confirm (``store.plan_copy``).

    A sync never changes a deck's hero: an existing ``target`` with another
    hero than the export's is refused (``stage_hero_change`` is the hidden
    engine support for a hero swap, plan "Future"; ``pick_target`` never
    offers such a target).

    Raises:
        ImportFailed: building the deck failed (only ``previous``-related
            problems are left after ``parse_exports``).
        StaleSyncError: the target deck or the ``copy_from`` deck no longer exists.
        FormatNeededError: a new deck's format is open and ``fmt`` is not given.
        SyncError: ``fmt`` is not one of the open choices; ``copy_from`` is given
            for an existing deck or names a deck of another hero; the target deck has
            another hero; the last approved version is missing, or its hero no longer fits the card data (other cards that
            don't are left out, see ``StagedSync.left_out``).
        ValueError: ``database`` has no ``version``.

    """
    options = _StageOptions(
        split_mode=split_mode, fmt=choice.get("fmt"), copy_from=choice.get("copy_from")
    )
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
        deck = load_deck(session, target.deck_id, "deck")
        before = deck_state(session, deck)
        if before.hero != parsed.hero_key and not allow_hero_change:
            msg = (
                f"{deck.name} is a {before.hero} deck, but the export's hero is "
                f"{parsed.hero_key}. A sync can't change a deck's hero: import it "
                "as a new deck."
            )
            raise SyncError(msg)
        stored = previous_of(session, deck, database)
        previous, left_out = stored.decklist, stored.left_out
    source = _copy_source(session, parsed, before, options.copy_from)
    staged_mode: PdfSplitMode | None = None
    if parsed.pdf is not None:
        if before is None:
            staged_mode = PdfSplitMode.INFER
        else:
            staged_mode = split_mode or before.pdf_split_mode
    has_matchups = parsed.pdf is not None and bool(parsed.pdf.matchups)
    keep_split = before is not None and (
        staged_mode is PdfSplitMode.KEEP
        or (staged_mode is PdfSplitMode.INFER and not has_matchups)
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
    kept_zones = None
    if before is not None and decklist.hero == before.hero:
        kept = before.loadout_choice
        kept_zones = before.modular_zones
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
        pdf_has_matchups=has_matchups,
        deck_link=link,
        loadout=derive_default(
            decklist.default_loadout,
            database,
            decklist.hero,
            None if kept is None else dict(kept),
            () if kept_zones is None else kept_zones,
        ),
        card_db_version=version,
        newest_deck_id=newest_deck_id(session),
        left_out=left_out,
        format_options=parsed.format_options if open_choice else (),
        copy_from=None if source is None else options.copy_from,
        copy_source_name=None if source is None else source.name,
        copy_counts=None if source is None else count_plan(session, source),
        other_split=(
            _other_split(database, parsed, previous, decklist, keep_split=keep_split)
            if before is not None and has_matchups
            else None
        ),
    )


def _other_split(
    database: CardDatabase,
    parsed: ParsedExports,
    previous: DeckList | None,
    decklist: DeckList,
    *,
    keep_split: bool,
) -> SplitOption | None:
    """Return what the other PDF split mode gives when it is another decklist.

    For an existing deck's sync with a PDF that has matchups; ``decklist`` was
    built with ``keep_split`` (the format plays no part in the cards).
    """
    other = build_deck(database, parsed, previous, keep_split=not keep_split).decklist
    if other == decklist:
        return None
    return SplitOption(PdfSplitMode.INFER if keep_split else PdfSplitMode.KEEP, other)


def _copy_source(
    session: Session,
    parsed: ParsedExports,
    before: DeckState | None,
    copy_from: int | None,
) -> Deck | None:
    """Return the deck to copy a plan from (``None`` without ``copy_from``)."""
    if copy_from is None:
        return None
    if before is not None:
        msg = "Only a new deck can copy a plan from another deck"
        raise SyncError(msg)
    source = load_deck(session, copy_from, "deck to copy from")
    if source.hero_key != parsed.hero_key:
        msg = (
            f"{source.name} is a {source.hero_key} deck, but the export's hero is "
            f"{parsed.hero_key}: a plan copies only between decks of one hero"
        )
        raise SyncError(msg)
    return source


def previous_of(session: Session, deck: Deck, database: CardDatabase) -> StoredDeckList:
    """Return the deck's last approved decklist; ``SyncError`` when it no longer fits."""
    try:
        return load_latest(session, deck, database)
    except (DeckListError, UnknownCardError) as error:
        msg = (
            f"The last approved version of {deck.name} no longer fits the card "
            f"data {database.version}: {error}"
        )
        raise SyncError(msg) from error
