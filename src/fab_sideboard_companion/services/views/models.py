"""Plain data the screens draw: views built by ``services/``.

The library's own types are used wherever they exist (``ParsedExports``,
``DeckChoice``, ``StagedSync``, ``StagedChange``, ``DeckList``,
``NeedsChoice``, ``Flag``); the classes here only carry what a screen shows
and the library has no type for (a deck page, a loadout line with its icon, a count with its caption, ...).
Nothing here holds a ``Deck`` row: views are read before the session closes.
"""

from dataclasses import dataclass, field
from enum import Enum, StrEnum
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.decklist import DeckZone
from fab_sideboard_companion.importers.fabrary.deck import FORMAT_TITLES

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fab_sideboard_companion.changes.matchup_inbox import AutoImportResult
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.enums import Format, PdfSplitMode
    from fab_sideboard_companion.domain.flags import Flag
    from fab_sideboard_companion.domain.loadout import ModularZones
    from fab_sideboard_companion.importers.fabrary.deck import UnsidedReport

type Counts = dict[CardKey, int]

PAIRS: tuple[tuple[DeckZone, DeckZone], ...] = (
    (DeckZone.MAIN, DeckZone.SIDE_CARDS),
    (DeckZone.DEFAULT_LOADOUT, DeckZone.SIDE_EQUIPMENT),
)
"""The zone pairs the split editor moves copies between (main zone, side zone)."""


def format_title(deck_format: Format) -> str:
    """Return the format as Fabrary writes it ("Classic Constructed")."""
    return FORMAT_TITLES[deck_format]


@dataclass(frozen=True)
class DroppedFile:
    """A file given to an uploader: its name, size and bytes.

    A file over the 2 MB limit is never read: its ``data`` is empty.
    """

    name: str
    size: int
    data: bytes


@dataclass(frozen=True)
class ParsedSummary:
    """What an import read, for the target choice."""

    sources: str
    """One of "card list txt and decklist registration pdf", "card list txt" or
    "decklist registration pdf only" (what the target choice shows after "Exports:")."""
    has_text: bool
    name: str | None
    """The card list txt's deck name (``None`` for a decklist registration pdf alone)."""
    hero: str
    format: Format | None
    """The deck's format; ``None`` while open (the user picks one of ``format_options``)."""
    stated_format: Format | None
    """The card list txt's format; ``None`` for a decklist registration pdf alone."""
    deck_link: str | None
    format_options: tuple[Format, ...]
    """The formats to pick from while the format is open, else ``()``."""
    legal_formats: tuple[Format, ...]
    """The formats the hero is legal in, ignoring bans (``()``: in none)."""

    @property
    def legal_titles(self) -> str:
        """Return the legal formats' titles: "A and B", three as "A, B and C"."""
        titles = [format_title(fmt) for fmt in self.legal_formats]
        if len(titles) <= 1:
            return "".join(titles)
        return f"{', '.join(titles[:-1])} and {titles[-1]}"


@dataclass(frozen=True)
class DeckSummary:
    """One row of the sidebar deck list."""

    deck_id: int
    name: str
    hero: str
    format: Format
    modified: str
    """When the deck changed, as the picker shows it (``deck_views.format_modified``)."""
    review_pending: bool = False
    """The deck has a staged sync waiting for its review."""


@dataclass(frozen=True)
class Metric:
    """One deck count with its breakdown (the caption, "" for none)."""

    label: str
    value: int
    caption: str


@dataclass(frozen=True)
class ZoneLine:
    """One card of a zone: copies, key and its equipment icon ("" for none)."""

    count: int
    key: CardKey
    icon: str = ""


@dataclass(frozen=True)
class ZoneList:
    """One zone of the deck page's decklist."""

    label: str
    total: int
    lines: tuple[ZoneLine, ...]


@dataclass(frozen=True)
class LoadoutLine:
    """One line of a default loadout: a slot group and what it holds.

    ``key`` is ``None`` for an empty slot; ``icon`` names the equipment type
    or weapon subtype (``domain/icons.py``); ``note`` is "2H" for a two-handed
    weapon.
    """

    group: str
    icon: str
    key: CardKey | None
    note: str = ""


@dataclass(frozen=True)
class ConflictView:
    """One overflowing slot group the user picks for (``NeedsChoice.options``).

    ``copies`` counts each candidate's copies.
    """

    subject: str
    title: str
    copies: Mapping[CardKey, int]


class LoadoutPick(Enum):
    """Why the main equipment, overflowing the slots, still needs a default pick."""

    OPEN = "open"
    """No default was picked."""
    STALE = "stale"
    """The saved choice no longer applies."""


@dataclass(frozen=True)
class WornState:
    """The review's Default loadout section: what is worn, as the owner edits it.

    ``worn`` counts the worn copies per key (like a ``LoadoutChoice``);
    ``pending`` the contested groups of an overflowing main equipment (each
    must be answered: a worn candidate, or its subject in ``left_empty``).
    ``zones`` are the slots the modular copies show in (``Loadout.preferred``);
    ``chosen`` are those the user clicked (or saved): only they come off when
    another item takes the slot, other copies move to a free one.
    Treat it as immutable: ``deck_views.toggle`` and ``leave_empty`` return new
    states.
    """

    worn: Counts
    left_empty: frozenset[str] = frozenset()
    pending: tuple[ConflictView, ...] = ()
    zones: ModularZones = ()
    chosen: ModularZones = ()


@dataclass(frozen=True)
class LoadoutAnswer:
    """The review's answer for ``confirm_sync`` (``deck_views.loadout_answer``).

    ``decklist`` is the split-corrected decklist with the worn items in main;
    ``choice`` the default-loadout choice to save (``None``: keep nothing
    stored, or the main equipment's own default). ``missing`` titles the
    unanswered groups, ``problems`` (key ``"loadout"``) what else blocks
    Confirm. ``zones`` are the modular slots to save (``()``: the automatic
    placement). Confirm is allowed when ``ready``.
    """

    decklist: DeckList
    choice: Counts | None = None
    missing: tuple[str, ...] = ()
    problems: Mapping[str, str] = field(default_factory=dict)
    zones: ModularZones = ()

    @property
    def ready(self) -> bool:
        """Return whether Confirm is allowed."""
        return not self.missing and not self.problems


@dataclass(frozen=True)
class ItemChip:
    """One clickable item of a slot row.

    ``copy`` numbers the chips of one key in a row (only the Hands row has
    one per copy). ``reason`` says why an unworn item can't be worn (a worn
    one can always be taken off). ``left`` counts the unassigned copies of a
    modular item of which the deck holds several (0: no count shown).
    ``waits`` is the subject of the unanswered pending group the item is a
    candidate of ("" for none).
    """

    key: CardKey
    icon: str
    worn: bool
    copy: int = 0
    note: str = ""
    reason: str = ""
    left: int = 0
    waits: str = ""


@dataclass(frozen=True)
class SlotRow:
    """One slot row of the loadout (Hands, Head, Chest, Arms, Legs).

    ``chips`` are every item that can go there, alphabetically. ``pending``
    marks a row holding candidates of an unanswered group; ``leave_empty`` is
    the subject its "Leave empty" button answers ("" without one) and
    ``left_empty`` says it was answered that way.
    """

    group: str
    chips: tuple[ItemChip, ...] = ()
    pending: bool = False
    leave_empty: str = ""
    left_empty: bool = False


@dataclass(frozen=True)
class EquipmentView:
    """The Default loadout section: slot rows and the unanswered groups."""

    rows: tuple[SlotRow, ...]
    open_groups: tuple[ConflictView, ...] = ()


@dataclass(frozen=True)
class DeckView:
    """Everything the deck page shows for the open deck."""

    deck_id: int
    name: str
    hero: str
    format: Format
    link: str | None
    fabrary_name: str | None
    modified: str
    """When the deck changed, as the page shows it (``deck_views.format_modified``)."""
    turn_order: str
    card_db_version: str
    split_mode: PdfSplitMode
    metrics: tuple[Metric, ...] = ()
    flags: tuple[Flag, ...] = ()
    zones: tuple[ZoneList, ...] = ()
    loadout_pick: LoadoutPick | None = None
    """Set when the default loadout needs a pick."""
    problem: str | None = None
    """Set when the last version can't be read with the current card data."""
    review_pending: bool = False
    """A staged sync waits for its review; a second sync is refused at confirm."""


@dataclass(frozen=True)
class SplitRow:
    """One deck card of the split editor: its total and the copies in the sideboard.

    ``default_side`` is the sideboard copies of the staged split (what the
    row's reset goes back to).
    """

    key: CardKey
    total: int
    side: int
    default_side: int = 0

    @property
    def main(self) -> int:
        """Return the copies left in main."""
        return self.total - self.side

    @property
    def differs(self) -> bool:
        """Return whether the row differs from its default assignment."""
        return self.side != self.default_side


@dataclass(frozen=True)
class Confirmed:
    """What a confirm wrote, for the one-time message."""

    deck_id: int
    deck_name: str
    is_new: bool
    version_added: bool
    pending: bool = False
    """The sync was stored as a pending review, nothing of the deck changed."""
    matchups: AutoImportResult | None = None
    """What the automatic Fabrary matchup import did in this step, if it ran."""
    loadout_warning: str | None = None
    """The default loadout the import picked, when the slots left a choice."""
    unsided: UnsidedReport | None = None
    """Main deck cards no Fabrary matchup mentions, as the confirmed split left them."""


@dataclass(frozen=True)
class ImportNotes:
    """The deck page's "About this import" box of a newly created deck."""

    deck_id: int
    split_line: str
    hint: str | None
    """How to mark the sideboard, when the exports give no split."""
    split_notes: tuple[str, ...]
    warnings: tuple[str, ...]
    copied: str | None
    log: tuple[str, ...]
    """Every card of the export, as the import log lists it."""
    matchups: str | None = None
    """What the automatic Fabrary matchup import did, as text."""


# --- Matchup import -------------------------------------------------------------


@dataclass(frozen=True)
class MatchupLine:
    """A Fabrary matchup's summary line: turn order, cards, changes, note.

    ``changes`` are the signed change lines (the screen draws the cards with
    the pitch setting); ``note`` is ``""`` without one.
    """

    turn_order: str
    cards: str
    changes: tuple[tuple[int, CardKey], ...]
    note: str


# --- Import of a new deck (the new app) ------------------------------


class MatchupState(StrEnum):
    """What happened to the export's matchups."""

    NONE_IN_EXPORT = "none_in_export"
    """No decklist registration pdf, or one without matchups."""
    WAITING = "waiting"
    """Not imported yet; the deck page says what they wait for (e.g. a loadout pick)."""
    IMPORTED = "imported"


@dataclass(frozen=True)
class NewDeckImport:
    """What importing a new deck did, for the page it opens on."""

    deck_id: int
    deck_name: str
    matchups: MatchupState
    matchups_created: int
    unclear_names: int
    """Created matchups that name no hero yet (their Fabrary name stands for it)."""
    unsided_cards: int
    unsided_copies: int | None
    """Copies main holds beyond the size all matchups agree on, if known."""
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class EditView:
    """The Deck screen's card split and equipment, as one edit shows them.

    ``rows`` are the deck cards with their sideboard copies; ``dirty`` says the
    edit differs from the saved deck and ``can_save`` that Save is allowed
    (also for a deck whose unreadable cards the save drops). ``locked`` is a
    deck waiting for its matchup review: nothing edits, ``notice`` says why.
    ``missing`` and ``problems`` are what blocks Save, ``left_out`` the cards
    the save drops, all as finished plain text.
    """

    deck_id: int
    hero: str
    rows: tuple[SplitRow, ...]
    main: int
    side: int
    count_line: str
    equipment: EquipmentView
    dirty: bool
    can_save: bool
    locked: bool
    notice: str | None
    missing: tuple[str, ...]
    problems: tuple[str, ...]
    left_out: tuple[str, ...]
