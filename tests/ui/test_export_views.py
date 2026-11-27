"""Tests of the pure export page builders (``ui/export_views.py``)."""

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format, Pitch
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.pdf.render import FittedPdf
from fab_sideboard_companion.pdf.settings import PdfSettings, PdfVersion, SheetField
from fab_sideboard_companion.pdf.sheet import LeftOut
from fab_sideboard_companion.ui import export_views

FULL = PdfSettings.defaults(PdfVersion.FULL)
LEFT_OUT = "Not started heroes are left out."


def test_file_name_replaces_forbidden_characters() -> None:
    name = export_views.file_name(' .a<b>c:d"e/f\\g|h?i*j\tk. ', PdfVersion.FULL)
    assert name == "a-b-c-d-e-f-g-h-i-j-k - full notes.pdf"
    assert export_views.file_name("Dori", PdfVersion.COMPACT) == (
        "Dori - compact sheet.pdf"
    )


@pytest.mark.parametrize("deck_name", ["", "  ", "..", " . . "])
def test_file_name_empty_falls_back(deck_name: str) -> None:
    assert export_views.file_name(deck_name, PdfVersion.FULL) == (
        "deck - full notes.pdf"
    )


def test_summary_base_size() -> None:
    assert export_views.summary(FittedPdf(b"", 3, 10.0), FULL) == (
        "Full notes PDF ready: 3 pages, text at 10 pt (base size)."
    )


def test_summary_shrunk() -> None:
    assert export_views.summary(FittedPdf(b"", 2, 8.75), FULL) == (
        "Full notes PDF ready: 2 pages, text at 8.75 pt "
        "(base 10 pt; shrunk to save a page)."
    )


def test_summary_one_page() -> None:
    assert "ready: 1 page, text" in export_views.summary(FittedPdf(b"", 1, 10), FULL)


def test_summary_names_version() -> None:
    compact = PdfSettings.defaults(PdfVersion.COMPACT)
    found = export_views.summary(FittedPdf(b"", 1, 9), compact)
    assert found.startswith("Compact sheet PDF ready: ")


@pytest.mark.parametrize(
    ("matchups", "attention", "text"),
    [
        (0, 0, "No matchups to print yet. Create one on the Matchups tab."),
        (1, 0, f"1 matchup prints. {LEFT_OUT}"),
        (1, 1, f"1 matchup prints (1 Needs attention). {LEFT_OUT}"),
        (4, 0, f"4 matchups print. {LEFT_OUT}"),
        (4, 1, f"4 matchups print (1 Needs attention). {LEFT_OUT}"),
    ],
)
def test_count_text_variants(matchups: int, attention: int, text: str) -> None:
    view = export_views.ExportView("Dori", matchups, attention)
    assert export_views.count_text(view) == text


def test_deck_size_label_names_both_formats() -> None:
    assert export_views.FIELD_LABELS[SheetField.DECK_SIZE] == (
        "Deck size (fat-deck or off-size matchups)"
    )


@pytest.mark.parametrize(
    ("fmt", "name"),
    [(Format.CC, "Classic Constructed"), (Format.SAGE, "Silver Age")],
)
def test_left_out_texts(fmt: Format, name: str) -> None:
    entries = (
        LeftOut("Chane", f"banned in {fmt.value}"),
        LeftOut("Lexi", f"not legal in {fmt.value}"),
    )
    view = export_views.ExportView("Dori", left_out=entries, format=fmt)
    assert export_views.left_out_heading(view) == "Left off the PDF (2)"
    assert export_views.left_out_lines(view) == (
        f"Chane: banned in {fmt.value}",
        f"Lexi: not legal in {fmt.value}",
    )
    assert export_views.left_out_caption(view) == (
        f"Matchups against a hero who is not legal or banned in {name} don't print."
    )


def test_change_setting_valid() -> None:
    changed = export_views.change_setting(FULL, "columns", 3)
    assert changed.columns == 3
    assert changed.model_dump() == FULL.model_dump() | {"columns": 3}
    assert FULL.columns == 2


def test_change_setting_min_above_base_readable() -> None:
    with pytest.raises(ValueError, match="minimum") as raised:
        export_views.change_setting(FULL, "min_font_pt", 11.0)
    assert str(raised.value) == (
        "The minimum font size (11 pt) must not be larger than the base font size "
        "(10 pt). This change was not saved."
    )


def test_change_setting_out_of_range_readable() -> None:
    with pytest.raises(ValueError, match="not valid") as raised:
        export_views.change_setting(FULL, "columns", 99)
    assert str(raised.value) == "This value is not valid. This change was not saved."


def test_change_setting_fields() -> None:
    fields = frozenset({SheetField.NOTE, SheetField.CARDS})
    assert export_views.change_setting(FULL, "fields", fields).fields == fields


def test_change_setting_unknown_name() -> None:
    with pytest.raises(ValueError, match="Unknown PDF setting 'paper'"):
        export_views.change_setting(FULL, "paper", 1)


def test_field_labels_cover_every_field() -> None:
    assert set(export_views.FIELD_LABELS) == set(SheetField)


# --- Match deck statistics (#72) ---------------------------------------------------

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
        row("slow", "slow", "custom", total=False, vanished=False),
        row("pitch:1", "red", "pitch:1", total=False, vanished=False),
        row("core", "core", "core", total=False, vanished=False),
        row(barrier, "arcane barrier", barrier, total=True, vanished=False),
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
        row = export_views.StatRow("t", "t", "t", total=total, vanished=vanished)
        return row.captions

    total = "total of the equipped loadout"
    gone = "no card in the deck has this tag now: prints"
    assert captions(total=False, vanished=False) == ()
    assert captions(total=True, vanished=False) == (total,)
    assert captions(total=False, vanished=True) == (f"{gone} 0 (0%)",)
    assert captions(total=True, vanished=True) == (total, f"{gone} 0")
