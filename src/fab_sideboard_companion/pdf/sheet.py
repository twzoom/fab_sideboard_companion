"""What one matchup block of the PDF prints (``MatchupSheet``), no rendering.

``build_sheets`` turns resolved matchups into sheets sorted by hero. Matchups
against a hero that is not legal (or banned) in the deck's format are archived
and left out. Changes are the difference to the start configuration: card lines
from the match deck (deck equipment is a deck card), equipment lines from the
loadout. Lines keep card keys, so the template formats pitch and draws icons.
"""

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import MatchupStatus
from fab_sideboard_companion.domain.icons import icon_for
from fab_sideboard_companion.formats.rules import CC_RULES
from fab_sideboard_companion.pdf.settings import PdfVersion

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.enums import Format, TurnOrder
    from fab_sideboard_companion.store.resolution import MatchupResult


@dataclass(frozen=True, slots=True)
class SheetLine:
    """One changed card: how many copies, which card and its icon.

    ``icon`` is an icon name (``domain/icons.py``) for equipment, weapons and
    deck equipment, else ``""``.
    """

    count: int
    key: CardKey
    icon: str


@dataclass(frozen=True, slots=True)
class MatchupSheet:
    """What one matchup block prints; the line tuples are sorted by card key.

    ``deck_size`` is the match deck's size for fat-deck matchups (marked so, or
    over 60 cards), else ``None``.
    """

    hero: str
    turn_order: TurnOrder
    cards_in: tuple[SheetLine, ...]
    cards_out: tuple[SheetLine, ...]
    equipment_in: tuple[SheetLine, ...]
    equipment_out: tuple[SheetLine, ...]
    short_note: str
    full_note: str
    deck_size: int | None
    needs_attention: bool

    def note(self, version: PdfVersion) -> str:
        """Return the note ``version`` prints; ``""`` when there is none.

        The full version prints the full note, or the short note when the full
        one is blank; the compact version prints the short note. A
        whitespace-only note counts as empty.
        """
        if version is PdfVersion.FULL and self.full_note.strip():
            return self.full_note
        return self.short_note if self.short_note.strip() else ""

    @property
    def has_changes(self) -> bool:
        """Whether any card or equipment comes in or goes out."""
        return bool(
            self.cards_in or self.cards_out or self.equipment_in or self.equipment_out
        )


def _lines(counts: Counter[CardKey], cards: CardDatabase) -> tuple[SheetLine, ...]:
    lines: list[SheetLine] = []
    for key, count in sorted(counts.items()):
        card = cards.get(key)
        has_icon = card.is_equipment or card.is_weapon or card.is_deck_equipment
        lines.append(SheetLine(count, key, icon_for(card) if has_icon else ""))
    return tuple(lines)


def _sheet(
    result: MatchupResult, deck_default: TurnOrder, cards: CardDatabase
) -> MatchupSheet:
    matchup = result.matchup
    start = result.start
    config = result.resolved.config
    deck_before, deck_now = start.match_deck, config.match_deck
    items_before = Counter(start.loadout.items)
    items_now = Counter(config.loadout.items)
    size = config.match_deck_count
    fat = matchup.fat_deck or size > CC_RULES.min_match_deck
    return MatchupSheet(
        hero=matchup.hero.name,
        turn_order=matchup.effective_turn_order(deck_default),
        cards_in=_lines(deck_now - deck_before, cards),
        cards_out=_lines(deck_before - deck_now, cards),
        equipment_in=_lines(items_now - items_before, cards),
        equipment_out=_lines(items_before - items_now, cards),
        short_note=matchup.short_note,
        full_note=matchup.full_note,
        deck_size=size if fat else None,
        needs_attention=result.status is MatchupStatus.NEEDS_ATTENTION,
    )


def build_sheets(
    results: Iterable[MatchupResult],
    *,
    fmt: Format,
    deck_default: TurnOrder,
    cards: CardDatabase,
) -> tuple[MatchupSheet, ...]:
    """Return the sheets of ``results``, sorted by hero name (ignoring case).

    A matchup whose hero is not legal in ``fmt`` (or is banned) is left out.

    Raises:
        UnknownCardError: a changed card is missing from ``cards``.

    """
    legal = {hero.key for hero in cards.heroes(fmt)}
    sheets = (
        _sheet(result, deck_default, cards)
        for result in results
        if result.matchup.hero in legal
    )
    return tuple(sorted(sheets, key=lambda s: (s.hero.casefold(), s.hero)))
