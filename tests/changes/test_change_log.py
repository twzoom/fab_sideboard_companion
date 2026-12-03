"""Tests for the stored change log entries."""

from fab_sideboard_companion.changes.change_log import MatchupEntry
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.matchup import PlanKey


def test_old_entry_loads() -> None:
    """An entry stored before variants (#41) names the plain matchup."""
    hero = CardKey("Kano")
    stored = MatchupEntry(hero=hero, causes=()).model_dump_json(
        exclude={"kind", "variant_name"}
    )
    assert "variant_name" not in stored
    assert MatchupEntry.model_validate_json(stored).plan == PlanKey(hero)
