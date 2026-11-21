"""Plain data the screens draw: views built by ``ui/services.py``.

The library's own types are used wherever they exist (``ParsedExports``,
``DeckChoice``, ``StagedSync``, ``DeckList``, ``NeedsChoice``, ``Flag``); the
classes here only carry what a screen shows and the library has no type for
(a deck page, a loadout line with its icon, a count with its caption, ...).
Nothing here holds a ``Deck`` row: views are read before the session closes.
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.decklist import DeckZone
from fab_sideboard_companion.importers.fabrary.deck import FORMAT_TITLES

if TYPE_CHECKING:
    from collections.abc import Mapping
    from datetime import datetime

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.enums import Format, PdfSplitMode
    from fab_sideboard_companion.domain.flags import Flag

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
    """A file given to the import box: its name, size and bytes.

    A file over the 2 MB limit is never read: its ``data`` is empty.
    """

    name: str
    size: int
    data: bytes


@dataclass(frozen=True)
class ParsedSummary:
    """What "Read exports" found, for the target choice."""

    sources: str
    """One of "card list txt and decklist registration pdf", "card list txt" or
    "decklist registration pdf only" (what the target choice shows after "Exports:")."""
    has_text: bool
    name: str | None
    """The card list txt's deck name (``None`` for a decklist registration pdf alone)."""
    hero: str
    format: Format
    stated_format: Format | None
    """The card list txt's format; ``None`` when inferred from the hero (decklist registration pdf alone)."""
    deck_link: str | None


@dataclass(frozen=True)
class DeckSummary:
    """One row of the sidebar deck list."""

    deck_id: int
    name: str
    hero: str
    format: Format
    modified_at: datetime
    modified: str
    """``modified_at`` as the picker shows it (``views.format_modified``)."""

    @property
    def caption(self) -> str:
        """Return "Hero · Format" and, on a second line, "modified <time>"."""
        return f"{self.hero} · {format_title(self.format)}  \nmodified {self.modified}"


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
    or weapon subtype (``ui/icons.py``); ``note`` is "2H" for a two-handed
    weapon.
    """

    group: str
    icon: str
    key: CardKey | None
    note: str = ""


@dataclass(frozen=True)
class LoadoutView:
    """A resolved default loadout: its lines (hands first) and the spares.

    ``from_choice`` is set when the main equipment overflows the slots and the
    saved choice picked this loadout.
    """

    lines: tuple[LoadoutLine, ...]
    spares: tuple[CardKey, ...] = ()
    from_choice: bool = False


@dataclass(frozen=True)
class ConflictView:
    """One overflowing slot group the user picks for (``NeedsChoice.options``).

    ``copies`` counts each candidate's copies; ``message`` says why it
    overflows (the conflict's flag messages).
    """

    subject: str
    title: str
    message: str
    copies: Mapping[CardKey, int]

    @property
    def candidates(self) -> tuple[CardKey, ...]:
        """Return the distinct items, sorted."""
        return tuple(sorted(self.copies))

    @property
    def uses_numbers(self) -> bool:
        """Return whether the picker needs number inputs, not a radio.

        Numbers when an item has several copies, and for the hands and the
        modular items, where more than one item may be kept.
        """
        return self.subject in {"hands", "modular"} or any(
            count > 1 for count in self.copies.values()
        )


@dataclass(frozen=True)
class ChoiceNeeded:
    """The main equipment overflows the slots: the user picks a default.

    ``fixed`` is always equipped; ``spares`` never is (copies no pick could
    keep); ``stale`` says a saved choice no longer applies.
    """

    fixed: tuple[CardKey, ...]
    conflicts: tuple[ConflictView, ...]
    spares: tuple[CardKey, ...] = ()
    stale: bool = False


@dataclass(frozen=True)
class PickResult:
    """A live check of the user's loadout picks.

    ``loadout`` is the preview once every group is answered and the picks fit
    (``choice`` is then what ``confirm_sync`` gets); ``unanswered``,
    ``problems`` and ``fits`` are keyed by conflict subject.
    """

    loadout: LoadoutView | None
    choice: Counts | None = None
    unanswered: tuple[str, ...] = ()
    problems: Mapping[str, str] = field(default_factory=dict)
    fits: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class WornState:
    """The review's Default loadout section: what is worn, as the owner edits it.

    ``worn`` counts the worn copies per key (like a ``LoadoutChoice``);
    ``pending`` the contested groups of an overflowing main equipment (each
    must be answered: a worn candidate, or its subject in ``left_empty``).
    Treat it as immutable: ``views.wear``, ``take_off`` and ``leave_empty``
    return new states.
    """

    worn: Counts
    left_empty: frozenset[str] = frozenset()
    pending: tuple[ConflictView, ...] = ()


@dataclass(frozen=True)
class LoadoutAnswer:
    """The review's answer for ``confirm_sync`` (``views.loadout_answer``).

    ``decklist`` is the split-corrected decklist with the worn items in main;
    ``choice`` the default-loadout choice to save (``None``: keep nothing
    stored, or the main equipment's own default). ``missing`` titles the
    unanswered groups, ``problems`` (key ``"loadout"``) what else blocks
    Confirm. Confirm is allowed when ``ready``.
    """

    decklist: DeckList
    choice: Counts | None = None
    missing: tuple[str, ...] = ()
    problems: Mapping[str, str] = field(default_factory=dict)

    @property
    def ready(self) -> bool:
        """Return whether Confirm is allowed."""
        return not self.missing and not self.problems


@dataclass(frozen=True)
class SlotRow:
    """One slot row of the equipment list (Hands, Head, Chest, Arms, Legs).

    ``items`` are the worn items (a 2H weapon carries the "2H" note);
    ``empty_note`` says what could fill an empty row ("A or B could fill
    it."); ``pick`` holds the candidates of a pending, unanswered group.
    """

    group: str
    icon: str
    items: tuple[LoadoutLine, ...] = ()
    empty_note: str = ""
    pick: tuple[CardKey, ...] = ()


@dataclass(frozen=True)
class SideEntry:
    """One sideboard equipment copy: ``reason`` says why it can't be worn."""

    key: CardKey
    reason: str = ""
    can_wear: bool = True


@dataclass(frozen=True)
class EquipmentView:
    """The Default loadout section: slot rows and the sideboard equipment."""

    rows: tuple[SlotRow, ...]
    sideboard: tuple[SideEntry, ...]


@dataclass(frozen=True)
class DeckView:
    """Everything the deck page shows for the open deck."""

    deck_id: int
    name: str
    hero: str
    format: Format
    link: str | None
    fabrary_name: str | None
    modified_at: datetime
    modified: str
    """``modified_at`` as the page shows it (``views.format_modified``)."""
    turn_order: str
    card_db_version: str
    split_mode: PdfSplitMode
    metrics: tuple[Metric, ...] = ()
    flags: tuple[Flag, ...] | None = ()
    """``None`` while the format's checks don't exist yet (SAGE)."""
    zones: tuple[ZoneList, ...] = ()
    loadout: LoadoutView | ChoiceNeeded | None = None
    equipment: EquipmentView | None = None
    problem: str | None = None
    """Set when the last version can't be read with the current card data."""


@dataclass(frozen=True)
class SplitRow:
    """One card of the split editor: its total and the copies in the sideboard."""

    key: CardKey
    slot: str
    total: int
    side: int

    @property
    def main(self) -> int:
        """Return the copies left in main (or the main-deck equipment)."""
        return self.total - self.side


@dataclass(frozen=True)
class Confirmed:
    """What a confirm wrote, for the one-time message."""

    deck_id: int
    deck_name: str
    is_new: bool
    version_added: bool
