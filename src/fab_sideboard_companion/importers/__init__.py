"""Fabrary import facade: parse the exports, then build a deck.

One import box takes a card list txt, a decklist registration pdf or both, told apart by
content (``input_kind``). The UI works in two steps so the sync target can be
picked in between: ``parse_exports`` (or ``parse_inputs``), pick the target,
then ``build_deck``. Every problem becomes ``ImportFailedError``.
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
    deck_name_from_file_name,
    parse_pdf_export,
)
from fab_sideboard_companion.importers.fabrary.text import (
    FabraryTextError,
    FabraryTextExport,
    check_cards,
    parse_text_export,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from typing import NoReturn

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.enums import Format
    from fab_sideboard_companion.domain.hero_names import HeroNicknames

__all__ = [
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
_PDF_SCAN = 1024
_UTF16_BOMS = (b"\xff\xfe", b"\xfe\xff")
_MARKS = "﻿ \t\r\n\x00"
_MARK_BYTES = b"\xef\xbb\xbf\xff\xfe \t\r\n\x00"
_TEXT_ADVICE = 'Copy the card list again from Fabrary ("Copy card list"), or fix the lines named above.'
_PDF_ADVICE = (
    'Print the registration sheet again from Fabrary ("Print registration sheet").'
)
_MISMATCH_ADVICE = (
    "The card list txt and the decklist registration pdf differ, so they may be of different decks or "
    "versions. Copy the card list and print the registration sheet again from the same deck version."
)
_UNKNOWN_CARD = "not in the card data"
_PDF_UNKNOWN_ADVICE = (
    "A card named above is not in the card data yet. Wait for updated card "
    "data, or remove the card on Fabrary and print the registration sheet again."
)
_PDF_BUILD_ADVICE = (
    "Print the registration sheet again from Fabrary, or fix what is named above."
)
_BUILD_ADVICE = "Fix the lines named above, or copy the card list and print the registration sheet again from Fabrary."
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


class InputKind(StrEnum):
    """What a pasted or dropped input is."""

    TEXT = "text"
    PDF = "pdf"


def _strip_marks(data: str | bytes) -> str | bytes:
    """Return the input without leading BOMs and whitespace."""
    if isinstance(data, str):
        return data.lstrip(_MARKS)
    return data.lstrip(_MARK_BYTES)


def _is_blank(data: str | bytes) -> bool:
    return not _strip_marks(data)


def input_kind(data: str | bytes) -> InputKind:
    """Return ``PDF`` when ``%PDF-`` starts the input, else ``TEXT``.

    A BOM and whitespace before it are ignored, and the marker may sit
    anywhere in the first 1024 bytes (as PDF readers allow).
    """
    head = _strip_marks(data)[:_PDF_SCAN]
    if isinstance(head, bytes):
        head = head.decode("latin-1")
    return InputKind.PDF if _PDF_MAGIC in head else InputKind.TEXT


@dataclass(frozen=True, slots=True)
class ParsedExports:
    """The parsed exports of one import; at least one is set.

    ``hero`` is the hero's name as written (the same in both exports; for a
    hero the PDF prints as an image, the resolved card's name) and
    ``hero_key`` the hero card it resolves to; ``deck_link`` is the text
    export's deck id, ``None`` without one. ``format`` is the stated format,
    else the one inferred from the hero, else (a hero legal in CC and LL) from
    the matchup heroes, ``None`` when the user has to pick it from
    ``format_options`` (else ``()``). ``pdf_deck_name`` is Fabrary's deck
    name read from the decklist registration pdf's file name
    (``deck_name_from_file_name``), ``None`` without one. The PDF's page-1
    personal data is never kept: the parsed export drops it.
    """

    text: FabraryTextExport | None
    pdf: FabraryPdfExport | None
    hero: str
    deck_link: str | None
    hero_key: CardKey
    format: Format | None
    format_options: tuple[Format, ...]
    pdf_deck_name: str | None = None

    @property
    def stated_format(self) -> Format | None:
        """Return the format the exports state: the card list txt's, else None.

        A decklist registration pdf states none (a registration-pdf-only import infers it from the hero, which
        is not "stated").
        """
        return None if self.text is None else self.text.format


def _fail(source: str, problems: Iterable[str], advice: str) -> NoReturn:
    found = tuple(problems)
    lines = "\n".join(f"- {problem}" for problem in found)
    msg = f"The {source} can't be imported:\n{lines}\n{advice}"
    raise ImportFailedError(msg, found)


def _decode(data: str | bytes) -> str:
    if isinstance(data, bytes):
        text = None
        encodings = ("utf-16",) if data.startswith(_UTF16_BOMS) else _TEXT_ENCODINGS
        for encoding in encodings:
            try:
                text = data.decode(encoding)
            except UnicodeDecodeError:
                continue
            break
        if text is None:
            msg = "The card list txt can't be read as text; save it as UTF-8."
            raise ImportFailedError(msg)
    else:
        text = data
    if "\x00" in text:
        msg = "The card list txt is not plain text; save the text as UTF-8 or paste it."
        raise ImportFailedError(msg)
    return text


def _parse_text(data: str | bytes, database: CardDatabase) -> FabraryTextExport:
    if _is_blank(data):
        msg = "The card list txt is empty; copy it again from Fabrary."
        raise ImportFailedError(msg)
    if input_kind(data) is InputKind.PDF:
        msg = (
            "The card list txt slot holds a PDF; give the PDF as the decklist registration pdf "
            "and copy the card list txt again."
        )
        raise ImportFailedError(msg)
    try:
        export = parse_text_export(_decode(data))
        check_cards(export, database)
    except FabraryTextError as error:
        _fail("card list txt", error.errors, _TEXT_ADVICE)
    return export


def _parse_pdf(data: bytes | Path) -> FabraryPdfExport:
    if isinstance(data, str):
        msg = "A PDF was pasted as text; drop the PDF file itself instead."
        raise ImportFailedError(msg)
    if not isinstance(data, Path) and input_kind(data) is not InputKind.PDF:
        msg = 'The decklist registration pdf is not a PDF file; print it again from Fabrary ("Print registration sheet").'
        raise ImportFailedError(msg)
    try:
        return parse_pdf_export(data)
    except FabraryPdfError as error:
        _fail("decklist registration pdf", error.errors, _PDF_ADVICE)
    except OSError as error:
        reason = error.strerror or type(error).__name__
        msg = f"The PDF file can't be read ({reason}); check that it can be opened."
        raise ImportFailedError(msg) from error


def _attempt[T](parse: Callable[[], T]) -> T | ImportFailedError:
    try:
        return parse()
    except ImportFailedError as error:
        return error


def _dry_build(
    database: CardDatabase,
    text: FabraryTextExport | None,
    pdf: FabraryPdfExport | None,
    nicknames: HeroNicknames | None,
) -> ImportedDeck:
    """Build once without a previous deck so input errors surface at parse."""
    try:
        return deck_from_exports(database, text=text, pdf=pdf, nicknames=nicknames)
    except FabraryDeckError as error:
        if text is not None and pdf is not None:
            _fail("exports", error.errors, _BUILD_ADVICE)
        if text is not None:
            _fail("card list txt", error.errors, _TEXT_ADVICE)
        advice = _PDF_BUILD_ADVICE
        if any(_UNKNOWN_CARD in problem for problem in error.errors):
            advice = _PDF_UNKNOWN_ADVICE
        _fail("decklist registration pdf", error.errors, advice)


def parse_exports(
    database: CardDatabase,
    text: str | bytes | None = None,
    pdf: bytes | Path | None = None,
    *,
    pdf_file_name: str | None = None,
    nicknames: HeroNicknames | None = None,
) -> ParsedExports:
    """Parse a card list txt, a decklist registration pdf or both (at least one).

    ``pdf_file_name`` is the decklist registration pdf's file name; it gives
    ``ParsedExports.pdf_deck_name`` (ignored without a PDF). ``nicknames`` are the
    app-wide hero nicknames, which help read the matchup names that infer the
    format of a registration pdf alone (``inferred_format``).

    Parsing validates fully: the card list txt is checked against the card
    database (``check_cards``), with both their decklists must agree
    (``compare_decklists``), and a trial build (``deck_from_exports`` without
    a previous deck) finds unknown sheet cards, an unusable hero and bad
    matchup lines. After it ``build_deck`` can only fail on problems with the
    previous deck. Errors of both exports are reported together.

    Raises:
        ImportFailedError: nothing given, a parse failure, an unknown card,
            exports that differ (new exports of both are needed), or a deck
            the exports can't make.

    """
    parsed_text = (
        None if text is None else _attempt(lambda: _parse_text(text, database))
    )
    parsed_pdf = None if pdf is None else _attempt(lambda: _parse_pdf(pdf))
    failures = [
        found
        for found in (parsed_text, parsed_pdf)
        if isinstance(found, ImportFailedError)
    ]
    if failures:
        reasons = "\n".join(failure.reason for failure in failures)
        problems = tuple(p for failure in failures for p in failure.problems)
        raise ImportFailedError(reasons, problems)
    match parsed_text, parsed_pdf:
        case FabraryTextExport() as text_export, FabraryPdfExport() as pdf_export:
            comparison = compare_decklists(pdf_export, text_export)
            if not comparison.matches:
                _fail("exports", comparison.messages(), _MISMATCH_ADVICE)
            hero, link = text_export.hero, text_export.deck_link
        case FabraryTextExport() as text_export, None:
            pdf_export = None
            hero, link = text_export.hero, text_export.deck_link
        case None, FabraryPdfExport() as pdf_export:
            text_export = None
            hero, link = pdf_export.hero, None  # "" for a hero image: set below
        case _:
            msg = "Nothing to import: give a card list txt, a decklist registration pdf or both."
            raise ImportFailedError(msg)
    built = _dry_build(database, text_export, pdf_export, nicknames)
    return ParsedExports(
        text=text_export,
        pdf=pdf_export,
        hero=hero or built.decklist.hero.name,
        deck_link=link,
        hero_key=built.decklist.hero,
        format=built.format,
        format_options=built.format_options,
        pdf_deck_name=(
            None
            if pdf_export is None or pdf_file_name is None
            else deck_name_from_file_name(pdf_file_name)
        ),
    )


def parse_inputs(
    database: CardDatabase,
    *inputs: str | bytes,
    pdf_file_name: str | None = None,
    nicknames: HeroNicknames | None = None,
) -> ParsedExports:
    """Parse the contents of one import box: one or two inputs, any order.

    Each input is told apart by content (``input_kind``); one of each kind at
    most. Empty inputs (a blank paste box) are skipped. ``pdf_file_name`` is
    the PDF's file name and ``nicknames`` the app-wide hero nicknames
    (``parse_exports``).

    Raises:
        ImportFailedError: as ``parse_exports``, or two inputs of one kind.

    """
    text: list[str | bytes] = []
    pdf: list[bytes] = []
    for data in inputs:
        if _is_blank(data):
            continue
        if input_kind(data) is InputKind.TEXT:
            text.append(data)
        elif isinstance(data, bytes):
            pdf.append(data)
        else:
            msg = "A PDF was pasted as text; drop the PDF file itself instead."
            raise ImportFailedError(msg)
    if len(text) > 1 or len(pdf) > 1:
        msg = "Give at most one card list txt and one decklist registration pdf."
        raise ImportFailedError(msg)
    return parse_exports(
        database,
        text=text[0] if text else None,
        pdf=pdf[0] if pdf else None,
        pdf_file_name=pdf_file_name,
        nicknames=nicknames,
    )


def build_deck(
    database: CardDatabase,
    parsed: ParsedExports,
    previous: DeckList | None = None,
    *,
    keep_split: bool = False,
    fmt: Format | None = None,
) -> ImportedDeck:
    """Build the deck, inferring or carrying over the main/side split.

    ``previous`` is the target deck's last approved decklist. A card-list-txt-only
    import carries its split over; with a PDF the split is inferred again
    from the matchups, unless ``keep_split`` (the deck's PDF split mode is
    ``KEEP``) carries ``previous`` over as a card list txt sync does. The PDF has
    passed the same checks at parse either way. The default loadout is not
    derived here (``derive_default`` with the deck's stored choice does that).
    ``fmt`` is the format of a decklist registration pdf alone
    (``deck_from_exports``).

    Raises:
        ImportFailedError: the exports can't be turned into a deck (after
            ``parse_exports`` only problems with ``previous`` remain).
        ValueError: ``keep_split`` without ``previous``.

    """
    try:
        return deck_from_exports(
            database,
            text=parsed.text,
            pdf=parsed.pdf,
            previous=previous if parsed.pdf is None or keep_split else None,
            keep_split=keep_split,
            fmt=fmt,
        )
    except FabraryDeckError as error:
        _fail("exports", error.errors, _BUILD_ADVICE)
