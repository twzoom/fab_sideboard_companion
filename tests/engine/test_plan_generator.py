"""Tests for the interface of the plan generators."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Format, Pitch
from fab_sideboard_companion.engine.plan_generator import (
    GeneratedPlan,
    PlanLine,
    PlanRequest,
    line_counts,
    plan_problems,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase

SINK = CardKey("Sink Below", Pitch.RED)
STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)
PARRY_BLADE = CardKey("Parry Blade")
TALISHAR = CardKey("Talishar, the Lost Prince")


@pytest.fixture
def request_(card_db: CardDatabase) -> PlanRequest:
    deck = DeckList(
        CardKey("Dorinthea Ironsong"),
        card_db,
        main={SINK: 3},
        default_loadout={TALISHAR: 1},
        side_cards={STEELBLADE: 2},
        side_equipment={PARRY_BLADE: 1},
    )
    return PlanRequest(deck, Format.CC, CardKey("Gravy Bones, Shipwrecked Looter"))


def test_a_plan_that_fits(request_: PlanRequest) -> None:
    plan = GeneratedPlan(
        (PlanLine(STEELBLADE, 2, "threats"), PlanLine(PARRY_BLADE, 1, "pace")),
        (PlanLine(SINK, 2, "threats"), PlanLine(TALISHAR, 1, "pace")),
    )
    assert plan_problems(request_, plan) == ()


def test_families_add_up_and_must_fit(request_: PlanRequest) -> None:
    lines = (PlanLine(STEELBLADE, 2, "threats"), PlanLine(STEELBLADE, 1, "answers"))
    assert line_counts(lines) == {STEELBLADE: 3}
    plan = GeneratedPlan(lines, (PlanLine(STEELBLADE, 1, "pace"),))
    assert plan_problems(request_, plan) == (
        "Glistening Steelblade (yellow) goes both in and out",
        "Glistening Steelblade (yellow): 3 in, the sideboard has 2",
        "Glistening Steelblade (yellow): 1 out, the default deck has 0",
    )


def test_a_line_needs_copies_and_a_family() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        PlanLine(SINK, 0, "threats")
    with pytest.raises(ValueError, match="family"):
        PlanLine(SINK, 1, " ")
