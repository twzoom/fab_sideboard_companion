"""Hand-built matchup sheets for the rendering tests (no card data needed)."""

import datetime as dt

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch, TurnOrder
from fab_sideboard_companion.pdf.render import PrintInfo
from fab_sideboard_companion.pdf.sheet import MatchupSheet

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
