"""Tests of the schemas: how the service views are sent."""

import dataclasses
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.api import matchup_schemas as ms
from fab_sideboard_companion.api import schemas
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.flags import Flag
from fab_sideboard_companion.services.startup import AppStatus, StartupProblem
from fab_sideboard_companion.services.views import matchup_views as mv
from fab_sideboard_companion.services.views.models import (
    DeckSummary,
    DeckView,
    Metric,
    ZoneLine,
    ZoneList,
)

if TYPE_CHECKING:
    from pydantic import BaseModel


def test_card_counts_are_a_sorted_list() -> None:
    counts = {
        CardKey("Sink Below", Pitch.RED): 3,
        CardKey("Anothos"): 1,
        CardKey("Sink Below", Pitch.YELLOW): 2,
    }
    sent = [row.model_dump(mode="json") for row in schemas.card_counts(counts)]
    assert sent == [
        {"card": {"name": "Anothos", "pitch": 0}, "count": 1},
        {"card": {"name": "Sink Below", "pitch": 1}, "count": 3},
        {"card": {"name": "Sink Below", "pitch": 2}, "count": 2},
    ]


def test_pitch_zero_is_sent() -> None:
    line = ZoneLine(1, CardKey("Talishar, the Lost Prince"), "weapon")
    sent = schemas.ZoneLineOut.model_validate(line).model_dump(mode="json")
    assert sent == {
        "count": 1,
        "key": {"name": "Talishar, the Lost Prince", "pitch": 0},
        "icon": "weapon",
    }


@pytest.mark.parametrize(
    ("view", "schema"),
    [
        (DeckSummary, schemas.DeckSummaryOut),
        (DeckView, schemas.DeckOut),
        (Metric, schemas.MetricOut),
        (Flag, schemas.FlagOut),
        (ZoneLine, schemas.ZoneLineOut),
        (ZoneList, schemas.ZoneOut),
        (AppStatus, schemas.StatusOut),
        (StartupProblem, schemas.ProblemOut),
        (mv.MatchupRowView, ms.MatchupRowOut),
        (mv.MatchupsTabView, ms.MatchupsOut),
        (mv.MatchupPageView, ms.MatchupOut),
        (mv.ResultView, ms.ResultOut),
        (mv.LoadoutRow, ms.LoadoutRowOut),
        (mv.FlagView, ms.FlagViewOut),
        (mv.FlagsView, ms.FlagsOut),
        (mv.TargetPage, ms.TargetPageOut),
        (mv.PlanEditorView, ms.EditorOut),
        (mv.EquipSlot, ms.EquipSlotOut),
        (mv.ArchiveSuggestionRow, ms.ArchiveSuggestionOut),
        (mv.HeroEntry, ms.HeroOut),
        (mv.UnreleasedHero, ms.UnreleasedOut),
        (mv.CoveredHero, ms.CoveredHeroOut),
        (mv.ArchivedRow, ms.ArchivedRowOut),
        (mv.CoveredLine, ms.CoveredLineOut),
    ],
)
def test_schemas_have_every_view_field(view: type, schema: type[BaseModel]) -> None:
    """A field added to a view is not forgotten in its schema."""
    assert [f.name for f in dataclasses.fields(view)] == list(schema.model_fields)
    assert all(field.is_required() for field in schema.model_fields.values())
