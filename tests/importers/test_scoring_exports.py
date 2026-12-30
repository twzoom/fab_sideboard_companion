"""Tests for reading registration pdfs into a scoring set."""

import datetime as dt
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import importers
from fab_sideboard_companion.domain.enums import Format, TurnOrder
from fab_sideboard_companion.importers.fabrary.pdf import (
    ChangeAction,
    FabraryMatchup,
    FabraryPdfExport,
    MatchupChange,
    PdfCardLine,
    PdfTurnOrder,
    SheetColumn,
)
from fab_sideboard_companion.importers.fabrary.text import parse_text_export
from fab_sideboard_companion.importers.scoring.exports import read_exports
from fab_sideboard_companion.importers.scoring.folder import add_deck, load_set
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
    from collections import Counter
    from pathlib import Path

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.importers import ParsedExports

LINK = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
UPDATED = dt.date(2026, 1, 5)
TEXT = f"""Name: Secret deck
Hero: Dorinthea Ironsong
Format: Classic Constructed

Arena cards
1x Talishar, the Lost Prince
1x Parry Blade

Deck cards
4x Sink Below (red)
2x Glistening Steelblade (yellow)

See the full deck @ https://fabrary.net/decks/{LINK}
"""
SWAP = {STEELBLADE: 2, SINK: -2}


def _matchup(
    name: str, size: int, deltas: dict[CardKey, int], **fields: object
) -> FabraryMatchup:
    changes = tuple(
        MatchupChange(
            key=key,
            count=abs(delta),
            action=ChangeAction.ADD if delta > 0 else ChangeAction.REMOVE,
        )
        for key, delta in deltas.items()
    )
    values = {
        "name": name,
        "turn_order": PdfTurnOrder.NO_PREFERENCE,
        "deck_size": size,
        "changes": changes,
        "note": "",
    }
    return FabraryMatchup.model_validate(values | fields)


def _parsed(*matchups: FabraryMatchup) -> ParsedExports:
    """Build parsed exports of the deck in ``TEXT``: 4 cards main, 2 sideboard."""
    lines = (
        (TALISHAR, 1, SheetColumn.EQUIPMENT),
        (PARRY_BLADE, 1, SheetColumn.EQUIPMENT),
        (SINK, 4, SheetColumn.WHITE_OR_RED),
        (STEELBLADE, 2, SheetColumn.YELLOW),
    )
    pdf = FabraryPdfExport(
        hero=DORINTHEA.name,
        lines=tuple(
            PdfCardLine(name=key.name, count=n, column=column, page=1, line=row)
            for row, (key, n, column) in enumerate(lines, 1)
        ),
        matchups=matchups,
    )
    return importers.ParsedExports(
        text=parse_text_export(TEXT),
        pdf=pdf,
        hero=DORINTHEA.name,
        deck_link=LINK,
        hero_key=DORINTHEA,
        format=Format.CC,
        format_options=(),
        pdf_deck_name="Secret deck",
    )


def test_read_exports(scoring_db: CardDatabase) -> None:
    swap = SWAP | {PARRY_BLADE: 1, TALISHAR: -1}
    parsed = _parsed(
        _matchup("Gravy", 4, swap, turn_order=PdfTurnOrder.FIRST),
        _matchup("Gravy 2nd", 4, {}, turn_order=PdfTurnOrder.FIRST),
        _matchup("Kano", 5, {STEELBLADE: 1}),
    )
    read = read_exports(scoring_db, parsed, updated=UPDATED)
    assert (read.hero, read.format, read.updated) == (DORINTHEA, Format.CC, UPDATED)
    deck = read.deck
    assert deck.split.kind is SplitKind.EXACT
    assert counts_of(deck.main) == {SINK: 4}
    assert counts_of(deck.default_loadout) == {TALISHAR: 1}
    assert counts_of(deck.side_cards) == {STEELBLADE: 2}
    assert counts_of(deck.side_equipment) == {PARRY_BLADE: 1}
    first, second, kano = deck.matchups
    assert first.opponent == second.opponent == GRAVY
    assert counts_of(first.cards_in) == {STEELBLADE: 2, PARRY_BLADE: 1}
    assert counts_of(first.cards_out) == {SINK: 2, TALISHAR: 1}
    orders = (first.turn_order, second.turn_order, kano.turn_order)
    assert orders == (TurnOrder.FIRST, TurnOrder.SECOND, None)


@pytest.mark.parametrize(
    ("others", "kind", "extra"),
    [
        ([_matchup("Jane Doe", 4, {})], SplitKind.EXACT, None),
        ([_matchup("Jane Doe", 3, {})], SplitKind.INFERRED, None),
        ([_matchup("Kano", 4, {}, warnings=("lost",))], SplitKind.INFERRED, None),
    ],
    ids=["all fit", "an unread matchup differs", "a lost line"],
)
def test_split_kinds(
    scoring_db: CardDatabase,
    others: list[FabraryMatchup],
    kind: SplitKind,
    extra: int | None,
) -> None:
    parsed = _parsed(_matchup("Gravy", 4, SWAP), *others)
    split = read_exports(scoring_db, parsed, updated=UPDATED).deck.split
    assert (split.kind, split.extra_main) == (kind, extra)


@pytest.mark.parametrize(("size", "extra"), [(3, 1), (5, None)])
def test_split_with_one_surplus(
    scoring_db: CardDatabase, size: int, extra: int | None
) -> None:
    parsed = _parsed(_matchup("Gravy", size, SWAP), _matchup("Kano", size, {}))
    split = read_exports(scoring_db, parsed, updated=UPDATED).deck.split
    assert (split.kind, split.extra_main) == (SplitKind.INFERRED, extra)


@pytest.mark.parametrize(
    ("moves", "unknown"),
    [
        ({}, {PARRY_BLADE: 1, TALISHAR: 1}),
        ({TALISHAR: -1}, {PARRY_BLADE: 1}),
        ({PARRY_BLADE: 1}, {}),
    ],
    ids=["nothing moves", "one goes out", "one comes in"],
)
def test_unknown_equipment(
    scoring_db: CardDatabase, moves: dict[CardKey, int], unknown: dict[CardKey, int]
) -> None:
    parsed = _parsed(_matchup("Gravy", 4, SWAP | moves))
    deck = read_exports(scoring_db, parsed, updated=UPDATED).deck
    assert counts_of(deck.unknown_equipment) == unknown


def test_nothing_personal_is_stored(scoring_db: CardDatabase, tmp_path: Path) -> None:
    parsed = _parsed(
        _matchup("Gravy: Jane Doe", 4, SWAP, note="Jane Doe blocks a lot"),
        _matchup("Jane Doe", 4, {}),
    )
    read = read_exports(scoring_db, parsed, updated=UPDATED)
    assert read.notes == ("matchup 'Jane Doe': no clear opponent; left out",)
    add_deck(scoring_db, read, SourceKind.PDF, folder=tmp_path)
    stored = "".join(file.read_text(encoding="utf-8") for file in tmp_path.iterdir())
    assert "Gravy Bones" in stored
    for private in ("Jane", "blocks", "Secret", LINK, "fabrary"):
        assert private not in stored


def test_exports_that_cannot_be_read(scoring_db: CardDatabase) -> None:
    text_only = importers.parse_exports(scoring_db, text=TEXT)
    with pytest.raises(ScoringImportError, match="registration pdf is needed"):
        read_exports(scoring_db, text_only, updated=UPDATED)
    for parsed in (_parsed(), _parsed(_matchup("Jane Doe", 4, {}))):
        with pytest.raises(ScoringImportError, match="No matchup of the pdf") as raised:
            read_exports(scoring_db, parsed, updated=UPDATED)
        assert "Jane" not in str(raised.value)
    assert "Jane" in raised.value.notes[0]


@pytest.mark.slow
def test_fixture_exports(
    pdf_card_db: CardDatabase,
    fabrary_dir: Path,
    deck1_split_counts: tuple[Counter[CardKey], Counter[CardKey]],
    tmp_path: Path,
) -> None:
    def add(name: str) -> tuple[str, ...]:
        parsed = importers.parse_exports(pdf_card_db, pdf=fabrary_dir / name)
        if parsed.format is None:
            with pytest.raises(ScoringImportError, match="format open"):
                read_exports(pdf_card_db, parsed, updated=UPDATED)
        fmt = parsed.format or Format.CC
        read = read_exports(pdf_card_db, parsed, updated=UPDATED, fmt=fmt)
        add_deck(pdf_card_db, read, SourceKind.OWN, folder=tmp_path)
        return read.notes

    add("deck1.pdf")
    add("cases/gravy_standard_text.pdf")
    assert any("Wax On" in note for note in add("sage.pdf"))

    loaded = load_set(pdf_card_db, tmp_path)
    assert not loaded.problems
    exact, extra, sage = loaded.decks
    assert exact.deck.split.kind is SplitKind.EXACT
    assert exact.decklist.sideboard == +deck1_split_counts[1]
    assert extra.deck.split.kind is SplitKind.INFERRED
    assert extra.deck.split.extra_main == 3
    assert sage.entry.format is Format.SAGE
    assert sage.deck.matchups
