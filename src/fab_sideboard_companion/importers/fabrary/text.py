"""Parser for Fabrary's "copy as text" deck export (see ``docs/fabrary.md``).

The parser is pure: it knows nothing about card data. Whether a name exists, or
a missing color is ambiguous, is checked by ``check_cards``, which takes the
``CardDatabase``. Cards are classified by card data later, never by section.
"""

import re
from types import MappingProxyType
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

from fab_sideboard_companion.cards.database import UnknownCardError
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.deck_id import is_deck_id
from fab_sideboard_companion.domain.enums import Format, Pitch

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fab_sideboard_companion.cards.database import CardDatabase

PITCH_WORDS: Mapping[str, Pitch] = MappingProxyType(
    {
        "red": Pitch.RED,
        "yellow": Pitch.YELLOW,
        "blue": Pitch.BLUE,
        "purple": Pitch.PURPLE,
    }
)
"""Color words of card lines (matched case-insensitively). The text export
writes the pitch-4 card as ``1x Soul of Existence (purple)``; the PDF export
prints it with "(Blue)" or no color instead (see ``pdf.PURPLE_CARD_NAMES``)."""

FORMAT_NAMES: Mapping[str, Format] = MappingProxyType(
    {
        "classic constructed": Format.CC,
        "silver age": Format.SAGE,
        "cc": Format.CC,
        "sage": Format.SAGE,
    }
)
"""``Format:`` values (case-insensitive) and the format each stands for.

Confirmed against a real Silver Age export (tests/fixtures/fabrary/sage.txt).
"""

_LINK = re.compile(r"\bfabrary\.net/decks/([0-9A-Za-z]*)", re.IGNORECASE)
_HEADER = re.compile(r"(?P<key>name|hero|format)\s*:\s*(?P<value>.*)", re.IGNORECASE)
_CARD = re.compile(r"(?P<count>[0-9]+)\s*x\s+(?P<rest>\S.*)", re.IGNORECASE)
_COLOR = re.compile(r"(?P<name>.*\S)\s+\((?P<color>[^()]+)\)")
_BAD_HEADING = re.compile(r"[0-9]|.*\((?:red|yellow|blue)\)$", re.IGNORECASE)
_HEADINGS = frozenset({"arena cards", "deck cards"})
_LINE_PREFIX = re.compile(r"line (\d+):")
_MADE_WITH = "made with love at the fabrary"
_HEADER_KEYS = ("name", "hero", "format")


class FabraryTextError(ValueError):
    """A text export could not be parsed; ``errors`` lists every problem found."""

    def __init__(self, errors: list[str]) -> None:
        """Join the problems into the message."""
        self.errors = tuple(errors)
        super().__init__("; ".join(errors))


class CardLine(BaseModel):
    """One card of an export: its key, count and where it was listed.

    A key listed on several lines is merged: ``count`` is the sum, ``line`` and
    ``section`` are those of its first line.
    """

    model_config = ConfigDict(frozen=True, strict=True)

    key: CardKey
    count: int
    line: int
    section: str | None


class FabraryTextExport(BaseModel):
    """A parsed text export.

    ``hero`` is the hero's name as written (heroes are pitchless; resolve it
    through the card database). ``deck_link`` is the 26-character deck id, or
    ``None`` when the text has no footer link. ``warnings`` reports tolerated
    oddities, such as merged duplicate lines.
    """

    model_config = ConfigDict(frozen=True, strict=True)

    name: str
    hero: str
    hero_line: int
    format: Format
    deck_link: str | None
    lines: tuple[CardLine, ...]
    warnings: tuple[str, ...] = ()

    @property
    def cards(self) -> Mapping[CardKey, int]:
        """Return the whole decklist (main and side merged) as read-only counts."""
        return MappingProxyType({line.key: line.count for line in self.lines})


def parse_deck_link(text_or_url: str) -> str:
    """Return the first valid deck id (26-character ULID) of a Fabrary link.

    The link can be anywhere in the input, so a whole export works too. The id
    is returned upper-case.

    Raises:
        FabraryTextError: no ``fabrary.net/decks/<id>`` link, or a malformed id.

    """
    candidates = [found[1] for found in _LINK.finditer(text_or_url)]
    if not candidates:
        msg = "no Fabrary deck link (https://fabrary.net/decks/<id>) found"
        raise FabraryTextError([msg])
    for candidate in candidates:
        if is_deck_id(candidate.upper()):
            return candidate.upper()
    msg = (
        f"malformed deck id {candidates[0]!r} in Fabrary link: expected 26 "
        "letters and digits (e.g. 01ARZ3NDEKTSV4RRFFQ69G5FAV)"
    )
    raise FabraryTextError([msg])


def split_color(rest: str) -> tuple[str, Pitch]:
    """Split ``"Name (red)"`` into name and pitch; no known color is white.

    Colors are matched case-insensitively (the PDF export capitalizes them).
    """
    match = _COLOR.fullmatch(rest)
    if match and match["color"].casefold() in PITCH_WORDS:
        return match["name"], PITCH_WORDS[match["color"].casefold()]
    return rest, Pitch.WHITE


class _Parser:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.headers: dict[str, tuple[int, str]] = {}
        self.cards: dict[CardKey, CardLine] = {}
        self.link: str | None = None
        self.section: str | None = None
        self.unparsable = False

    def header(self, number: int, key: str, value: str) -> None:
        if key in self.headers:
            self.errors.append(f"line {number}: duplicate {key.title()}: line")
        else:
            self.headers[key] = (number, value.strip())

    def card(self, number: int, count: int, rest: str) -> None:
        name, pitch = split_color(rest.strip())
        if count < 1:
            self.errors.append(f"line {number}: count must be at least 1: {rest!r}")
            return
        key = CardKey(name, pitch)
        first = self.cards.get(key)
        if first is None:
            self.cards[key] = CardLine(
                key=key, count=count, line=number, section=self.section
            )
            return
        self.warnings.append(
            f"line {number}: {key} is listed again (first on line "
            f"{first.line}); counts merged"
        )
        self.cards[key] = first.model_copy(update={"count": first.count + count})

    def footer(self, number: int, text: str) -> None:
        try:
            deck_id = parse_deck_link(text)
        except FabraryTextError as error:
            self.errors.append(f"line {number}: {error}")
            return
        if self.link is None:
            self.link = deck_id
        elif self.link != deck_id:
            self.errors.append(f"line {number}: a second, different deck link")

    def heading(self, number: int, line: str) -> None:
        if _BAD_HEADING.match(line):
            self.unparsable = True
            self.errors.append(f"line {number}: cannot parse {line!r}")
            return
        if line.casefold() not in _HEADINGS:
            self.warnings.append(f"line {number}: unknown section heading {line!r}")
        self.section = line

    def run(self, text: str) -> None:
        lines = text.lstrip("\ufeff").splitlines()
        for index, raw in enumerate(lines):
            number, line = index + 1, raw.strip()
            if not line or line.casefold() == _MADE_WITH:
                continue
            if header := _HEADER.fullmatch(line):
                self.header(number, header["key"].casefold(), header["value"])
            elif _LINK.search(line):
                self.footer(number, line)
            elif card := _CARD.fullmatch(line):
                self.card(number, int(card["count"]), card["rest"])
            elif self._is_heading(lines, index):
                self.heading(number, line)
            else:
                self.unparsable = True
                self.errors.append(f"line {number}: cannot parse {line!r}")

    @staticmethod
    def _is_heading(lines: list[str], index: int) -> bool:
        """Return whether a line is a heading: after a blank or header line.

        A heading is followed directly by a card line. Anything looser would
        swallow a mistyped card line as a heading.
        """
        before = lines[index - 1].strip() if index else ""
        after = lines[index + 1].strip() if index + 1 < len(lines) else ""
        return (
            not before or _HEADER.fullmatch(before) is not None
        ) and _CARD.fullmatch(after) is not None


def _error_order(error: str) -> tuple[int, int]:
    """Sort errors by line number; those without a line come last."""
    match = _LINE_PREFIX.match(error)
    return (0, int(match[1])) if match else (1, 0)


def _check_headers(parser: _Parser) -> Format | None:
    """Report missing or empty headers and an unknown format; return the format."""
    for key in _HEADER_KEYS:
        if key not in parser.headers:
            parser.errors.append(f"missing {key.title()}: line")
        elif not parser.headers[key][1]:
            number = parser.headers[key][0]
            parser.errors.append(f"line {number}: empty {key.title()}")
    number, value = parser.headers.get("format", (0, ""))
    if not value:
        return None
    fmt = FORMAT_NAMES.get(value.casefold())
    if fmt is None:
        parser.errors.append(
            f"line {number}: unknown format {value!r} (expected Classic "
            "Constructed or Silver Age)"
        )
    return fmt


def parse_text_export(text: str) -> FabraryTextExport:
    """Parse a Fabrary text export.

    Blank lines, unknown section headings (a line after a blank line and right
    before a card line), CRLF line endings and surrounding whitespace are
    tolerated. A card listed on several lines is merged and reported in
    ``warnings``.

    Raises:
        FabraryTextError: every problem found, each naming its line number
            (unparsable line, count below 1, unknown format, duplicate or
            missing header, bad deck link, no cards).

    """
    parser = _Parser()
    parser.run(text)
    fmt = _check_headers(parser)
    if not parser.cards and not parser.unparsable:
        parser.errors.append("no card lines found")
    if parser.errors or fmt is None:
        raise FabraryTextError(sorted(parser.errors, key=_error_order))
    return FabraryTextExport(
        name=parser.headers["name"][1],
        hero=parser.headers["hero"][1],
        hero_line=parser.headers["hero"][0],
        format=fmt,
        deck_link=parser.link,
        lines=tuple(parser.cards.values()),
        warnings=tuple(parser.warnings),
    )


def _hero_error(export: FabraryTextExport, database: CardDatabase) -> str | None:
    where = f"line {export.hero_line}: hero {export.hero!r}"
    try:
        versions = database.by_name(export.hero)
    except UnknownCardError as error:
        return f"line {export.hero_line}: {error}"
    heroes = [card for card in versions if card.is_hero and not card.is_back_face]
    if not heroes:
        return f"{where} is not a hero"
    if heroes[0].key.name != export.hero:
        return f"{where} is not spelled like the card: did you mean {heroes[0].key.name!r}?"
    return None


def _card_error(line: CardLine, database: CardDatabase) -> str | None:
    if line.key in database:
        return None
    where = f"line {line.line}:"
    try:
        versions = database.by_name(line.key.name)
    except UnknownCardError as error:
        return f"{where} {error}"
    real = versions[0].key.name
    if real != line.key.name and CardKey(real, line.key.pitch) in database:
        return (
            f"{where} {line.key.name!r} is not spelled like the card: did you "
            f"mean {CardKey(real, line.key.pitch)}?"
        )
    have = ", ".join(str(card.key) for card in versions)
    if line.key.pitch is Pitch.WHITE and all(
        card.key.pitch is not Pitch.WHITE for card in versions
    ):
        return (
            f"{where} {line.key.name!r} has no color but exists only in "
            f"pitched versions (ambiguous; one of: {have})"
        )
    return f"{where} unknown card {line.key} (known: {have})"


def check_cards(export: FabraryTextExport, database: CardDatabase) -> None:
    """Check the hero and every card line against the card database.

    Reports an unknown hero or one that is not a hero, unknown names (with
    suggestions), spelling or case differences (with the card's real name) and
    ambiguous lines: a card with no color that only exists in pitched versions.
    A color the card does not have is reported with the versions it does have.

    Raises:
        FabraryTextError: every problem found, each naming its line number.

    """
    found = [_hero_error(export, database)]
    found += [_card_error(line, database) for line in export.lines]
    errors = [error for error in found if error]
    if errors:
        raise FabraryTextError(errors)
