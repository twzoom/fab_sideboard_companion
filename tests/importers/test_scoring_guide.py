"""Tests for the typed guides of a scoring set."""

import datetime as dt
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format, TurnOrder
from fab_sideboard_companion.importers.scoring.folder import add_deck, load_set
from fab_sideboard_companion.importers.scoring.guide import read_guide
from fab_sideboard_companion.importers.scoring.reading import ScoringImportError
from fab_sideboard_companion.importers.scoring.schema import (
    SourceKind,
    SplitKind,
    counts_of,
)
from tests.importers.scoring_helpers import (
    DORINTHEA,
    GRAVY,
    PARRY_BLADE,
    SINK,
    STEELBLADE,
    TALISHAR,
)

if TYPE_CHECKING:
    from pathlib import Path

    from fab_sideboard_companion.cards.database import CardDatabase

GUIDE = """Hero: Dorinthea Ironsong
Format: Classic Constructed
Updated: 2026-01-05

Main
3x Sink Below (red)
1x Talishar, the Lost Prince

Sideboard
2x glistening steelblade (Yellow)
1x Parry Blade

vs Gravy Bones, Shipwrecked Looter
Go second
+2x Glistening Steelblade (yellow)
+1x Parry Blade
-1x Sink Below (red)
-1x Talishar, the Lost Prince

VS Aggro
"""


def test_read_guide(scoring_db: CardDatabase, tmp_path: Path) -> None:
    read = read_guide(scoring_db, GUIDE)
    assert (read.hero, read.format) == (DORINTHEA, Format.CC)
    assert read.updated == dt.date(2026, 1, 5)
    assert read.deck.split.kind is SplitKind.STATED
    gravy, aggro = read.deck.matchups
    assert (gravy.opponent, gravy.turn_order) == (GRAVY, TurnOrder.SECOND)
    assert gravy.deck_size == 4  # equipment doesn't count
    assert counts_of(gravy.cards_in) == {STEELBLADE: 2, PARRY_BLADE: 1}
    assert counts_of(gravy.cards_out) == {SINK: 1, TALISHAR: 1}
    assert (aggro.opponent, aggro.deck_size) == (CardKey("@tag:aggro"), 3)
    assert aggro.turn_order is None
    assert read.notes == (
        "line 13: this plan has 4 cards, not legal in CC",
        "line 20: this plan has 3 cards, not legal in CC",
    )

    add_deck(scoring_db, read, SourceKind.GUIDE, folder=tmp_path)
    loaded = load_set(scoring_db, tmp_path)
    assert not loaded.problems
    assert loaded.decks[0].deck == read.deck
    assert loaded.decks[0].decklist.main == {SINK: 3}
    assert loaded.decks[0].decklist.side_equipment == {PARRY_BLADE: 1}


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ("Hero: Dorinthea Ironsong\n", "\n", "the Hero: line is missing"),
        ("Dorinthea Ironsong", "Sticky Fingers", "line 1: 'Sticky Fingers' is not a h"),
        ("Dorinthea Ironsong", "", "line 1: Hero: is empty"),
        ("Classic Constructed", "Blitz", "line 2: 'Blitz' is not a format"),
        ("2026-01-05", "January", "line 3: 'January' is not a date"),
        ("\nMain", "Format: CC\nMain", "line 4: Format: is repeated"),
        ("3x Sink", "0x Sink", "line 6: Sink Below (red) needs a count"),
        ("3x Sink", "three Sink", "line 6: can't read 'three Sink Below (red)'"),
        ("1x Parry", "Sideboard\n1x Parry", "line 11: 'Sideboard' is repeated"),
        ("1x Parry", "+1x Parry", "line 11: a '+' or '-' line belongs in"),
        ("1x Parry Blade", "1x Parry Blad", "line 11: "),
        ("vs Gravy Bones, Shipwrecked Looter", "vs Jane", "line 13: 'Jane' is no one"),
        ("+2x", "+3x", "line 15: 3x Glistening Steelblade (yellow), but the sideboar"),
        ("-1x Sink", "-4x Sink", "line 17: 4x Sink Below (red), but the main deck ha"),
        ("VS Aggro\n", "VS Aggro\nBy Jane Doe\n", "line 21: can't read"),
        ("Go second", "Go second\nGo first", "line 15: a second turn order line"),
        ("Shipwrecked Looter", "Shipwrecked Looter 1st", "line 14: the turn order"),
        ("VS Aggro\n", "VS Aggro\n-3x Sink Below (red)", "line 20: this plan has no"),
    ],
)
def test_guide_errors(
    scoring_db: CardDatabase, old: str, new: str, problem: str
) -> None:
    text = GUIDE.replace(old, new, 1)
    with pytest.raises(ScoringImportError) as raised:
        read_guide(scoring_db, text)
    assert any(found.startswith(problem) for found in raised.value.problems)


def test_all_guide_errors_come_at_once(scoring_db: CardDatabase) -> None:
    text = GUIDE.replace("+2x", "+3x").replace("VS Aggro", "VS Jane")
    text += "+1x Sink Below (red)\n-1x Sink Below (red)\n-1x Sink Below (red)\n"
    with pytest.raises(ScoringImportError) as raised:
        read_guide(scoring_db, text)
    lines = [found.partition(":")[0] for found in raised.value.problems]
    assert lines == ["line 15", "line 20", "line 21", "line 22", "line 23"]
    with pytest.raises(ScoringImportError) as raised:
        read_guide(scoring_db, "")
    assert len(raised.value.problems) == 5
