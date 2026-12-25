"""A matchup note's text from its lines: Fabrary's soft wraps joined, the owner's line breaks kept.

Fabrary prints the line breaks typed into a note and wraps long lines
greedily at the column's width (``MatchupColumn.wrap_width``). A break is kept
(owner decision) when it holds blank lines (a larger gap), when the next line's
first word would have fit on the line before (so Fabrary didn't have to
break), or when the next line starts with a digit ("3x Card", "1."), a bullet
or dash and a space, or indentation. Every other break is a soft wrap and
joined with one space. A one-word heading after a full line is joined: nothing
tells it apart. Spaces inside a line become one (the PDF's words).
"""

import re
from typing import TYPE_CHECKING

from fab_sideboard_companion.importers.fabrary.pdf.models import FabraryPdfError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fab_sideboard_companion.importers.fabrary.pdf.words import Line

_STEP = 13.04
"""A note's line step (points): the same in both grids (10 pt and 9 pt text)."""
_SPACE = 0.25
"""The width of a space per point of font size (measured: 2.5 pt at 10 pt)."""
_FIT_TOLERANCE = 0.5
"""A next word fits only with this much room to spare: printed lines may reach
0.8 pt past the computed wrap width (jsPDF and pdfplumber measure a little
differently), and the closest kept break seen had 0.76 pt left."""
_INDENT = 3.0
"""A line starting further right of its column start than this is indented.
Fabrary draws change lines 2.1-2.35 pt right of the start, so less is not."""
_MOST = 200
"""More line steps or spaces than any page holds: only a damaged PDF has them."""
_MARKER = re.compile(r"[0-9]|[-\N{EN DASH}\N{BULLET}*] ")
"""A list item: any leading digit, or a bullet or dash followed by a space."""


def join_note_lines(lines: Sequence[Line], start: float, wrap_width: float) -> str:
    """Return the note printed on ``lines`` (in reading order) of a column.

    ``start`` is the column's start and ``wrap_width`` its width (x, points).
    An indented line keeps one space per space width of its indentation (a
    guess: no export with an indented note was seen).

    Raises:
        FabraryPdfError: a line is placed off any page (a damaged PDF).

    """
    parts: list[str] = []
    for index, line in enumerate(lines):
        indent = _indent(line, start)
        if index:
            parts.append(_separator(lines[index - 1], line, start, wrap_width, indent))
        parts.append(" " * indent + line.text.strip())
    return "".join(parts)


def _indent(line: Line, start: float) -> int:
    """Return the number of spaces a line is indented by (0 for none)."""
    offset = line.x0 - start
    return _whole(offset, _SPACE * line.size, line) if offset > _INDENT else 0


def _whole(distance: float, unit: float, line: Line) -> int:
    """Return how many ``unit``s ``distance`` is; the caller repeats a text that often.

    Compared before dividing: a damaged PDF may give a size of 0 or infinity.
    """
    if not distance <= _MOST * unit:
        msg = f"{line}: the note's text is not on the page; print the sheet again"
        raise FabraryPdfError([msg])
    return round(distance / unit)


def _separator(
    before: Line, line: Line, start: float, wrap_width: float, indent: int
) -> str:
    """Return what joins two lines of a note: newlines or one space."""
    if (before.page, before.column) == (line.page, line.column):
        steps = _whole(line.top - before.top, _STEP, line)
        if steps > 1:
            return "\n" * steps
    first_word = line.first_end - line.x0
    need = before.x1 - start + _SPACE * line.size + first_word
    if need <= wrap_width - _FIT_TOLERANCE or indent or _MARKER.match(line.text):
        return "\n"
    return " "
