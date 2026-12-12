"""Tests of the all-matchups grid service and sharing a swap."""

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.changes.shared_swap import SharedSwapError
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch, PlanKind
from fab_sideboard_companion.domain.matchup import PlanKey
from fab_sideboard_companion.engine.deck_resolution import LoadoutChoiceNeededError
from fab_sideboard_companion.services.matchups import set_rule_enabled
from fab_sideboard_companion.store import plans, repo, resolution
from fab_sideboard_companion.store.db import get_session
from tests.services.services_helpers import BRAVO_NAME, DORI_NAME, create_matchup, pk

SINK = CardKey("Sink Below", Pitch(1))


@pytest.fixture
def deck(library: services.core.Library, matchup_deck: int) -> int:
    create_matchup(matchup_deck, BRAVO_NAME)
    create_matchup(matchup_deck, DORI_NAME)
    return matchup_deck


def _grid(deck_id: int) -> services.views.grid_views.GridView:
    grid = services.matchup_grid(deck_id)
    assert grid is not None
    return grid


def _row(deck_id: int, key: CardKey) -> services.views.grid_views.GridRow:
    (row,) = (r for r in _grid(deck_id).rows if r.card == key)
    return row


def test_columns_are_the_hero_plans_by_hero(deck: int) -> None:
    columns = _grid(deck).columns
    assert [c.plan for c in columns] == sorted([pk(BRAVO_NAME), pk(DORI_NAME)])


def test_a_target_plan_is_no_column(library: services.core.Library, deck: int) -> None:
    services.create_target(deck, "@class:guardian")
    assert {c.plan.hero.name for c in _grid(deck).columns} == {BRAVO_NAME, DORI_NAME}


def test_a_variant_is_its_own_column(deck: int) -> None:
    services.create_variant(deck, PlanKey(CardKey(BRAVO_NAME), PlanKind.FIRST), [])
    labels = [c.label for c in _grid(deck).columns]
    assert len(labels) == 3
    assert len(set(labels)) == 3


def test_a_row_has_the_copies_and_the_limits(deck: int) -> None:
    row = _row(deck, SINK)
    assert (row.main, row.side, row.most, row.start) == (2, 1, 3, 2)
    assert len(row.now) == len(row.shared) == 2


def test_sharing_marks_the_cells_of_the_plans_it_is_on_in(deck: int) -> None:
    services.share_swap(deck, SINK, 1, [pk(BRAVO_NAME)])
    grid = _grid(deck)
    (swap,) = grid.swaps
    assert (swap.card, swap.change, swap.plans) == (SINK, 1, (pk(BRAVO_NAME),))
    cells = dict(
        zip(
            (c.plan.hero.name for c in grid.columns),
            zip(_row(deck, SINK).now, _row(deck, SINK).shared, strict=True),
            strict=True,
        )
    )
    assert cells[BRAVO_NAME] == (3, 0)
    assert cells[DORI_NAME][1] == -1


def test_a_swap_that_a_plan_has_off_is_not_on_there(
    library: services.core.Library, deck: int
) -> None:
    services.share_swap(deck, SINK, 1, [pk(BRAVO_NAME)])
    (swap,) = _grid(deck).swaps
    set_rule_enabled(deck, pk(BRAVO_NAME), swap.id, enabled=False)
    assert _grid(deck).swaps[0].plans == ()


def test_sharing_again_keeps_the_plans(deck: int) -> None:
    services.share_swap(deck, SINK, 1, [pk(BRAVO_NAME), pk(DORI_NAME)])
    (swap,) = _grid(deck).swaps
    services.share_swap_again(deck, swap.id, -1)
    (again,) = _grid(deck).swaps
    assert again.change == -1
    assert set(again.plans) == {pk(BRAVO_NAME), pk(DORI_NAME)}


def test_sharing_again_with_no_change_is_refused(deck: int) -> None:
    services.share_swap(deck, SINK, 1, [pk(BRAVO_NAME)])
    (swap,) = _grid(deck).swaps
    with pytest.raises(SharedSwapError):
        services.share_swap_again(deck, swap.id, 0)
    assert _grid(deck).swaps[0].change == 1


def test_sharing_again_of_a_deleted_swap_is_refused(deck: int) -> None:
    with pytest.raises(SharedSwapError):
        services.share_swap_again(deck, "01968a2e-4c1d-7a3b-9f00-0123456789aa", 1)


def test_a_group_lists_the_plans_of_its_heroes(deck: int) -> None:
    grid = _grid(deck)
    plans = {p for group in grid.groups for p in group.plans}
    assert plans <= {c.plan for c in grid.columns}
    assert grid.groups
    assert all(isinstance(p, PlanKey) for p in plans)


def test_a_tag_is_a_group_of_the_heroes_it_is_on(deck: int) -> None:
    services.set_opponent_heroes(deck, "Wall", [BRAVO_NAME])
    (group,) = (g for g in _grid(deck).groups if g.kind == "tag")
    assert (group.name, group.plans) == ("Wall", (pk(BRAVO_NAME),))


def test_an_archived_plan_is_no_column_but_keeps_its_swap(
    library: services.core.Library, deck: int
) -> None:
    services.share_swap(deck, SINK, 1, [pk(BRAVO_NAME), pk(DORI_NAME)])
    with get_session(library.engine) as session:
        plans.set_archived(
            session, repo.get_deck(session, deck), CardKey(DORI_NAME), archived=True
        )
        session.commit()
    grid = _grid(deck)
    assert [c.plan for c in grid.columns] == [pk(BRAVO_NAME)]
    (swap,) = grid.swaps
    assert set(swap.plans) == {pk(BRAVO_NAME), pk(DORI_NAME)}
    services.share_swap_again(deck, swap.id, -1)
    (again,) = _grid(deck).swaps
    assert set(again.plans) == {pk(BRAVO_NAME), pk(DORI_NAME)}


def test_a_loadout_that_needs_a_choice_gives_a_message(
    deck: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise LoadoutChoiceNeededError

    monkeypatch.setattr(resolution, "resolve_all", refuse)
    grid = _grid(deck)
    assert grid.message
    assert grid.columns == ()


def test_an_unreadable_list_gives_none(
    deck: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise repo.NoDeckVersionError

    monkeypatch.setattr(resolution, "resolve_all", refuse)
    assert services.matchup_grid(deck) is None
