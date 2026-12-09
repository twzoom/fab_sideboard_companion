"""Pairing of equipment and weapon lines (needs card data).

Equipment and weapons go in and out of a loadout only as swaps: every removed
equipment or weapon line is replaced by added lines (``Line.replaces``) that
take its place, and every added one replaces a removed one. A deck card never
pairs. ``pair_problems`` lists what is wrong, ``check_pairs`` raises it; every
writer of rules (UI, importer, fixes, suggestions) passes it, and the engine
checks again defensively.
"""

from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.loadout import is_zoneless_modular
from fab_sideboard_companion.domain.rules import CardTarget, Side

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card, CardKey
    from fab_sideboard_companion.domain.rules import Line, Rule


class ItemKind(StrEnum):
    """What a card is to a rule line."""

    DECK = "deck card"
    ZONE = "equipment"
    HAND = "off-hand or quiver"
    MODULAR = "modular equipment"
    WEAPON = "weapon"


def item_kind(card: Card) -> ItemKind:
    """Return the kind of ``card``: a deck card, or a loadout item and which."""
    if card.is_weapon:
        return ItemKind.WEAPON
    if not card.is_equipment:
        return ItemKind.DECK
    if card.equip_zone is not None:
        return ItemKind.ZONE
    return ItemKind.MODULAR if is_zoneless_modular(card) else ItemKind.HAND


def can_replace(added: Card, removed: Card) -> bool:
    """Whether ``added`` may take the place of ``removed`` (both loadout items).

    Same kind only: a weapon for a weapon, a piece for a piece of the same
    zone, an off-hand or quiver for one. A modular item may swap with any zone
    piece and with modular equipment, never with a weapon, off-hand or quiver.
    """
    a, r = item_kind(added), item_kind(removed)
    if ItemKind.DECK in {a, r}:
        return False
    if a is ItemKind.MODULAR:
        return r in {ItemKind.MODULAR, ItemKind.ZONE}
    if r is ItemKind.MODULAR:
        return a is ItemKind.ZONE
    if a is not r:
        return False
    return a is not ItemKind.ZONE or added.equip_zone == removed.equip_zone


def _card_lines(rule: Rule, side: Side) -> list[tuple[CardKey, Line]]:
    return [
        (line.target.key, line)
        for line in rule.lines
        if line.side is side and isinstance(line.target, CardTarget)
    ]


def _added_problem(key: CardKey, line: Line, kinds: dict[CardKey, Card]) -> str | None:
    """Return what is wrong with one added card line, or ``None``."""
    loadout = item_kind(kinds[key]) is not ItemKind.DECK
    target = line.replaces
    if target is None:
        return f"{key} is added without replacing an item" if loadout else None
    if not loadout:
        return f"{key} is a deck card: it can't replace {target}"
    if target not in kinds:
        return f"{target} is not in the card data"
    if not can_replace(kinds[key], kinds[target]):
        return f"{key} can't take the place of {target}"
    return None


def _unreplaced(
    rule: Rule, kinds: dict[CardKey, Card], added_for: Counter[CardKey]
) -> list[str]:
    """Return the removed loadout lines whose replacements don't add up."""
    problems = []
    for key, line in _card_lines(rule, Side.REMOVE):
        loadout = key in kinds and item_kind(kinds[key]) is not ItemKind.DECK
        if loadout and added_for[key] != line.count:
            problems.append(
                f"{key} is removed {line.count}x but {added_for[key]}x added"
                " in its place"
            )
    return problems


def pair_problems(rule: Rule, cards: CardDatabase) -> list[str]:
    """Return what is wrong with the rule's equipment and weapon pairs.

    Empty when every loadout line is paired correctly. A card missing from the
    card data is a problem: its kind is unknown.
    """
    problems: list[str] = []
    kinds: dict[CardKey, Card] = {}
    for side in Side:
        for key, _ in _card_lines(rule, side):
            if key in cards:
                kinds[key] = cards.get(key)
            else:
                problems.append(f"{key} is not in the card data")
    added_for: Counter[CardKey] = Counter()
    for key, line in _card_lines(rule, Side.ADD):
        problem = _added_problem(key, line, kinds) if key in kinds else None
        if problem is not None:
            problems.append(problem)
        elif line.replaces is not None and key in kinds:
            added_for[line.replaces] += line.count
    return problems + _unreplaced(rule, kinds, added_for)


def check_pairs(rule: Rule, cards: CardDatabase) -> None:
    """Raise ``ValueError`` naming every pairing problem of ``rule``."""
    problems = pair_problems(rule, cards)
    if problems:
        raise ValueError("; ".join(problems))


@dataclass(frozen=True, slots=True)
class Swap:
    """One removed equipment or weapon line and the added lines that replace it."""

    key: CardKey
    removed: Line
    added: tuple[Line, ...]

    def problem(self, cards: CardDatabase) -> str | None:
        """Return what is wrong with this swap, or ``None``."""
        placed = sum(line.count for line in self.added)
        if placed != self.removed.count:
            return f"{self.key} is removed {self.removed.count}x but {placed}x added"
        for line in self.added:
            key = line.key
            if key is None or not can_replace(cards.get(key), cards.get(self.key)):
                return f"{key} can't take the place of {self.key}"
        return None


@dataclass(frozen=True, slots=True)
class SplitLines:
    """A rule's lines by how they apply: deck lines, swaps and stray lines.

    ``stray`` holds added equipment or weapon lines that replace nothing the
    rule removes (only a rule that skipped ``check_pairs`` has any).
    """

    deck: tuple[Line, ...]
    swaps: tuple[Swap, ...]
    stray: tuple[Line, ...]


def kind_of(key: CardKey, cards: CardDatabase) -> ItemKind:
    """Return a card's kind; a card missing from the card data is a deck card."""
    return item_kind(cards.get(key)) if key in cards else ItemKind.DECK


def split_lines(rule: Rule, cards: CardDatabase) -> SplitLines:
    """Split ``rule``'s lines into deck lines, equipment swaps and stray lines."""
    deck: list[Line] = []
    removed: dict[CardKey, Line] = {}
    added: list[Line] = []
    for line in rule.lines:
        key = line.key
        if key is None or kind_of(key, cards) is ItemKind.DECK:
            deck.append(line)
        elif line.side is Side.REMOVE:
            removed[key] = line
        else:
            added.append(line)
    stray = tuple(line for line in added if line.replaces not in removed)
    swaps = tuple(
        Swap(key, line, tuple(a for a in added if a.replaces == key))
        for key, line in removed.items()
    )
    return SplitLines(tuple(deck), swaps, stray)
