"""Tests of the pure export page builders (``services/views/export_views.py``)."""

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.tag_formula import TagFormula
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.services.views import export_views


def test_file_name_replaces_forbidden_characters() -> None:
    name = export_views.file_name(' .a<b>c:d"e/f\\g|h?i*j\tk. ')
    assert name == "a-b-c-d-e-f-g-h-i-j-k - matchup notes.pdf"
    assert export_views.file_name("Dori") == "Dori - matchup notes.pdf"


@pytest.mark.parametrize("deck_name", ["", "  ", "..", " . . "])
def test_file_name_empty_falls_back(deck_name: str) -> None:
    assert export_views.file_name(deck_name) == "deck - matchup notes.pdf"


# --- Match deck statistics ---------------------------------------------------------

SINK = CardKey("Sink Below", Pitch.RED)
STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)
GONE = CardKey("Blood on Her Hands", Pitch.YELLOW)


def stat_tags() -> DeckTags:
    """Return synced tags of two deck cards and a role tag on a card that left."""
    tags = (
        DeckTags()
        .lock(SINK)
        .add_role_tag(SINK, "slow")
        .add_role_tag(STEELBLADE, "Anti Aggro")
        .add_role_tag(GONE, "gone")
    )
    return tags.sync_rankings(
        {
            SINK: frozenset(
                {"pitch:1", "kw:arcane-barrier", "kw:arcane-barrier-1", "kw:ward-x"}
            ),
            STEELBLADE: frozenset({"pitch:2", "kw:spellvoid-x", "cost:1"}),
        }
    )


def test_stats_view_rows_in_saved_order() -> None:
    picked = ("slow", "pitch:1", "core", "kw:arcane-barrier")
    rows = export_views.stats_view(picked, stat_tags()).rows
    row = export_views.StatRow
    barrier = "kw:arcane-barrier"
    assert rows == (
        row("slow", "slow", total=False, vanished=False),
        row("pitch:1", "red", total=False, vanished=False),
        row("core", "core", total=False, vanished=False),
        row(barrier, "arcane barrier", total=True, vanished=False),
    )


def test_stats_view_marks_vanished_tag() -> None:
    picked = ("cost:3", "kw:spellvoid", "gone", "pitch:1")
    rows = export_views.stats_view(picked, stat_tags()).rows
    assert [row.vanished for row in rows] == [True, True, True, False]


def test_stats_view_options_exclude_picked_and_follow_ranking_order() -> None:
    view = export_views.stats_view(("pitch:1", "slow"), stat_tags())
    assert [option.tag for option in view.options] == [
        "core",
        "Anti Aggro",
        "gone",
        "pitch:2",
        "cost:1",
        "kw:arcane-barrier",
        "kw:ward-x",
    ]


def test_stats_view_offers_core_and_role_tags() -> None:
    view = export_views.stats_view((), stat_tags())
    texts = {option.tag: option.text for option in view.options}
    assert texts["core"] == "core · 1 card"
    assert texts["Anti Aggro"] == "Anti Aggro · custom · 1 card"
    assert texts["gone"] == "gone · custom · 0 cards"
    assert texts["pitch:1"] == "red (pitch:1) · 1 card"


def test_stats_view_offers_combined_tags() -> None:
    tags = (
        stat_tags()
        .set_combined("Red", TagFormula(op="all", parts=("pitch:1",)))
        .set_combined("none", TagFormula(op="all", parts=("pitch:3",)))
        .sync_rankings({SINK: frozenset({"pitch:1"})})
    )
    view = export_views.stats_view((), tags)
    texts = {option.tag: option.text for option in view.options}
    assert texts["Red"] == "Red · combined · 1 card"
    assert texts["none"] == "none · combined · 0 cards"


def test_stats_view_offers_totals_without_numbered_forms() -> None:
    view = export_views.stats_view((), stat_tags())
    texts = {option.tag: option.text for option in view.options}
    assert texts["kw:arcane-barrier"] == (
        "arcane barrier (kw:arcane-barrier) · loadout total"
    )
    assert "kw:arcane-barrier-1" not in texts
    assert "kw:spellvoid-x" not in texts
    assert texts["kw:ward-x"] == "ward X (kw:ward-x) · 1 card"


def test_stat_row_captions() -> None:
    def captions(*, total: bool, vanished: bool) -> tuple[str, ...]:
        row = export_views.StatRow("t", "t", total=total, vanished=vanished)
        return row.captions

    total = "total of the equipped loadout"
    gone = "no card in the deck has this tag now: prints"
    assert captions(total=False, vanished=False) == ()
    assert captions(total=True, vanished=False) == (total,)
    assert captions(total=False, vanished=True) == (f"{gone} 0 (0%)",)
    assert captions(total=True, vanished=True) == (total, f"{gone} 0")
