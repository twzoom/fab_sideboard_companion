"""Parser of the matchup blocks: names, headers, change lines (pitch words, dots or images) and notes."""

import itertools
import math
import re
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.importers.fabrary.pdf.grid import (
    COLUMN_TOLERANCE,
    matchup_lines,
)
from fab_sideboard_companion.importers.fabrary.pdf.models import (
    PURPLE_CARD_NAMES,
    TURN_ORDERS,
    YELLOW_PITCHLESS_NAMES,
    ChangeAction,
    FabraryMatchup,
    MatchupChange,
    PicturedChange,
)
from fab_sideboard_companion.importers.fabrary.pdf.notes import join_note_lines
from fab_sideboard_companion.importers.fabrary.pdf.words import DOT_ROUNDNESS
from fab_sideboard_companion.importers.fabrary.text import PITCH_WORDS

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fab_sideboard_companion.importers.fabrary.pdf.grid import MatchupColumn
    from fab_sideboard_companion.importers.fabrary.pdf.models import (
        PdfPage,
        PdfTurnOrder,
    )
    from fab_sideboard_companion.importers.fabrary.pdf.words import Errors, Line

_DOT_SPACING = 4.0
"""Dots of one line are at most this far apart (Fabrary: 2 pt)."""
_COLOR_TOLERANCE = 0.2
"""A dot color this close (RGB distance) to a known one is that color."""
_DOT_COLORS: dict[Pitch, tuple[float, float, float]] = {
    Pitch.RED: (0.81, 0.07, 0.07),
    Pitch.YELLOW: (1.0, 0.93, 0.0),
    Pitch.BLUE: (0.0, 0.63, 0.9),
}
"""The dot colors of Fabrary's export (RGB 0-1); purple is unseen."""
_UNCHANGED_TEXT = "Cards unchanged"
"""Printed instead of change lines by a matchup with no changes; dropped."""
_SIZE = re.compile(r"(?P<count>[0-9]+) cards in deck")
_CHANGE_START = re.compile(r"[+-][0-9]+\s*x", re.IGNORECASE)
_CHANGE = re.compile(r"(?P<sign>[+-])(?P<count>[0-9]+)x (?P<rest>\S.*)")
_COLOR = re.compile(r"(?P<name>.*\S)\s*\((?P<color>[^()]+)\)")
"""A change line's name and color word; the PDF may glue them together
("Avast Ye!(Blue)": the word is drawn apart from the name, less than a space
after it). No card name contains "(" (checked on the card data)."""
_PICTURED_CHANGE = re.compile(
    r"(?P<sign>[+-])(?P<count>[0-9]+)x(?: \((?P<color>[^()]+)\))?"
)
"""A change line whose name is an image: ``+Nx`` and at most a color word."""


class _Block:
    """A matchup block being read."""

    def __init__(self, first: Line, name: str, column: MatchupColumn) -> None:
        self.first = first
        self.name = name
        self.column = column
        self.turn_order: PdfTurnOrder | None = None
        self.deck_size: int | None = None
        self.changes: list[MatchupChange] = []
        self.pictured: list[PicturedChange] = []
        self.note: list[Line] = []

    def matchup(self) -> FabraryMatchup | None:
        if self.turn_order is None or self.deck_size is None:
            return None
        return FabraryMatchup(
            name=self.name,
            turn_order=self.turn_order,
            deck_size=self.deck_size,
            changes=tuple(self.changes),
            note=join_note_lines(self.note, self.column.start, self.column.wrap_width),
            pictured=tuple(self.pictured),
        )


class _MatchupParser:
    """Reads the matchup blocks of one column (all pages, top to bottom)."""

    def __init__(self, column: MatchupColumn, name_size: float, errors: Errors) -> None:
        self.column = column
        self.lines = column.lines
        self.name_size = name_size
        self.errors = errors
        self.index = 0
        self.blocks: list[_Block] = []

    def is_name(self, index: int) -> bool:
        return index < len(self.lines) and self.lines[index].size > self.name_size

    def next_line(self) -> Line | None:
        if self.index < len(self.lines):
            return self.lines[self.index]
        return None

    def run(self) -> list[_Block]:
        changes: set[Line] = set()
        while self.index < len(self.lines):
            line = self.lines[self.index]
            if not self.is_name(self.index):
                self.errors.at(line, f"{line.text!r} before the first matchup name")
                self.index += 1
                continue
            changes.update(self.block())
        for line in self.lines:
            if line.images and line not in changes:
                self.errors.at(
                    line,
                    f"an image on {line.text!r}, which is not a change line "
                    "(unknown layout); print the registration sheet again from Fabrary",
                )
            if line.dots and line not in changes:
                self.errors.at(
                    line,
                    f"pitch dots on {line.text!r}, which is not a change line "
                    "(unknown layout); print the registration sheet again from Fabrary",
                )
        return self.blocks

    def block(self) -> list[Line]:
        """Read one block; return its change lines."""
        changes: list[Line] = []
        first = self.lines[self.index]
        names = []
        while self.is_name(self.index):
            names.append(self.lines[self.index].text)
            self.index += 1
        block = _Block(first, " ".join(names), self.column)
        self.blocks.append(block)
        self.header(block)
        notes = unchanged = False
        while self.index < len(self.lines) and not self.is_name(self.index):
            line = self.lines[self.index]
            self.index += 1
            if not notes and _CHANGE_START.match(line.text):
                changes.append(line)
                if unchanged:
                    self.errors.at(
                        line,
                        f"matchup {block.name!r}: change line {line.text!r} after "
                        f"'{_UNCHANGED_TEXT}'",
                    )
                else:
                    self.change(block, line)
            elif (
                not (notes or unchanged or block.changes)
                and line.text.casefold() == _UNCHANGED_TEXT.casefold()
            ):
                unchanged = True
            else:
                notes = True
                block.note.append(line)
        return changes

    def header(self, block: _Block) -> None:
        where = f"matchup {block.name!r}:"
        line = self.next_line()
        found = "the end" if line is None else repr(line.text)
        order = None if line is None else TURN_ORDERS.get(line.text.casefold())
        if order is None:
            self.errors.at(
                line or block.first,
                f"{where} expected a turn order (Go first, Go second or No "
                f"preference), found {found}",
            )
        else:
            block.turn_order = order
            self.index += 1
        line = self.next_line()
        found = "the end" if line is None else repr(line.text)
        size = None if line is None else _SIZE.fullmatch(line.text)
        if size is None:
            self.errors.at(
                line or block.first,
                f"{where} expected 'N cards in deck', found {found}",
            )
        else:
            block.deck_size = int(size["count"])
            self.index += 1

    def pictured(self, block: _Block, line: Line, where: str) -> None:
        """Read a change line whose name is an image: count, sign and pitch.

        Exactly one image and no name text: after ``+Nx`` only a color word
        ("(Yellow)") or, in an export with pitch dots, the dots may follow.
        """
        found = _PICTURED_CHANGE.fullmatch(line.text)
        if found is None or int(found["count"]) < 1 or len(line.images) != 1:
            self.errors.at(
                line,
                f"{where}: expected '+Nx' or '-Nx' and then one image of the card "
                "name (and its color word or pitch dots), nothing else; print the "
                "registration sheet again from Fabrary",
            )
            return
        image = line.images[0]
        if image.x0 < line.first_end - COLUMN_TOLERANCE:
            self.errors.at(line, f"{where}: the image starts before the count ends")
            return
        pitch = Pitch.WHITE
        if found["color"] is not None:
            if line.last_word < image.x1 - COLUMN_TOLERANCE:
                self.errors.at(
                    line, f"{where}: the color word is not after the card name image"
                )
                return
            pitch = PITCH_WORDS.get(found["color"].casefold(), Pitch.WHITE)
            if found["color"].casefold() not in PITCH_WORDS:
                self.errors.at(line, f"{where}: unknown color word {found['color']!r}")
                return
        if line.dots:
            dotted = _dot_pitch(line, image.x1 - COLUMN_TOLERANCE)
            if found["color"] is not None:
                dotted = "it has both a color word and pitch dots"
            if isinstance(dotted, str):
                self.errors.at(
                    line,
                    f"{where}: cannot read its pitch dots: {dotted}; print the registration sheet again from Fabrary",
                )
                return
            pitch = dotted
        block.pictured.append(
            PicturedChange(
                count=int(found["count"]),
                action=ChangeAction(found["sign"]),
                pitch=pitch,
                page=line.page,
                where=str(line),
                text=line.text,
                image_box=(image.x0, image.x1, image.top, image.bottom),
            )
        )

    def change(self, block: _Block, line: Line) -> None:
        where = f"matchup {block.name!r}: change line {line.text!r}"
        if line.images:
            self.pictured(block, line, where)
            return
        found = _CHANGE.fullmatch(line.text)
        if found is None or int(found["count"]) < 1:
            self.errors.at(
                line,
                f"matchup {block.name!r}: cannot parse change line {line.text!r} "
                "(expected '+Nx Name (Color)' or '-Nx Name', N at least 1)",
            )
            return
        name, pitch = split_change_color(found["rest"])
        if line.dots:
            dotted = _dot_pitch(line)
            if name != found["rest"]:
                dotted = "it has both a color word and pitch dots"
            if isinstance(dotted, str):
                self.errors.at(
                    line,
                    f"{where}: cannot read its pitch dots: {dotted}; print the registration sheet again from Fabrary",
                )
                return
            pitch = dotted
        if name in PURPLE_CARD_NAMES and pitch in {Pitch.WHITE, Pitch.BLUE}:
            pitch = Pitch.PURPLE
        if name in YELLOW_PITCHLESS_NAMES and pitch is Pitch.YELLOW:
            pitch = Pitch.WHITE
        block.changes.append(
            MatchupChange(
                key=CardKey(name, pitch),
                count=int(found["count"]),
                action=ChangeAction(found["sign"]),
            )
        )


def split_change_color(rest: str) -> tuple[str, Pitch]:
    """Split ``"Name (Red)"`` or a glued ``"Name(Red)"`` into name and pitch.

    Without a known color word (case-insensitive) the whole text is the name,
    white; an unknown word stays in the name (an unknown card later).
    """
    found = _COLOR.fullmatch(rest)
    if found and found["color"].casefold() in PITCH_WORDS:
        return found["name"], PITCH_WORDS[found["color"].casefold()]
    return rest, Pitch.WHITE


def _known_color(color: tuple[float, ...]) -> Pitch | None:
    """Return the pitch whose dot color this is, or ``None`` if unknown."""
    if len(color) != len(_DOT_COLORS[Pitch.RED]):
        return None
    for pitch, known in _DOT_COLORS.items():
        if math.dist(color, known) <= _COLOR_TOLERANCE:
            return pitch
    return None


def _dot_pitch(line: Line, after: float | None = None) -> Pitch | str:
    """Return the pitch a line's dots give (their number), or the problem.

    The dots must start at or after ``after`` (default: the line's last word;
    a name image's right edge, less the kerning allowance, for an image line) (Fabrary places them
    from a kerned width estimate, so they may overlap it), be in one run, be
    1 to 4 and share one color. A color known for another number of dots
    is a problem; an unknown color (purple is unseen) leaves the number
    alone to decide.
    """
    dots = line.dots
    if dots[0].x0 < (line.last_word if after is None else after):
        return "they are not after the card name"
    if any(
        not -DOT_ROUNDNESS <= right.x0 - left.x1 <= _DOT_SPACING
        for left, right in itertools.pairwise(dots)
    ):
        return "they are not in one row"
    if len(dots) > Pitch.PURPLE:
        return f"{len(dots)} dots (expected 1 to 4)"
    color = dots[0].color
    if any(
        len(dot.color) != len(color) or math.dist(dot.color, color) > _COLOR_TOLERANCE
        for dot in dots
    ):
        return "they have different colors"
    pitch = Pitch(len(dots))
    known = _known_color(color)
    if known is not None and known is not pitch:
        what = "1 dot" if len(dots) == 1 else f"{len(dots)} dots"
        return (
            f"{what} (pitch {pitch.value}, {pitch.name.lower()}) drawn in "
            f"{known.name.lower()}"
        )
    return pitch


def parse_matchups(
    pages: Sequence[PdfPage], first: int, errors: Errors
) -> tuple[FabraryMatchup, ...]:
    """Return the matchup pages' matchups, in reading order (``first``: the first page's number)."""
    columns, name_size = matchup_lines(pages, first, errors)
    blocks = [
        block
        for column in columns
        for block in _MatchupParser(column, name_size, errors).run()
    ]
    blocks.sort(
        key=lambda block: (block.first.page, block.first.top, block.first.column)
    )
    return tuple(
        matchup for block in blocks if (matchup := block.matchup()) is not None
    )
