"""Tests of the grid views."""

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.matchup import PlanKey
from fab_sideboard_companion.services.views import grid_views

CARD = CardKey("Sink Below")
FIRST = PlanKey(CardKey("Dorinthea"))
SECOND = PlanKey(CardKey("Fang"))


def _swap(swap_id: str, *plans: PlanKey) -> grid_views.SharedSwapView:
    return grid_views.SharedSwapView(swap_id, CARD, 1, (), plans)


def test_the_index_finds_the_swap_of_a_cell() -> None:
    index = grid_views.swap_index((_swap("a", FIRST), _swap("b", SECOND)))
    assert (index.of(CARD, FIRST), index.of(CARD, SECOND)) == (0, 1)


def test_a_cell_without_a_swap_has_no_swap() -> None:
    index = grid_views.swap_index((_swap("a", FIRST),))
    assert index.of(CARD, SECOND) == grid_views.NO_SWAP
    assert index.of(CardKey("Other"), FIRST) == grid_views.NO_SWAP


def test_a_row_can_hold_as_many_as_the_decklist() -> None:
    row = grid_views.GridRow(CARD, 2, 1, 2, 0, (2,), (-1,))
    assert row.most == 3
