"""Read a published guide, typed in by hand, for the scoring set.

The text names the hero, the format and when the guide was last changed, then the
default deck, the sideboard and one block per opponent::

    Hero: Dorinthea Ironsong
    Format: Classic Constructed
    Updated: 2026-12-01

    Main
    3x Sink Below (red)
    1x Parry Blade

    Sideboard
    2x Glistening Steelblade (yellow)

    vs Gravy Bones, Shipwrecked Looter
    Go second
    +2x Glistening Steelblade (yellow)
    -2x Sink Below (red)

* Blank lines and letter case don't matter. Cards are written as in the card list
  txt: a pitched card with its color, equipment and weapons in the same lists.
* The format is written as in the card list txt, or CC, SAGE or LL.
* An opponent is a hero, a class, a talent or an archetype word
  (``reading.read_opponent``).
* The turn order line (Go first, Go second, No preference) may be left out. A
  block without lines is a plan that changes nothing.

Never type the author's name: a line that is none of these is an error.
"""

import datetime as dt
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import UnknownCardError
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.hero_names import HeroAliases
from fab_sideboard_companion.formats.rules import rules_for
from fab_sideboard_companion.importers.fabrary.deck import (
    FabraryDeckError,
    hero_card,
    route_counts,
)
from fab_sideboard_companion.importers.fabrary.pdf.models import TURN_ORDERS
from fab_sideboard_companion.importers.fabrary.text import FORMAT_NAMES, split_color
from fab_sideboard_companion.importers.scoring.reading import (
    Opponent,
    ReadDeck,
    ScoringImportError,
    read_opponent,
    scoring_deck,
)
from fab_sideboard_companion.importers.scoring.schema import (
    ScoringMatchup,
    Split,
    SplitKind,
    card_list,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.enums import Format, TurnOrder

_HEADER = re.compile(r"(?P<key>hero|format|updated)\s*:\s*(?P<value>.*)", re.IGNORECASE)
_CARD = re.compile(
    r"(?P<sign>[+-]?)\s*(?P<count>[0-9]+)\s*x\s+(?P<name>\S.*)", re.IGNORECASE
)
_OPPONENT = re.compile(r"vs\.?\s+(?P<name>\S.*)", re.IGNORECASE)


@dataclass(slots=True)
class _Cards:
    """A card list: the copies and the line of each card."""

    counts: Counter[CardKey] = field(default_factory=Counter)
    lines: dict[CardKey, int] = field(default_factory=dict)


@dataclass(slots=True)
class _Block:
    """One ``vs`` block as typed."""

    name: str
    line: int
    turn_order: tuple[int, TurnOrder | None] | None = None
    """The turn order line's number and preference, when there is one."""
    cards_in: _Cards = field(default_factory=_Cards)
    cards_out: _Cards = field(default_factory=_Cards)


@dataclass(slots=True)
class _Parser:
    """Reads the lines; ``errors`` holds ``(line, problem)`` pairs."""

    database: CardDatabase
    errors: list[tuple[int, str]] = field(default_factory=list)
    headers: dict[str, tuple[int, str]] = field(default_factory=dict)
    lists: dict[str, _Cards] = field(default_factory=dict)
    blocks: list[_Block] = field(default_factory=list)
    open_list: _Cards | None = None

    def run(self, text: str) -> None:
        for number, raw in enumerate(text.lstrip("\ufeff").splitlines(), 1):
            if line := raw.strip():
                self._line(number, line)

    def _line(self, number: int, line: str) -> None:
        word = line.casefold()
        if word in {"main", "sideboard"}:
            if word in self.lists or self.blocks:
                self.errors.append((number, f"{line!r} is repeated or too late"))
            self.open_list = self.lists.setdefault(word, _Cards())
        elif header := _HEADER.fullmatch(line):
            self._header(number, header["key"].casefold(), header["value"].strip())
        elif opponent := _OPPONENT.fullmatch(line):
            self.open_list = None
            self.blocks.append(_Block(opponent["name"], number))
        elif word in TURN_ORDERS and self.blocks:
            if self.blocks[-1].turn_order is not None:
                self.errors.append((number, "a second turn order line"))
            self.blocks[-1].turn_order = (number, TURN_ORDERS[word].preference)
        elif card := _CARD.fullmatch(line):
            self._card(number, card)
        else:
            self.errors.append((number, f"can't read {line!r}"))

    def _header(self, number: int, key: str, value: str) -> None:
        if key in self.headers or not value:
            problem = "is repeated" if value else "is empty"
            self.errors.append((number, f"{key.title()}: {problem}"))
        self.headers.setdefault(key, (number, value))

    def _card(self, number: int, card: re.Match[str]) -> None:
        sign, count = card["sign"], int(card["count"])
        if sign and self.blocks:
            block = self.blocks[-1]
            cards = block.cards_in if sign == "+" else block.cards_out
        elif not sign and self.open_list is not None:
            cards = self.open_list
        else:
            where = "a '+' or '-' line belongs in a 'vs' block, any other in a list"
            self.errors.append((number, where))
            return
        name, pitch = split_color(card["name"])
        try:
            key = self.database.find(CardKey(name, pitch)).key
        except UnknownCardError as error:
            self.errors.append((number, str(error)))
            return
        if count < 1 or key in cards.counts:
            problem = "is listed twice" if count else "needs a count of 1 or more"
            self.errors.append((number, f"{key} {problem}"))
            return
        cards.counts[key] = count
        cards.lines[key] = number

    def value[T](
        self, key: str, read: Callable[[str], T | None], expected: str
    ) -> T | None:
        """Return a header's value; a missing or unreadable one is an error."""
        if key not in self.headers:
            self.errors.append((0, f"the {key.title()}: line is missing"))
            return None
        number, text = self.headers[key]
        found = read(text) if text else None
        if text and found is None:
            self.errors.append((number, f"{text!r} is not {expected}"))
        return found


def _date(text: str) -> dt.date | None:
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        return None


def _hero(parser: _Parser) -> Card | None:
    number, name = parser.headers.get("hero", (0, ""))
    if not name:
        parser.value("hero", lambda _: None, "a hero")  # reports a missing line
        return None
    try:
        return hero_card(name, f"line {number}", parser.database)
    except FabraryDeckError as error:
        parser.errors.extend(
            (number, problem.removeprefix(f"line {number}: "))
            for problem in error.errors
        )
        return None


def _check_lines(block: _Block, decklist: DeckList, parser: _Parser) -> None:
    """Report the lines the decklist can't account for."""
    default = decklist.main + decklist.default_loadout
    for cards, room, where in (
        (block.cards_in, decklist.sideboard, "the sideboard"),
        (block.cards_out, default, "the main deck"),
    ):
        parser.errors.extend(
            (cards.lines[key], f"{count}x {key}, but {where} has {room[key]}")
            for key, count in cards.counts.items()
            if count > room[key]
        )
    parser.errors.extend(
        (block.cards_out.lines[key], f"{key} goes both in and out")
        for key in block.cards_in.counts.keys() & block.cards_out.counts.keys()
    )


def _turn_order(block: _Block, opponent: Opponent, parser: _Parser) -> TurnOrder | None:
    """Return the plan's turn order; two that disagree are an error."""
    if block.turn_order is None:
        return opponent.turn_order
    number, typed = block.turn_order
    if opponent.turn_order not in {None, typed}:
        problem = f"the turn order is not the one of 'vs {block.name}'"
        parser.errors.append((number, problem))
    return typed


def _size(block: _Block, decklist: DeckList, database: CardDatabase) -> int:
    """Return how many deck cards the plan plays."""
    moved = Counter(block.cards_in.counts)
    moved.subtract(block.cards_out.counts)
    return decklist.match_deck_count + sum(
        delta for key, delta in moved.items() if database.get(key).counts_in_match_deck
    )


def _failure(parser: _Parser) -> ScoringImportError:
    return ScoringImportError(
        [
            f"line {number}: {problem}" if number else problem
            for number, problem in sorted(parser.errors)
        ]
    )


def _size_note(size: int, block: _Block, fmt: Format) -> str | None:
    """Return a note for a size the format doesn't allow."""
    rules = rules_for(fmt)
    if size < rules.min_match_deck or rules.exact_match_deck not in {None, size}:
        return f"line {block.line}: this plan has {size} cards, not legal in {fmt}"
    return None


def read_guide(
    database: CardDatabase, text: str, *, aliases: HeroAliases | None = None
) -> ReadDeck:
    """Read a typed guide (the module docstring has the format).

    The split is ``stated``, and a plan's size is computed: main plus the cards
    in minus the cards out. A size the format doesn't allow is only a note, as a
    guide may be wrong about it.

    Raises:
        ScoringImportError: every problem found, each naming its line.

    """
    parser = _Parser(database)
    parser.run(text)
    hero = _hero(parser)
    fmt = parser.value(
        "format", lambda value: FORMAT_NAMES.get(value.casefold()), "a format"
    )
    updated = parser.value("updated", _date, "a date such as 2026-12-01")
    main = parser.lists.get("main", _Cards()).counts
    side = parser.lists.get("sideboard", _Cards()).counts
    if not main:
        parser.errors.append((0, "the Main list is missing or empty"))
    if not parser.blocks:
        parser.errors.append((0, "there is no 'vs' block"))
    if hero is None or fmt is None or updated is None:
        raise _failure(parser)

    notes: list[str] = []
    decklist = route_counts(hero.key, main + side, side, database, notes)
    heroes, names = database.heroes(fmt), aliases or HeroAliases({})
    plans: list[tuple[_Block, Opponent, TurnOrder | None]] = []
    for block in parser.blocks:
        _check_lines(block, decklist, parser)
        opponent = read_opponent(block.name, heroes, aliases=names, mirror=hero.key)
        if opponent is None:
            problem = f"{block.name!r} is no one opponent of the format"
            parser.errors.append((block.line, problem))
        else:
            plans.append((block, opponent, _turn_order(block, opponent, parser)))
    if parser.errors:
        raise _failure(parser)
    sizes = [_size(block, decklist, database) for block in parser.blocks]
    parser.errors.extend(
        (block.line, "this plan has no deck cards")
        for block, size in zip(parser.blocks, sizes, strict=True)
        if size < 1
    )
    if parser.errors:
        raise _failure(parser)

    matchups = []
    for (block, opponent, turn_order), size in zip(plans, sizes, strict=True):
        if note := _size_note(size, block, fmt):
            notes.append(note)
        matchups.append(
            ScoringMatchup(
                opponent=opponent.key,
                turn_order=turn_order,
                deck_size=size,
                cards_in=card_list(block.cards_in.counts),
                cards_out=card_list(block.cards_out.counts),
            )
        )
    return ReadDeck(
        hero=hero.key,
        format=fmt,
        updated=updated,
        deck=scoring_deck(decklist, Split(kind=SplitKind.STATED), matchups),
        notes=tuple(notes),
    )
