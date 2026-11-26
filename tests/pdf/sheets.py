"""Hand-built matchup sheets for the rendering tests (no card data needed)."""

import datetime as dt
from dataclasses import replace

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch, TurnOrder
from fab_sideboard_companion.pdf.render import PrintInfo
from fab_sideboard_companion.pdf.sheet import MatchupSheet, SheetLine

INFO = PrintInfo("Test Deck", "Test Hero", dt.date(2026, 11, 25))
RED = CardKey("Sink Below", Pitch.RED)
YELLOW = CardKey("Oasis Respite", Pitch.YELLOW)
BLUE = CardKey("Remembrance", Pitch.BLUE)
PURPLE = CardKey("Violet Card", Pitch.PURPLE)
ROBE = CardKey("Nullrune Robe")
TUNIC = CardKey("Spring Tunic")
DAGGER = CardKey("Kunai of Retribution")
STAFF = CardKey("Crucible Staff")


BLANK = MatchupSheet(
    hero="Hero",
    turn_order=TurnOrder.FIRST,
    cards_in=(),
    cards_out=(),
    equipment_in=(),
    equipment_out=(),
    short_note="",
    full_note="",
    deck_size=None,
    needs_attention=False,
)
"""A matchup without changes or notes: ``dataclasses.replace`` fills it."""


def mid_sized(count: int) -> tuple[list[MatchupSheet], list[tuple[str, str]]]:
    """Return ``count`` matchups of varied lengths and their end words."""
    sheets: list[MatchupSheet] = []
    ends: list[tuple[str, str]] = []
    for number in range(count):
        heading, last = f"Hero{number:02d}", f"end{number:02d}"
        words = 20 + number * 37 % 90
        sheets.append(
            replace(
                BLANK,
                hero=heading,
                cards_in=(SheetLine(2, BLUE, ""),),
                cards_out=(SheetLine(2, RED, ""),),
                full_note=" ".join(["pressure"] * words + [last]),
            )
        )
        ends.append((heading, last))
    return sheets, ends


def tall(hero: str, prefix: str, count: int) -> tuple[MatchupSheet, list[str]]:
    """Return a matchup with a note of ``count`` one-word lines, and the words.

    One word per line: its height does not depend on the font's text widths.
    """
    words = [f"{prefix}{number:03d}" for number in range(count)]
    return replace(BLANK, hero=hero, full_note="\n".join(words)), words
