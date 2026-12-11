"""Tests of the plan editor services: swaps, archiving, hero picks and the editor view."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.changes.matchup_assign import AssignError
from fab_sideboard_companion.changes.matchup_lifecycle import NotSuggestedError
from fab_sideboard_companion.changes.plan_edit import PlanEditError
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format, TurnOrder
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.targets import name_target
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.db import get_session
from tests.factories import (
    FILLERS,
    LOADOUT_CHEST,
    LOADOUT_HEAD,
    SIDE_FILLERS,
    SPARE_HEAD,
)
from tests.services.services_helpers import (
    BRAVO_NAME,
    DORI_NAME,
    KANO_NAME,
    _banned,
    _sage_deck,
    _tab,
    pk,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.services.views import matchup_views

UNCLEAR = CardKey(name_target("Aggro").name)


def _editor(deck_id: int, plan: PlanKey) -> matchup_views.PlanEditorView:
    page = services.matchup_page(deck_id, plan)
    assert page is not None
    assert page.editor is not None
    return page.editor


def _copies(deck_id: int, plan: PlanKey, key: CardKey) -> int:
    lines = _editor(deck_id, plan)
    (line,) = (x for x in (*lines.main, *lines.sideboard) if x.key == key)
    return line.now


def _unclear(library: services.core.Library, deck_id: int) -> PlanKey:
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, deck_id)
        matchup = Matchup(hero=UNCLEAR, note="Keep", turn_order=TurnOrder.FIRST)
        plans.create_matchup(session, deck, matchup)
        session.commit()
    return PlanKey(UNCLEAR)


# --- Swaps ---------------------------------------------------------------------


def test_set_plan_copies_edits_the_plan_only(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    services.create_matchup(clean_deck, DORI_NAME)
    services.set_plan_copies(clean_deck, pk(BRAVO_NAME), FILLERS[0], 1)
    assert _copies(clean_deck, pk(BRAVO_NAME), FILLERS[0]) == 1
    assert _copies(clean_deck, pk(DORI_NAME), FILLERS[0]) == 3
    services.set_plan_copies(clean_deck, pk(BRAVO_NAME), SIDE_FILLERS[0], 1)
    assert _copies(clean_deck, pk(BRAVO_NAME), SIDE_FILLERS[0]) == 1


def test_set_plan_copies_refusal_writes_nothing(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    with pytest.raises(PlanEditError, match="only"):
        services.set_plan_copies(clean_deck, pk(BRAVO_NAME), FILLERS[0], 9)
    assert _copies(clean_deck, pk(BRAVO_NAME), FILLERS[0]) == 3
    assert services.matchup_rules(clean_deck, pk(BRAVO_NAME)).hero_rules == ()


def test_set_plan_copies_missing_plan_is_not_found(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    with pytest.raises(plans.MatchupNotFoundError):
        services.set_plan_copies(clean_deck, pk(BRAVO_NAME), FILLERS[0], 1)


def test_set_plan_equipment(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    services.set_plan_equipment(clean_deck, pk(BRAVO_NAME), LOADOUT_HEAD, SPARE_HEAD)
    worn = {slot.worn for slot in _editor(clean_deck, pk(BRAVO_NAME)).equipment}
    assert SPARE_HEAD in worn
    assert LOADOUT_HEAD not in worn


def test_set_plan_equipment_refusal_and_missing_plan(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    with pytest.raises(plans.MatchupNotFoundError):
        services.set_plan_equipment(
            clean_deck, pk(BRAVO_NAME), LOADOUT_HEAD, SPARE_HEAD
        )
    services.create_matchup(clean_deck, BRAVO_NAME)
    with pytest.raises(PlanEditError, match="same slot"):
        services.set_plan_equipment(
            clean_deck, pk(BRAVO_NAME), LOADOUT_HEAD, LOADOUT_CHEST
        )


# --- Archiving -----------------------------------------------------------------


def test_archive_suggested_archives_every_plan_and_leaves_no_notice(
    monkeypatch: pytest.MonkeyPatch,
    clean_library: services.core.Library,
    clean_deck: int,
) -> None:
    services.create_matchup(clean_deck, DORI_NAME)
    services.create_matchup(clean_deck, BRAVO_NAME)
    _banned(monkeypatch, clean_library, DORI_NAME, Format.CC)
    (offer,) = _tab(clean_deck).archive_suggestions
    assert (offer.hero, offer.plans) == (DORI_NAME, 1)
    assert offer.reason
    assert services.archive_suggested(clean_deck, [DORI_NAME]) == [DORI_NAME]
    tab = _tab(clean_deck)
    assert [row.plan for row in tab.rows] == [pk(BRAVO_NAME)]
    assert tab.archive_suggestions == ()
    assert tab.archive_notices == ()


def test_archive_suggested_refuses_a_hero_not_suggested(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    with pytest.raises(NotSuggestedError):
        services.archive_suggested(clean_deck, [BRAVO_NAME])
    assert [row.plan for row in _tab(clean_deck).rows] == [pk(BRAVO_NAME)]


# --- Picking a hero ------------------------------------------------------------


def test_assign_hero_keeps_what_was_written(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    unclear = _unclear(clean_library, clean_deck)
    before = services.matchup_page(clean_deck, unclear)
    assert before is not None
    assert before.without_hero
    (row,) = _tab(clean_deck).rows
    assert row.without_hero
    new = services.assign_hero(clean_deck, unclear, BRAVO_NAME)
    assert new == pk(BRAVO_NAME)
    page = services.matchup_page(clean_deck, new)
    assert page is not None
    assert (page.note, page.turn_order) == ("Keep", TurnOrder.FIRST)
    assert not page.without_hero
    assert page.heroes_to_pick == ()
    with pytest.raises(plans.MatchupNotFoundError):
        services.matchup_page(clean_deck, unclear)


@pytest.mark.parametrize("hero", ["Nobody", "Aggro"])
def test_assign_hero_refuses_a_non_hero(
    clean_library: services.core.Library, clean_deck: int, hero: str
) -> None:
    unclear = _unclear(clean_library, clean_deck)
    with pytest.raises(AssignError):
        services.assign_hero(clean_deck, unclear, hero)
    assert services.matchup_page(clean_deck, unclear) is not None


def test_assign_hero_refuses_a_hero_with_a_plain_plan(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    unclear = _unclear(clean_library, clean_deck)
    with pytest.raises(AssignError):
        services.assign_hero(clean_deck, unclear, BRAVO_NAME)


def test_heroes_to_pick_are_the_heroes_without_a_matchup(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    unclear = _unclear(clean_library, clean_deck)
    page = services.matchup_page(clean_deck, unclear)
    assert page is not None
    names = {entry.hero for entry in page.heroes_to_pick}
    assert BRAVO_NAME not in names
    assert DORI_NAME in names
    assert names == {e.hero for e in _tab(clean_deck).not_started}
    plain = services.matchup_page(clean_deck, pk(BRAVO_NAME))
    assert plain is not None
    assert plain.heroes_to_pick == ()


# --- The editor view -----------------------------------------------------------


def test_editor_counts_and_order(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    plan = pk(BRAVO_NAME)
    services.set_plan_copies(clean_deck, plan, FILLERS[5], 1)
    editor = _editor(clean_deck, plan)
    assert set(SIDE_FILLERS) <= {line.key for line in editor.sideboard}
    first = editor.main[0]
    assert (first.key, first.main, first.now, first.start) == (FILLERS[5], 3, 1, 3)
    assert first.changed
    assert not any(line.changed for line in editor.main[1:])
    assert all(line.min_now == 0 for line in editor.main)
    assert all(line.main == 0 and line.side >= 1 for line in editor.sideboard)


def test_editor_core_card_may_not_go_below_main(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    services.set_core(clean_deck, FILLERS[0], locked=True)
    services.create_matchup(clean_deck, BRAVO_NAME)
    (line,) = (
        x for x in _editor(clean_deck, pk(BRAVO_NAME)).main if x.key == FILLERS[0]
    )
    assert line.min_now == line.main == 3


def test_editor_equipment_options_are_accepted(
    clean_library: services.core.Library, clean_deck: int
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    plan = pk(BRAVO_NAME)
    slots = {slot.worn: slot for slot in _editor(clean_deck, plan).equipment}
    assert SPARE_HEAD in slots[LOADOUT_HEAD].options
    assert LOADOUT_CHEST not in slots[LOADOUT_HEAD].options
    assert slots[LOADOUT_CHEST].options == ()
    for slot in slots.values():
        for option in slot.options:
            services.set_plan_equipment(clean_deck, plan, slot.worn, option)
            services.set_plan_equipment(clean_deck, plan, option, slot.worn)


def test_deck_target_cc(clean_library: services.core.Library, clean_deck: int) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    assert _tab(clean_deck).deck_target == 60
    page = services.matchup_page(clean_deck, pk(BRAVO_NAME))
    assert page is not None
    assert page.deck_target == 60


def test_deck_target_sage(sage_library: services.core.Library) -> None:
    deck_id = _sage_deck(sage_library)
    services.create_matchup(deck_id, KANO_NAME)
    assert _tab(deck_id).deck_target == 40
    page = services.matchup_page(deck_id, pk(KANO_NAME))
    assert page is not None
    assert page.deck_target == 40
