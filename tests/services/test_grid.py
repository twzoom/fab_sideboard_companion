"""Tests of the all-matchups grid service and sharing a swap."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.changes import plan_edit
from fab_sideboard_companion.changes.shared_swap import SharedSwapError
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Format, Pitch, PlanKind
from fab_sideboard_companion.domain.matchup import PlanKey
from fab_sideboard_companion.engine.deck_resolution import LoadoutChoiceNeededError
from fab_sideboard_companion.services.matchups import set_rule_enabled
from fab_sideboard_companion.store import plans, repo, resolution
from fab_sideboard_companion.store.db import get_session
from tests.factories import (
    FILLERS,
    LOADOUT_BLADE_A,
    LOADOUT_BLADE_B,
    LOADOUT_HEAD,
    SAMPLE_HERO,
    SPARE_HEAD,
)
from tests.services.library_helpers import SAMPLE_VERSION
from tests.services.services_helpers import (
    BRAVO_NAME,
    DORI_NAME,
    create_matchup,
    hero_rules,
    pk,
)

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.engine.deck_resolution import MatchupResult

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


# --- Equipment -----------------------------------------------------------------


@pytest.fixture
def geared(clean_library: services.core.Library, clean_deck: int) -> int:
    """Return a deck with a full loadout and a spare head, with two matchups."""
    create_matchup(clean_deck, BRAVO_NAME)
    create_matchup(clean_deck, DORI_NAME)
    return clean_deck


@pytest.fixture
def twin_blades(
    session: Session, clean_library: services.core.Library, clean_db: CardDatabase
) -> int:
    """Return a deck that wears the same weapon twice and has two others."""
    decklist = DeckList(
        SAMPLE_HERO,
        clean_db,
        main=dict.fromkeys(FILLERS, 3),
        default_loadout={LOADOUT_BLADE_A: 2},
        side_equipment={LOADOUT_BLADE_B: 2},
    )
    deck = repo.create_deck(
        session,
        name="Twins",
        deck_format=Format.CC,
        decklist=decklist,
        card_db_version=SAMPLE_VERSION,
    )
    session.commit()
    assert deck.id is not None
    create_matchup(deck.id, BRAVO_NAME)
    return deck.id


def _worn(deck_id: int, hero: str) -> list[CardKey | None]:
    grid = _grid(deck_id)
    column = [c.plan for c in grid.columns].index(pk(hero))
    return [slot.worn[column] for slot in grid.equipment]


def test_a_slot_is_a_row_and_both_hands_count(geared: int) -> None:
    slots = _grid(geared).equipment
    groups = [slot.group for slot in slots]
    assert groups == ["Hands", "Hands", "Head", "Chest", "Arms", "Legs"]
    for slot in slots:
        assert slot.worn == (slot.default, slot.default)


def test_a_place_nobody_uses_is_no_row(deck: int) -> None:
    (slot,) = _grid(deck).equipment
    assert (slot.group, slot.default) == (
        "Hands",
        CardKey("Talishar, the Lost Prince"),
    )


def test_a_swap_shows_in_its_plan_only_and_the_default_undoes_it(geared: int) -> None:
    services.set_plan_equipment(geared, pk(BRAVO_NAME), LOADOUT_HEAD, SPARE_HEAD)
    assert SPARE_HEAD in _worn(geared, BRAVO_NAME)
    assert SPARE_HEAD not in _worn(geared, DORI_NAME)
    services.set_plan_equipment(geared, pk(BRAVO_NAME), SPARE_HEAD, LOADOUT_HEAD)
    assert _worn(geared, BRAVO_NAME) == _worn(geared, DORI_NAME)
    assert hero_rules(geared, pk(BRAVO_NAME)) == []


def test_the_grid_offers_what_the_matchup_editor_offers(geared: int) -> None:
    services.set_plan_equipment(geared, pk(BRAVO_NAME), LOADOUT_HEAD, SPARE_HEAD)
    grid = _grid(geared)
    for number, column in enumerate(grid.columns):
        page = services.matchup_page(geared, column.plan)
        assert page is not None
        assert page.editor is not None
        assert [(s.group, s.worn, s.options) for s in page.editor.equipment] == [
            (s.group, s.worn[number], s.options[number]) for s in grid.equipment
        ]
    assert any(options for slot in grid.equipment for options in slot.options)


def test_the_first_of_two_equal_hands_shows_the_change(twin_blades: int) -> None:
    plan = pk(BRAVO_NAME)
    services.set_plan_equipment(twin_blades, plan, LOADOUT_BLADE_A, LOADOUT_BLADE_B)
    assert _worn(twin_blades, BRAVO_NAME) == [LOADOUT_BLADE_B, LOADOUT_BLADE_A]
    services.set_plan_equipment(twin_blades, plan, LOADOUT_BLADE_A, LOADOUT_BLADE_B)
    assert _worn(twin_blades, BRAVO_NAME) == [LOADOUT_BLADE_B, LOADOUT_BLADE_B]


def test_the_grid_resolves_nothing_again_and_shares_the_options(
    geared: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        pytest.fail("the grid resolved a plan a second time")

    asked: list[MatchupResult] = []
    real = plan_edit.options_of

    def count(
        now: MatchupResult, decklist: DeckList, cards: CardDatabase
    ) -> dict[CardKey, tuple[CardKey, ...]]:
        asked.append(now)
        return real(now, decklist, cards)

    monkeypatch.setattr(resolution, "resolve_matchup", refuse)
    monkeypatch.setattr(plan_edit, "options_of", count)
    assert len(_grid(geared).columns) == 2
    assert len(asked) == 1


def test_a_deck_without_matchups_has_no_equipment_rows(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    assert _grid(clean_deck).equipment == ()
