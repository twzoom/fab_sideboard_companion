"""Services: the sync review."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.changes.diff import diff
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.ui import (
    views,
)
from fab_sideboard_companion.ui.models import (
    format_title,
)
from fab_sideboard_companion.ui.services.core import _cards
lazy from fab_sideboard_companion.domain.cards import CardKey

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fab_sideboard_companion.changes.diff import DecklistDiff
    from fab_sideboard_companion.changes.sync_stage import StagedSync
    from fab_sideboard_companion.domain.enums import (
        Format,
    )
    from fab_sideboard_companion.domain.loadout import LoadoutChoice
    from fab_sideboard_companion.ui.models import (
        ChoiceNeeded,
        ConflictView,
        EquipmentView,
        LoadoutAnswer,
        LoadoutView,
        Metric,
        SplitRow,
        WornState,
    )


# --- Review -------------------------------------------------------------------


def review_diff(staged: StagedSync, decklist: DeckList) -> DecklistDiff:
    """Return the diff of ``decklist`` against the last approved version.

    A new deck compares with an empty decklist, so every card is "added".
    """
    previous = staged.previous or DeckList(decklist.hero, _cards())
    return diff(previous, decklist)


def export_diff(decklist: DeckList) -> DecklistDiff:
    """Return ``decklist`` against an empty one: every card of the export, "added"."""
    return diff(DeckList(decklist.hero, _cards()), decklist)


def is_unchanged(staged: StagedSync, decklist: DeckList) -> bool:
    """Return whether the review has nothing to show: "No changes"."""
    return staged.is_empty and decklist == staged.decklist


def deck_counts(decklist: DeckList) -> tuple[Metric, Metric, Metric]:
    """Return Decklist, Main Cards and Sideboard Cards (``views.deck_counts``)."""
    return views.deck_counts(decklist)


def count_line(decklist: DeckList) -> str:
    """Return the review's count line (the deck page's labels and captions)."""
    return views.count_line(decklist)


def split_rows(decklist: DeckList, staged: DeckList) -> list[SplitRow]:
    """Return one row per deck card, defaults from ``staged``."""
    return views.split_rows(decklist, staged)


def split_counts(decklist: DeckList) -> tuple[int, int]:
    """Return the deck cards' copies in ``(main, sideboard)``."""
    return views.split_counts(decklist)


def with_side_edits(decklist: DeckList, side: Mapping[CardKey, int]) -> DeckList:
    """Return ``decklist`` with the split editor's sideboard copies of deck cards."""
    return views.with_side_edits(decklist, _cards(), side)


def describe_loadout(
    decklist: DeckList, choice: LoadoutChoice | None
) -> LoadoutView | ChoiceNeeded:
    """Return the default loadout of ``decklist`` with ``choice``."""
    return views.describe_loadout(decklist, _cards(), choice)


def format_name(deck_format: Format) -> str:
    """Return the format as Fabrary writes it ("Classic Constructed")."""
    return format_title(deck_format)


def initial_worn(decklist: DeckList, kept_choice: LoadoutChoice | None) -> WornState:
    """Return what is worn at the start of the review (``views.initial_worn``)."""
    return views.initial_worn(decklist, _cards(), kept_choice)


def wear(state: WornState, key: CardKey, decklist: DeckList) -> WornState:
    """Return ``state`` with one more copy of ``key`` worn (``views.wear``)."""
    return views.wear(state, key, decklist, _cards())


def take_off(state: WornState, key: CardKey) -> WornState:
    """Return ``state`` with one copy of ``key`` taken off (``views.take_off``)."""
    return views.take_off(state, key)


def leave_empty(state: WornState, subject: str) -> WornState:
    """Return ``state`` with a pending group left empty (``views.leave_empty``)."""
    return views.leave_empty(state, subject)


def loadout_answer(
    base: DeckList, state: WornState, kept_choice: LoadoutChoice | None
) -> LoadoutAnswer:
    """Return the decklist and choice to confirm (``views.loadout_answer``)."""
    return views.loadout_answer(base, _cards(), state, kept_choice)


def equipment_view(decklist: DeckList, state: WornState) -> EquipmentView:
    """Return the Default loadout section for a worn state (``views.equipment_view``)."""
    return views.equipment_view(decklist, _cards(), state)


def unanswered(state: WornState) -> tuple[ConflictView, ...]:
    """Return the pending groups still to answer (``views.unanswered``)."""
    return views.unanswered(state)
