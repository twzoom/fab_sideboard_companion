"""View models of the all-matchups grid: plain text and numbers."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.matchup import PlanKey

NO_SWAP = -1
"""The ``shared`` entry of a cell that no shared swap makes."""


@dataclass(frozen=True)
class GridColumn:
    """One plan of the grid: ``label`` names it (hero and variant)."""

    plan: PlanKey
    label: str
    deck_size: int


@dataclass(frozen=True)
class GridRow:
    """One deck card; the lists run parallel to the columns.

    ``now`` is the copies the plan plays, ``shared`` the index into
    ``GridView.swaps`` of the shared swap the plan reads for the card
    (``NO_SWAP`` for none). A cell goes from ``floor`` (the card's main copies
    when it is core, else 0) up to ``most`` (all copies of the decklist).
    """

    card: CardKey
    main: int
    side: int
    start: int
    floor: int
    now: tuple[int, ...]
    shared: tuple[int, ...]

    @property
    def most(self) -> int:
        """The most copies a plan can play: all of the decklist's."""
        return self.main + self.side


@dataclass(frozen=True)
class GridSlot:
    """One place of the loadout; ``worn`` and ``options`` run parallel to the columns.

    ``default`` is the item of the default loadout, ``worn`` what the plan wears
    there (``None``: nothing) and ``options`` what it can wear instead.
    """

    group: str
    default: CardKey | None
    worn: tuple[CardKey | None, ...]
    options: tuple[tuple[CardKey, ...], ...]


@dataclass(frozen=True)
class SharedSwapView:
    """A shared swap: ``change`` copies of ``card`` from the default, in ``plans``.

    ``plans`` are all the plans it is on in, archived ones included;
    ``heroes`` are the labels of the heroes it lists.
    """

    id: str
    card: CardKey
    change: int
    heroes: tuple[str, ...]
    plans: tuple[PlanKey, ...]


@dataclass(frozen=True)
class GridGroup:
    """A class, talent or tag some column hero has, with the plans of such heroes."""

    name: str
    kind: str
    plans: tuple[PlanKey, ...]


@dataclass(frozen=True)
class GridView:
    """The grid: columns, rows, equipment, shared swaps and groups; or a message."""

    columns: tuple[GridColumn, ...] = ()
    rows: tuple[GridRow, ...] = ()
    equipment: tuple[GridSlot, ...] = ()
    swaps: tuple[SharedSwapView, ...] = ()
    groups: tuple[GridGroup, ...] = ()
    message: str | None = None
    deck_target: int = 0


@dataclass(frozen=True)
class SwapIndex:
    """The shared swaps and which one a plan reads for a card."""

    views: tuple[SharedSwapView, ...]
    by_cell: dict[tuple[CardKey, PlanKey], int]

    def of(self, card: CardKey, plan: PlanKey) -> int:
        """Return the index of the swap ``plan`` reads for ``card``, or ``NO_SWAP``."""
        return self.by_cell.get((card, plan), NO_SWAP)


def swap_index(views: tuple[SharedSwapView, ...]) -> SwapIndex:
    """Index ``views`` by card and plan."""
    return SwapIndex(
        views,
        {(s.card, plan): n for n, s in enumerate(views) for plan in s.plans},
    )
