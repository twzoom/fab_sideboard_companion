"""Fabrary import facade: parse the exports, then build a deck.

One import box takes a text export, a PDF export or both, told apart by
content (``input_kind``). The UI works in two steps so the sync target can be
picked in between: ``parse_exports`` (or ``parse_inputs``), pick the target,
then ``build_deck``. Every problem becomes ``ImportFailed``.
"""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

from fab_sideboard_companion.importers.fabrary.deck import (
    FabraryDeckError,
    ImportedDeck,
    deck_from_exports,
)
from fab_sideboard_companion.importers.fabrary.pdf import (
    FabraryPdfError,
    FabraryPdfExport,
    compare_decklists,
    parse_pdf_export,
)
from fab_sideboard_companion.importers.fabrary.text import (
    FabraryTextError,
    FabraryTextExport,
    check_cards,
    parse_text_export,
)

if TYPE_CHECKING:
    from collections.abc import Iterable
    from typing import NoReturn

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.decklist import DeckList

__all__ = [
    "ImportFailed",
    "ImportFailedError",
    "ImportedDeck",
    "InputKind",
    "ParsedExports",
    "build_deck",
    "input_kind",
    "parse_exports",
    "parse_inputs",
]

_PDF_MAGIC = "%PDF-"
_TEXT_ADVICE = "Copy the text export again from Fabrary, or fix the lines named above."
_PDF_ADVICE = "Export the PDF again from Fabrary."
_MISMATCH_ADVICE = (
    "The text and PDF exports differ, so they may be of different decks or "
    "versions. Export both again from the same deck version."
)
_BUILD_ADVICE = "Fix the lines named above, or export again from Fabrary."
_TEXT_ENCODINGS = ("utf-8-sig", "cp1252")


class ImportFailedError(ValueError):
    """The import can't go on; ``reason`` says what to re-export or fix.

    ``problems`` lists the underlying errors, each keeping its line, page or
    matchup location.
    """

    def __init__(self, reason: str, problems: tuple[str, ...] = ()) -> None:
        """Keep the reason and the problems behind it."""
        self.reason = reason
        self.problems = problems
        super().__init__(reason)


ImportFailed = ImportFailedError
"""The plan's name (N818 wants the ``Error`` suffix on the class itself)."""


class InputKind(StrEnum):
    """What a pasted or dropped input is."""

    TEXT = "text"
    PDF = "pdf"


def input_kind(data: str | bytes) -> InputKind:
    """Return ``PDF`` when the input starts with ``%PDF-``, else ``TEXT``."""
    head = data[: len(_PDF_MAGIC)]
    if isinstance(head, bytes):
        head = head.decode("latin-1")
    return InputKind.PDF if head == _PDF_MAGIC else InputKind.TEXT


@dataclass(frozen=True, slots=True)
class ParsedExports:
    """The parsed exports of one import; at least one is set.

    ``hero`` is the hero's name as written (the same in both exports) and
    ``deck_link`` the text export's deck id, ``None`` without one. The PDF's
    page-1 personal data is never kept: the parsed export drops it.
    """

    text: FabraryTextExport | None
    pdf: FabraryPdfExport | None
    hero: str
    deck_link: str | None


def _fail(source: str, problems: Iterable[str], advice: str) -> NoReturn:
    found = tuple(problems)
    lines = "\n".join(f"- {problem}" for problem in found)
    msg = f"The {source} can't be imported:\n{lines}\n{advice}"
    raise ImportFailedError(msg, found)


def _decode(data: str | bytes) -> str:
    if isinstance(data, str):
        return data
    for encoding in _TEXT_ENCODINGS:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    msg = "The text export can't be read as text; copy it again from Fabrary."
    raise ImportFailedError(msg)


def _parse_text(data: str | bytes, database: CardDatabase) -> FabraryTextExport:
    if input_kind(data) is InputKind.PDF:
        msg = (
            "The text export slot holds a PDF; give the PDF as the PDF export "
            "and copy the text export again."
        )
        raise ImportFailedError(msg)
    try:
        export = parse_text_export(_decode(data))
        check_cards(export, database)
    except FabraryTextError as error:
        _fail("text export", error.errors, _TEXT_ADVICE)
    return export


def _parse_pdf(data: bytes | Path) -> FabraryPdfExport:
    if not isinstance(data, Path) and input_kind(data) is not InputKind.PDF:
        msg = "The PDF export is not a PDF file; export the PDF again from Fabrary."
        raise ImportFailedError(msg)
    try:
        return parse_pdf_export(data)
    except FabraryPdfError as error:
        _fail("PDF export", error.errors, _PDF_ADVICE)
    except OSError as error:
        msg = f"The PDF export can't be read ({error}); export it again."
        raise ImportFailedError(msg) from error


def parse_exports(
    database: CardDatabase,
    text: str | bytes | None = None,
    pdf: bytes | Path | None = None,
) -> ParsedExports:
    """Parse a text export, a PDF export or both (at least one).

    The text export is checked against the card database (``check_cards``).
    With both, their decklists must agree (``compare_decklists``).

    Raises:
        ImportFailedError: nothing given, a parse failure, an unknown card, or
            exports that differ (new exports of both are needed).

    """
    if text is None and pdf is None:
        msg = "Nothing to import: give a text export, a PDF export or both."
        raise ImportFailedError(msg)
    text_export = None if text is None else _parse_text(text, database)
    pdf_export = None if pdf is None else _parse_pdf(pdf)
    if text_export is not None and pdf_export is not None:
        comparison = compare_decklists(pdf_export, text_export)
        if not comparison.matches:
            _fail("exports", comparison.messages(), _MISMATCH_ADVICE)
    if text_export is not None:
        return ParsedExports(
            text=text_export,
            pdf=pdf_export,
            hero=text_export.hero,
            deck_link=text_export.deck_link,
        )
    if pdf_export is None:  # unreachable: one input is always given
        msg = "Nothing to import: give a text export, a PDF export or both."
        raise ImportFailedError(msg)
    return ParsedExports(
        text=None, pdf=pdf_export, hero=pdf_export.hero, deck_link=None
    )


def parse_inputs(database: CardDatabase, *inputs: str | bytes) -> ParsedExports:
    """Parse the contents of one import box: one or two inputs, any order.

    Each input is told apart by content (``input_kind``); one of each kind at
    most.

    Raises:
        ImportFailedError: as ``parse_exports``, or two inputs of one kind.

    """
    text: list[str | bytes] = []
    pdf: list[bytes] = []
    for data in inputs:
        if input_kind(data) is InputKind.TEXT:
            text.append(data)
        elif isinstance(data, bytes):
            pdf.append(data)
        else:
            msg = "A PDF was pasted as text; drop the PDF file itself instead."
            raise ImportFailedError(msg)
    if len(text) > 1 or len(pdf) > 1:
        msg = "Give at most one text export and one PDF export."
        raise ImportFailedError(msg)
    return parse_exports(
        database, text=text[0] if text else None, pdf=pdf[0] if pdf else None
    )


def build_deck(
    database: CardDatabase,
    parsed: ParsedExports,
    previous: DeckList | None = None,
) -> ImportedDeck:
    """Build the deck, inferring or carrying over the main/side split.

    ``previous`` is the target deck's last approved decklist. It is used only
    for a text-only import (a text sync carries the split over); with a PDF
    the split is always inferred again.

    Raises:
        ImportFailedError: the exports can't be turned into a deck.

    """
    try:
        return deck_from_exports(
            database,
            text=parsed.text,
            pdf=parsed.pdf,
            previous=previous if parsed.pdf is None else None,
        )
    except FabraryDeckError as error:
        _fail("exports", error.errors, _BUILD_ADVICE)
