"""What a decklist registration pdf is read as (``PdfPage``) and parsed into (``FabraryPdfExport``)."""

from enum import StrEnum
from typing import NamedTuple

from pydantic import BaseModel, ConfigDict

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch, TurnOrder


class FabraryPdfError(ValueError):
    """A decklist registration pdf could not be parsed; ``errors`` lists every problem found.

    Each error starts with where it is: ``page N:``, ``page N, line M:`` or, on
    matchup pages, ``page N, left column, line M:`` (lines counted per column).
    """

    def __init__(self, errors: list[str]) -> None:
        """Join the problems into the message."""
        self.errors = tuple(errors)
        super().__init__("; ".join(errors))


class PdfWord(NamedTuple):
    """One word of a PDF page, with its position (points) and font size."""

    text: str
    x0: float
    x1: float
    top: float
    size: float


class PdfDot(NamedTuple):
    """A small filled circle of a PDF page (a pitch dot), with its fill color.

    ``color`` holds the fill's components as read (3 for RGB, 1 for gray,
    4 for CMYK, none when unknown).
    """

    x0: float
    x1: float
    top: float
    bottom: float
    color: tuple[float, ...] = ()


class PdfImage(NamedTuple):
    """Where an image sits on a PDF page."""

    x0: float
    x1: float
    top: float
    bottom: float


class PdfPage(NamedTuple):
    """The words, pitch dots and images of one PDF page."""

    width: float
    words: tuple[PdfWord, ...]
    dots: tuple[PdfDot, ...] = ()
    images: tuple[PdfImage, ...] = ()


class SheetColumn(StrEnum):
    """Where a page-1 decklist entry is listed, which bounds its pitch."""

    EQUIPMENT = "equipment"
    """The "Weapon / Equipment" table: pitchless."""
    WHITE_OR_RED = "white or red"
    """The "Pitch 0 / Pitch 1 (Red)" column: pitchless or red, unknown which."""
    YELLOW = "yellow"
    BLUE = "blue"
    PURPLE = "purple"
    """A "Pitch 3 (Blue)" entry named in ``PURPLE_CARD_NAMES`` (pitch 4)."""
    YELLOW_PITCHLESS = "yellow (pitchless)"
    """A "Pitch 2 (Yellow)" entry named in ``YELLOW_PITCHLESS_NAMES`` (pitchless)."""

    @property
    def pitches(self) -> tuple[Pitch, ...]:
        """Return the pitches an entry of this column can have."""
        return _COLUMN_PITCHES[self]


_COLUMN_PITCHES: dict[SheetColumn, tuple[Pitch, ...]] = {
    SheetColumn.EQUIPMENT: (Pitch.WHITE,),
    SheetColumn.WHITE_OR_RED: (Pitch.WHITE, Pitch.RED),
    SheetColumn.YELLOW: (Pitch.YELLOW,),
    SheetColumn.BLUE: (Pitch.BLUE,),
    SheetColumn.PURPLE: (Pitch.PURPLE,),
    SheetColumn.YELLOW_PITCHLESS: (Pitch.WHITE,),
}


PURPLE_CARD_NAMES: frozenset[str] = frozenset({"Soul of Existence"})
"""Cards that pitch for 4 (``Pitch.PURPLE``). Fabrary lists them in the "Pitch 3
(Blue)" column and writes them "(Blue)" or with no color in matchup lines; this
table turns those into purple (owner decision: a special case, purple cards are
rare). Add a name here when a new purple card appears."""
YELLOW_PITCHLESS_NAMES: frozenset[str] = frozenset({"Goldfin Harpoon"})
"""Yellow cards that pitch for 0, so they are pitchless in the card data
(``Pitch.WHITE``). Fabrary lists them in the "Pitch 2 (Yellow)" column and
writes them "(Yellow)" or with yellow dots in matchup lines (owner decision:
not a Fabrary bug); this table turns those into pitchless. For
every other card the column decides the pitch. Add a name here when another
such card appears."""


class PdfCardLine(BaseModel):
    """One decklist entry of the sheet: name, count, column, page and line.

    The sheet starts on page 1 and a long list continues on the next pages.
    A name listed twice in one column is merged: ``count`` is the sum and
    ``page`` and ``line`` are those of its first entry.

    A double-faced card is printed "Front / Back" (Demi-Heroes, in the
    equipment table): ``name`` is the front face (see ``split_sheet_name``).
    Fabrary cuts long names with "...": ``truncated`` is true when ``name``
    (the printed text, dots included) ends in "..." or "\u2026", meaning
    "may be cut": resolve it by exact name first ("And Again..."), then by
    a unique prefix (the name without the dots) with card data.

    A name the PDF font can't print (letters such as "ō") is drawn as an
    image: ``name_as_image`` is true and ``name`` is ``""``; card data
    resolves it (the one such name fitting the column), and such lines are
    never merged. ``image_box`` is the image's ``(x0, x1, top, bottom)`` on
    page ``page`` (points). ``parse_pdf_export`` reads the image with OCR
    (``name_images.read_image_names``): ``image_text`` is the reading, or
    ``None`` with the reason in ``image_problem`` (``parse_pdf_pages`` alone
    leaves both unset).
    """

    model_config = ConfigDict(frozen=True, strict=True)

    name: str
    count: int
    column: SheetColumn
    page: int
    line: int
    truncated: bool = False
    name_as_image: bool = False
    image_box: tuple[float, float, float, float] | None = None
    image_text: str | None = None
    image_problem: str = ""


class PdfTurnOrder(StrEnum):
    """A matchup's turn order line, as written in the PDF."""

    FIRST = "Go first"
    SECOND = "Go second"
    NO_PREFERENCE = "No preference"

    @property
    def preference(self) -> TurnOrder | None:
        """Return the domain turn order; ``None`` for no preference."""
        return _PREFERENCES[self]


_PREFERENCES: dict[PdfTurnOrder, TurnOrder | None] = {
    PdfTurnOrder.FIRST: TurnOrder.FIRST,
    PdfTurnOrder.SECOND: TurnOrder.SECOND,
    PdfTurnOrder.NO_PREFERENCE: None,
}
TURN_ORDERS = {order.value.casefold(): order for order in PdfTurnOrder}


class ChangeAction(StrEnum):
    """Whether a matchup line adds (``+``) or removes (``-``) cards."""

    ADD = "+"
    REMOVE = "-"


class MatchupChange(BaseModel):
    """One ``+Nx Name (Color)`` / ``-Nx Name`` line of a matchup.

    ``key`` has the line's color as pitch, or ``Pitch.WHITE`` without one. In
    an export with pitch dots the color is the number of dots after the name.
    ``count`` is at least 1; ``action`` gives the sign.
    """

    model_config = ConfigDict(frozen=True, strict=True)

    key: CardKey
    count: int
    action: ChangeAction

    @property
    def delta(self) -> int:
        """Return the signed count: positive for adds, negative for removes."""
        return self.count if self.action is ChangeAction.ADD else -self.count


class PicturedChange(BaseModel):
    """A change line whose card name is an image (``name_as_image`` of the sheet).

    Count, sign and pitch (the color word or dots after the image, else
    ``Pitch.WHITE``) are read; the name is the image at ``image_box`` (``(x0,
    x1, top, bottom)`` on page ``page``, points). ``parse_pdf_export`` reads it
    with OCR into ``image_text``, or ``None`` with the reason in
    ``image_problem``. ``where`` is the line's place ("page 2, left column,
    line 19"). Deck import resolves it into an ordinary ``MatchupChange``
    (``deck.py``).
    """

    model_config = ConfigDict(frozen=True, strict=True)

    count: int
    action: ChangeAction
    pitch: Pitch
    page: int
    where: str
    text: str
    image_box: tuple[float, float, float, float]
    image_text: str | None = None
    image_problem: str = ""


class FabraryMatchup(BaseModel):
    """One matchup block: changes against the default configuration.

    ``pictured`` are the change lines naming a card by an image, not yet
    resolved (they are not in ``changes``; only ``deck_from_exports``
    resolves them, so a parsed export keeps them as read). ``note`` is the note
    with Fabrary's wraps joined and the owner's line breaks kept
    (``pdf/notes.py``), or ``""`` when the matchup has none. ``warnings`` name
    the change lines left out because they couldn't be read (the rest of the
    matchup imports); the default keeps matchups stored before it existed
    loadable.
    """

    model_config = ConfigDict(frozen=True, strict=True)

    name: str
    turn_order: PdfTurnOrder
    deck_size: int
    changes: tuple[MatchupChange, ...]
    note: str
    pictured: tuple[PicturedChange, ...] = ()
    warnings: tuple[str, ...] = ()


class FabraryPdfExport(BaseModel):
    """A parsed decklist registration pdf: hero, page-1 decklist and matchups (in PDF order).

    It holds no personal data and no deck link, deck name or format (the PDF
    has none of them). ``hero`` is the name as written; a hero the PDF font can't
    print (a Greek letter) is an image: ``hero`` is ``""`` and ``hero_image_box`` is the
    image's ``(x0, x1, top, bottom)`` on page 1 (only that area is ever read);
    ``parse_pdf_export`` reads it with OCR into ``hero_image_text``, or leaves
    ``None`` with the reason in ``hero_image_problem``. ``warnings`` reports
    tolerated oddities, such as merged duplicate entries.
    """

    model_config = ConfigDict(frozen=True, strict=True)

    hero: str
    lines: tuple[PdfCardLine, ...]
    matchups: tuple[FabraryMatchup, ...]
    warnings: tuple[str, ...] = ()
    hero_image_box: tuple[float, float, float, float] | None = None
    hero_image_text: str | None = None
    hero_image_problem: str = ""
