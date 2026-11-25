"""Tests for the sheet view model (``pdf/sheet.py``)."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import (
    Format,
    MatchupStatus,
    Pitch,
    TurnOrder,
)
from fab_sideboard_companion.domain.icons import icon_for
from fab_sideboard_companion.domain.loadout import Loadout
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.engine.config import Configuration
from fab_sideboard_companion.engine.matchup import ResolvedMatchup
from fab_sideboard_companion.pdf.settings import PdfVersion
from fab_sideboard_companion.pdf.sheet import MatchupSheet, SheetLine, build_sheets
from fab_sideboard_companion.store.resolution import MatchupResult
from tests.factories import (
    FILLERS,
    LOADOUT_HEAD,
    SIDE_FILLERS,
    SPARE_HEAD,
    clean_card_db,
    make_card,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

HERO = CardKey("Bravo, Star of the Show")
RED_A, RED_B = FILLERS[:2]
RED_SIDE = SIDE_FILLERS[0]
ANOTHOS = CardKey("Anothos")
TEKLO_HEAD = CardKey("Teklo Base Head")
EVO = CardKey("Evo Battery Pack", Pitch.YELLOW)


@pytest.fixture
def cards(card_db: CardDatabase) -> CardDatabase:
    return clean_card_db(card_db)


def deck(
    counts: Mapping[CardKey, int], loadout: Loadout | None = None
) -> Configuration:
    return Configuration(counts, loadout or Loadout())


def result(
    matchup: Matchup | None = None,
    *,
    start: Configuration | None = None,
    now: Configuration | None = None,
    status: MatchupStatus = MatchupStatus.READY,
) -> MatchupResult:
    """Build a result by hand (the engine is not involved)."""
    start = start or deck({})
    return MatchupResult(
        matchup or Matchup(hero=HERO),
        ResolvedMatchup(now or start, ()),
        (),
        status,
        start,
    )


def sheet(
    found: MatchupResult, cards: CardDatabase, default: TurnOrder = TurnOrder.FIRST
) -> MatchupSheet:
    (only,) = build_sheets([found], fmt=Format.CC, deck_default=default, cards=cards)
    return only


def test_sheet_sorting_and_exclusion() -> None:
    heroes = [
        make_card(name, Pitch.WHITE, types=frozenset({"hero"}), **extra)
        for name, extra in (
            ("Zed", {}),
            ("alpha", {}),
            ("Beta", {}),
            ("Illegal", {"legality": {Format.CC: False}}),
            ("Banned", {"banned": {Format.CC: True}}),
        )
    ]
    db = CardDatabase({card.key: card for card in heroes})
    sheets = build_sheets(
        [result(Matchup(hero=card.key)) for card in heroes],
        fmt=Format.CC,
        deck_default=TurnOrder.FIRST,
        cards=db,
    )
    assert [found.hero for found in sheets] == ["alpha", "Beta", "Zed"]


def test_sheet_changes_and_equipment(cards: CardDatabase) -> None:
    start = deck({RED_A: 3, RED_B: 3}, Loadout(head=LOADOUT_HEAD))
    now = deck({RED_A: 1, RED_B: 3, RED_SIDE: 2}, Loadout(head=SPARE_HEAD))
    found = sheet(result(start=start, now=now), cards)
    assert found.cards_in == (SheetLine(2, RED_SIDE, ""),)
    assert found.cards_out == (SheetLine(2, RED_A, ""),)
    assert found.equipment_in == (SheetLine(1, SPARE_HEAD, "head"),)
    assert found.equipment_out == (SheetLine(1, LOADOUT_HEAD, "head"),)
    assert found.has_changes
    assert not sheet(result(start=start), cards).has_changes


def test_sheet_icons(cards: CardDatabase) -> None:
    now = deck({EVO: 2, RED_A: 1}, Loadout(head=TEKLO_HEAD, hands=(ANOTHOS, ANOTHOS)))
    assert cards.get(EVO).is_deck_equipment
    found = sheet(result(now=now, start=deck({})), cards)
    assert found.equipment_in == (
        SheetLine(2, ANOTHOS, "hammer"),
        SheetLine(1, TEKLO_HEAD, "head"),
    )
    evo_icon = icon_for(cards.get(EVO))
    assert evo_icon
    assert found.cards_in == (SheetLine(2, EVO, evo_icon), SheetLine(1, RED_A, ""))


def test_sheet_turn_order_uses_deck_default(cards: CardDatabase) -> None:
    unset = sheet(result(), cards, TurnOrder.SECOND)
    assert unset.turn_order is TurnOrder.SECOND
    own = result(Matchup(hero=HERO, turn_order=TurnOrder.FIRST))
    assert sheet(own, cards, TurnOrder.SECOND).turn_order is TurnOrder.FIRST


@pytest.mark.parametrize(
    ("count", "fat", "shown"),
    [(60, False, None), (61, False, 61), (60, True, 60)],
)
def test_sheet_deck_size_only_for_fat_deck(
    cards: CardDatabase, count: int, shown: int | None, *, fat: bool
) -> None:
    found = result(Matchup(hero=HERO, fat_deck=fat), start=deck({RED_A: count}))
    assert sheet(found, cards).deck_size == shown


def test_sheet_marks_needs_attention(cards: CardDatabase) -> None:
    assert not sheet(result(), cards).needs_attention
    flagged = result(status=MatchupStatus.NEEDS_ATTENTION)
    assert sheet(flagged, cards).needs_attention


@pytest.mark.parametrize(
    ("short", "full", "printed_full", "printed_compact"),
    [
        ("short", "full\nlines", "full\nlines", "short"),
        ("short", "", "short", "short"),
        ("short", "  \n ", "short", "short"),
        ("  ", "full", "full", ""),
        ("", "", "", ""),
    ],
)
def test_note_full_falls_back_to_short(
    cards: CardDatabase,
    short: str,
    full: str,
    printed_full: str,
    printed_compact: str,
) -> None:
    found = sheet(result(Matchup(hero=HERO, short_note=short, full_note=full)), cards)
    assert (found.short_note, found.full_note) == (short, full)
    assert found.note(PdfVersion.FULL) == printed_full
    assert found.note(PdfVersion.COMPACT) == printed_compact
