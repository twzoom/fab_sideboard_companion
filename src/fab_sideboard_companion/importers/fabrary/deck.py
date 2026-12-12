"""Turn parsed Fabrary exports into a ``DeckList`` (``docs/fabrary.md``).

Input is a card list txt, a decklist registration pdf, or both (the caller has already checked
that both list the same cards, ``compare_decklists``). Every card is resolved
through the card database; the PDF sheet's "white or red" column and names cut
short with "..." are resolved by card data (``resolve_sheet_line``).

Main vs sideboard is inferred from the PDF's matchups: a card a matchup adds was
in the sideboard (side = the most copies any one matchup adds), and the matchup
sizes cross-check the result. A loadout card no matchup touches that rivals a
cut one for a one-item zone is sideboard too (``_side_rival_equipment``).
Without a PDF everything is main, or, for a text sync (or a decklist
registration pdf sync of a deck that keeps its split, ``keep_split``), the
previous split carries over. Cards then go to zones by card data.
"""

from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING, TypedDict, Unpack

from fab_sideboard_companion.cards.database import UnknownCardError
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import EquipZone, Format, Pitch
from fab_sideboard_companion.domain.hero_names import HeroNicknames
from fab_sideboard_companion.domain.loadout import (
    NeedsChoice,
    derive_default,
    is_loadout_item,
)
from fab_sideboard_companion.importers.fabrary.matchups import suggest_plan
from fab_sideboard_companion.importers.fabrary.name_images import (
    normalize_name,
    printed_as_text,
)
from fab_sideboard_companion.importers.fabrary.pdf import (
    ChangeAction,
    MatchupChange,
    SheetColumn,
    split_change_color,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card, CardKey
    from fab_sideboard_companion.importers.fabrary.pdf import (
        FabraryMatchup,
        FabraryPdfExport,
        PdfCardLine,
        PicturedChange,
    )
    from fab_sideboard_companion.importers.fabrary.text import FabraryTextExport

FORMAT_TITLES: Mapping[Format, str] = MappingProxyType(
    {
        Format.CC: "Classic Constructed",
        Format.SAGE: "Silver Age",
        Format.LL: "Living Legend",
    }
)
"""Format names as Fabrary writes them, for messages."""

MAX_ROTATED_HEROES = 3
"""Most matchup heroes that are Living Legend only for a PDF-only deck to be
Classic Constructed (owner decision). Classic Constructed is by far the most
popular format, so a deck that could be CC probably is. At most 3 heroes have
rotated into Living Legend in a single weekend, so a CC deck may still hold
plans for up to 3 heroes that are no longer CC-legal; the heroes that reached
Living Legend tend to be the strongest, so an LL deck has plans for many."""

_ELLIPSES = ("...", "…")
_MAX_LISTED = 5
_MISSING_HINT = (
    "it is not in the card data (a card from a newer set can't be "
    "imported until the card data is updated)"
)
_TEXT_TOO = (
    "import the card list txt together with the decklist registration pdf (Fabrary prints a name with "
    "letters its PDF font lacks, such as 'ō', as an image)"
)
_NOTE_HINT = (
    "if this line is really the start of the matchup's note (a note starting "
    "with '+Nx' or '-Nx' reads as a change line), reword the note in Fabrary "
    "and print the registration sheet again"
)


class FabraryDeckError(ValueError):
    """The exports can't be turned into a deck; ``errors`` lists every problem.

    Each error names where it was found: ``line N:`` (card list txt), ``page N,
    line M:`` (PDF sheet), ``matchup 'X':`` (PDF matchup) or ``hero 'X'``.
    """

    def __init__(self, errors: list[str]) -> None:
        """Join the problems into the message."""
        self.errors = tuple(errors)
        super().__init__("; ".join(errors))


class FormatChoice(TypedDict, total=False):
    """The optional ``fmt`` keyword of a build or a sync stage."""

    fmt: Format | None
    """The format of a decklist registration pdf alone: the sync target deck's, or
    the user's pick; ignored when the exports leave no choice open."""


class BuildChoice(FormatChoice, total=False):
    """The optional keywords of ``deck_from_exports``: ``fmt`` and the nicknames."""

    nicknames: HeroNicknames | None
    """The app-wide hero nicknames, to read the matchup names that infer the
    format (``inferred_format``); none when left out."""


class SplitNoteKind(StrEnum):
    """What a ``SplitNote`` reports about the main/side split."""

    UNUSED_SIDEBOARD = "unused_sideboard"
    """The matchup sizes say ``count`` sideboard deck cards are never brought
    in; they look like main cards, so the user has to mark them."""
    SIZE_MISMATCH = "size_mismatch"
    """The matchup sizes don't give one default size that fits the split."""
    NEW_CARD = "new_card"
    """Card list txt sync: ``key`` was not in the previous decklist; it starts in main."""
    COUNT_CHANGED = "count_changed"
    """Card list txt sync: ``key``'s copies changed; sideboard copies are kept as far as
    possible and the difference goes to (or comes from) main."""


@dataclass(frozen=True, slots=True)
class SplitNote:
    """Something about the inferred or carried-over split the user should check.

    ``key`` is set for the per-card kinds, ``count`` is the copies concerned:
    the gap for ``UNUSED_SIDEBOARD``, the new total for ``NEW_CARD`` and
    ``COUNT_CHANGED``, 0 for ``SIZE_MISMATCH``.
    """

    kind: SplitNoteKind
    message: str
    key: CardKey | None = None
    count: int = 0


@dataclass(frozen=True, slots=True)
class UnsidedReport:
    """Main deck cards that may be sideboard cards no matchup brings in.

    The PDF doesn't mark the sideboard, so such a card is inferred as main.
    ``default_size`` is the default deck size all matchups agree on and
    ``surplus`` how many deck cards main holds beyond it; both ``None`` when
    the sizes disagree or a matchup lost a line, so no number is claimed.
    ``cards`` are the main deck cards (copies in main) no matchup adds or cuts,
    sorted; loadout equipment and weapons are left out (the matchups don't
    tell), deck equipment is a deck card. The two need not match: the surplus
    may also hold copies of cards a matchup mentions, and an unmentioned card
    may be a real main card.
    """

    surplus: int | None
    default_size: int | None
    cards: tuple[tuple[CardKey, int], ...]


@dataclass(frozen=True, slots=True)
class ImportedDeck:
    """A deck built from Fabrary exports, before the user confirms the split.

    ``format`` is ``None`` when the exports leave it open (registration pdf only,
    no ``fmt`` given, a hero legal in several formats or none, and the matchup
    heroes don't tell, ``inferred_format``); then ``format_options`` holds the
    formats to pick from, else it is ``()``.
    ``decklist`` holds the imported split (main equipment stays in
    ``default_loadout``; the caller derives the default loadout with
    ``derive_default`` and the deck's stored choice). ``deck_link`` is the
    card list txt's deck id, else ``None``. ``warnings`` holds the exports'
    warnings, then this step's (dropped tokens, ...). ``matchups`` are the
    PDF's matchups in PDF order, resolved as the split inference sees them
    (real card keys, pictured and cut names resolved into ``changes``,
    Demi-Hero lines dropped, ``pictured`` empty), also with ``keep_split``;
    ``()`` without a PDF. ``unsided`` is set only for a split inferred from
    matchups, when there is something to report (``UnsidedReport``).
    The main deck is not size-checked.
    """

    decklist: DeckList
    name: str
    format: Format | None
    deck_link: str | None
    split_notes: tuple[SplitNote, ...] = ()
    warnings: tuple[str, ...] = ()
    matchups: tuple[FabraryMatchup, ...] = ()
    format_options: tuple[Format, ...] = ()
    unsided: UnsidedReport | None = None


def _visible(name: str) -> str:
    """Return a printed name without its trailing dots."""
    for ellipsis in _ELLIPSES:
        name = name.removesuffix(ellipsis)
    return name


def _listed(names: Iterable[str]) -> str:
    items = sorted(names)
    shown = ", ".join(repr(name) for name in items[:_MAX_LISTED])
    more = len(items) - _MAX_LISTED
    return f"{shown}, and {more} more" if more > 0 else shown


def _fits(card: Card, column: SheetColumn) -> bool:
    """Whether a card version can be listed in a sheet column (by pitch)."""
    return card.key.pitch in column.pitches


def _kind_fits(card: Card, column: SheetColumn) -> bool:
    """Whether a card of this kind is listed in a sheet column.

    The equipment table holds equipment, weapons and Demi-Heroes; the pitch
    columns hold deck cards. Heroes, tokens and back faces are never listed.
    """
    if not card.counts_toward_decklist:
        return False
    if column is SheetColumn.EQUIPMENT:
        return card.is_equipment or card.is_weapon or card.is_demi_hero
    return card.counts_in_match_deck


def _pictured_versions(line: PdfCardLine, database: CardDatabase) -> list[Card]:
    """Return the versions of a card whose sheet name is drawn as an image.

    Fabrary draws a name its PDF font can't print (a letter outside
    Windows-1252) as an image. The candidates are such names with a version
    fitting the column by pitch and kind (``_kind_fits``); the OCR reading
    (``image_text``) must equal exactly one of them after ``normalize_name``.
    Never a guess: no reading, no match or several matches fail.

    Raises:
        FabraryDeckError: the image wasn't read, or the reading matches no
            candidate (maybe a card newer than the card data) or several.

    """
    what = (
        f"page {line.page}, line {line.line}: the card name in the {line.column} "
        "column is printed as an image"
    )
    if line.image_text is None:
        why = line.image_problem or "it was not read"
        msg = f"{what} that can't be read ({why}); {_TEXT_TOO}"
        raise FabraryDeckError([msg])
    reading = normalize_name(line.image_text)
    names = {
        card.key.name
        for card in database
        if not printed_as_text(card.key.name)
        and _fits(card, line.column)
        and _kind_fits(card, line.column)
        and normalize_name(card.key.name) == reading
    }
    if len(names) == 1:
        return database.by_name(names.pop())
    reads = f"{what} that reads {line.image_text!r}"
    if names:
        msg = f"{reads}, which matches several cards ({_listed(names)}); {_TEXT_TOO}"
    else:
        msg = (
            f"{reads}, which matches no known card (a card newer than the card "
            f"data?); {_TEXT_TOO}"
        )
    raise FabraryDeckError([msg])


def _sheet_versions(line: PdfCardLine, database: CardDatabase) -> list[Card]:
    """Return the versions of the line's card name: exact name, else prefix.

    A prefix only matches names with a version fitting the column, never back
    faces.

    Raises:
        FabraryDeckError: unknown name, or a cut name matching none or several.

    """
    where = f"page {line.page}, line {line.line}"
    if line.name_as_image:
        return _pictured_versions(line, database)
    try:
        return database.by_name(line.name)
    except UnknownCardError as error:
        if not line.truncated:
            raise FabraryDeckError([f"{where}: {error}; {_MISSING_HINT}"]) from None
    # The sheet prints a double-faced card's front face, never a back face.
    prefix = _visible(line.name)
    names = {
        card.key.name
        for card in database
        if card.key.name.startswith(prefix)
        and _fits(card, line.column)
        and not card.is_back_face
    }
    if not names:
        msg = (
            f"{where}: {line.name!r} looks cut short, but no card name starts "
            f"with {prefix!r}; {_MISSING_HINT}"
        )
        raise FabraryDeckError([msg])
    if len(names) > 1:
        msg = (
            f"{where}: {line.name!r} looks cut short and could be any of "
            f"{_listed(names)}; import the card list txt too"
        )
        raise FabraryDeckError([msg])
    return database.by_name(names.pop())


def resolve_sheet_line(line: PdfCardLine, database: CardDatabase) -> CardKey:
    """Return the card key of a PDF sheet line, using card data.

    The name is matched exactly first (real names end in "..." too), then, for
    a name that may be cut (``truncated``), as the one card name starting with
    it (dots removed); a name drawn as an image (``name_as_image``) by its OCR
    reading (``_pictured_versions``). The column bounds the pitch; in the "white or red"
    column the one version, pitchless or red, that is not a token is taken.
    When every fitting version is a token, the one token is taken (routing
    drops it with a warning, as for a card list txt; owner decision).

    Raises:
        FabraryDeckError: unknown card, a cut name matching no or several
            names, or no or several versions fitting the column.

    """
    where = f"page {line.page}, line {line.line}"
    versions = _sheet_versions(line, database)
    fitting = [card for card in versions if _fits(card, line.column)]
    fitting = [card for card in fitting if not card.is_token] or fitting
    name = versions[0].key.name
    if len(fitting) == 1:
        return fitting[0].key
    have = ", ".join(str(card.key) for card in versions)
    if not fitting:
        msg = (
            f"{where}: {name!r} is listed in the {line.column} column, but has no "
            f"such version (versions: {have})"
        )
    else:
        msg = (
            f"{where}: {name!r} exists as {have}; the decklist registration pdf can't tell which "
            "(import the card list txt too)"
        )
    raise FabraryDeckError([msg])


def _text_counts(
    text: FabraryTextExport, database: CardDatabase, errors: list[str]
) -> Counter[CardKey]:
    """Count the text lines by card key (names matched by ``CardDatabase.find``)."""
    counts: Counter[CardKey] = Counter()
    for line in text.lines:
        try:
            card = database.find(line.key)
        except UnknownCardError as error:
            errors.append(f"line {line.line}: {error}; {_MISSING_HINT}")
            continue
        counts[card.key] += line.count
    return counts


def _real_change_keys(
    pdf: FabraryPdfExport, database: CardDatabase
) -> FabraryPdfExport:
    """Return ``pdf`` with matchup change keys spelled as the card data does.

    A name matching a card only loosely (``CardDatabase.find``: case, accents,
    quotes, hyphens) takes the card's key; unknown names stay (checked later).
    """

    def real(change: MatchupChange) -> MatchupChange:
        try:
            key = database.find(change.key).key
        except UnknownCardError:
            return change
        return change if key == change.key else change.model_copy(update={"key": key})

    matchups = tuple(
        matchup.model_copy(update={"changes": tuple(map(real, matchup.changes))})
        for matchup in pdf.matchups
    )
    return pdf.model_copy(update={"matchups": matchups})


def _pictured_key(
    change: PicturedChange, matchup: FabraryMatchup, totals: Mapping[CardKey, int]
) -> CardKey:
    """Return the decklist card a change line's name image reads as.

    The reading must equal, after ``normalize_name``, exactly one decklist name
    that the PDF font can't print and that has the line's pitch (the color
    word or dots; a reading ending in a color word gives the pitch when the
    line has none). Never a guess.

    Raises:
        FabraryDeckError: the image wasn't read, or the reading matches no
            decklist card of that pitch or several.

    """
    what = (
        f"{change.where}: matchup {matchup.name!r}: change line {change.text!r}: "
        "the card name is printed as an image"
    )
    if change.image_text is None:
        why = change.image_problem or "it was not read"
        raise FabraryDeckError([f"{what} that can't be read ({why})"])
    name, pitch = change.image_text, change.pitch
    colorless, colored = split_change_color(name)
    if colorless != name and pitch is Pitch.WHITE:
        name, pitch = colorless, colored
    reading = normalize_name(name)
    keys = {
        key
        for key in totals
        if key.pitch is pitch
        and not printed_as_text(key.name)
        and normalize_name(key.name) == reading
    }
    if len(keys) == 1:
        return keys.pop()
    reads = f"{what} that reads {change.image_text!r}"
    if keys:
        listed = _listed(str(key) for key in keys)
        raise FabraryDeckError(
            [f"{reads}, which matches several decklist cards ({listed})"]
        )
    msg = f"{reads}, which matches no decklist card of that pitch"
    raise FabraryDeckError([msg])


def _resolve_pictured(
    pdf: FabraryPdfExport, totals: Mapping[CardKey, int]
) -> FabraryPdfExport:
    """Return ``pdf`` with its pictured change lines resolved to ordinary changes.

    A line that can't be resolved is left out with a warning on its matchup.
    """
    matchups = []
    for matchup in pdf.matchups:
        changes = list(matchup.changes)
        warnings = list(matchup.warnings)
        for pictured in matchup.pictured:
            try:
                key = _pictured_key(pictured, matchup, totals)
            except FabraryDeckError as error:
                warnings.extend(_left_out(problem) for problem in error.errors)
                continue
            changes.append(
                MatchupChange(key=key, count=pictured.count, action=pictured.action)
            )
        matchups.append(
            matchup.model_copy(
                update={
                    "changes": tuple(changes),
                    "pictured": (),
                    "warnings": tuple(warnings),
                }
            )
        )
    return pdf.model_copy(update={"matchups": tuple(matchups)})


def _left_out(problem: str) -> str:
    return f"{problem}; the line is left out"


def _resolve_cut_changes(
    pdf: FabraryPdfExport, database: CardDatabase, totals: Mapping[CardKey, int]
) -> FabraryPdfExport:
    """Return ``pdf`` with change names cut short by "..." resolved to decklist cards.

    Fabrary cuts a long name on a change line ("Time Flies When You're
    Havi... (red)"). A name that ends in dots and that ``_real_change_keys``
    did not match (a real name such as "And Again..." is matched there) is
    the one decklist card whose name starts with the visible prefix (as
    ``_sheet_versions`` does for sheet names) and whose pitch is the line's.
    Plain prefix (trailing space kept) and exact pitch: no folding, never a
    guess. A cut purple name gets no ``PURPLE_CARD_NAMES`` mapping. A cut name
    matching no decklist card or several is left out with a warning.
    """
    matchups = []
    for matchup in pdf.matchups:
        changes = []
        errors: list[str] = []
        for change in matchup.changes:
            name = change.key.name
            if not name.endswith(_ELLIPSES) or _known(change.key, database):
                changes.append(change)
                continue
            prefix = _visible(name)
            keys = sorted(
                key
                for key in totals
                if key.name.startswith(prefix)
                and key.pitch is change.key.pitch
                and not database.get(key).is_back_face
            )
            where = f"matchup {matchup.name!r}: {_change_text(change)}"
            if len(keys) == 1:
                changes.append(change.model_copy(update={"key": keys[0]}))
                continue
            if keys:
                listed = _listed(str(key) for key in keys)
                errors.append(f"{where}: looks cut short and could be any of {listed}")
            else:
                errors.append(
                    f"{where}: looks cut short, but no card of the deck starts "
                    f"with {prefix!r}; {_NOTE_HINT}"
                )
        matchups.append(_dropping(matchup, changes, errors))
    return pdf.model_copy(update={"matchups": tuple(matchups)})


def _dropping(
    matchup: FabraryMatchup, changes: Iterable[MatchupChange], problems: list[str]
) -> FabraryMatchup:
    """Return ``matchup`` with ``changes`` and a warning per left-out line."""
    warnings = (*matchup.warnings, *map(_left_out, problems))
    return matchup.model_copy(update={"changes": tuple(changes), "warnings": warnings})


def _known(key: CardKey, database: CardDatabase) -> bool:
    """Return whether the card data knows ``key`` (exactly, or loosely)."""
    try:
        database.find(key)
    except UnknownCardError:
        return False
    return True


def _pdf_counts(
    pdf: FabraryPdfExport, database: CardDatabase, errors: list[str]
) -> Counter[CardKey]:
    counts: Counter[CardKey] = Counter()
    for line in pdf.lines:
        try:
            key = resolve_sheet_line(line, database)
        except FabraryDeckError as error:
            errors.extend(error.errors)
            continue
        counts[key] += line.count
    return counts


def _pictured_hero(pdf: FabraryPdfExport, database: CardDatabase) -> Card:
    """Return the hero card whose name the PDF's Hero field shows as an image.

    The candidates are hero cards whose names the PDF font can't print; the
    OCR reading must equal exactly one after ``normalize_name``. Never a guess.

    Raises:
        FabraryDeckError: the image wasn't read, or the reading matches no
            hero or several.

    """
    what = "page 1: the hero name is printed as an image"
    if pdf.hero_image_text is None:
        why = pdf.hero_image_problem or "it was not read"
        raise FabraryDeckError([f"{what} that can't be read ({why}); {_TEXT_TOO}"])
    reading = normalize_name(pdf.hero_image_text)
    names = {
        card.key.name
        for card in database
        if card.is_hero
        and not card.is_back_face
        and not printed_as_text(card.key.name)
        and normalize_name(card.key.name) == reading
    }
    if len(names) == 1:
        return _hero(names.pop(), "page 1", database)
    reads = f"{what} that reads {pdf.hero_image_text!r}"
    if names:
        msg = f"{reads}, which matches several heroes ({_listed(names)}); {_TEXT_TOO}"
    else:
        msg = f"{reads}, which matches no known hero; {_TEXT_TOO}"
    raise FabraryDeckError([msg])


def _hero(name: str, where: str, database: CardDatabase) -> Card:
    try:
        versions = database.by_name(name)
    except UnknownCardError as error:
        msg = f"{where}: hero {error}; {_MISSING_HINT}"
        raise FabraryDeckError([msg]) from None
    heroes = [card for card in versions if card.is_hero and not card.is_back_face]
    if not heroes:
        msg = f"{where}: {name!r} is not a hero"
        raise FabraryDeckError([msg])
    return heroes[0]


def hero_formats(hero: Card) -> tuple[Format, ...]:
    """Return the formats a hero is legal in, ignoring bans, in ``Format`` order.

    A SAGE-banned hero still means Silver Age.
    """
    return tuple(fmt for fmt in Format if hero.legality.get(fmt, False))


def format_options(hero: Card) -> tuple[Format, ...]:
    """Return the formats the user picks from for a registration-pdf-only import.

    ``()`` when the hero is legal in exactly one format (that is the deck's), the
    legal formats when several, every format when none.
    """
    legal = hero_formats(hero)
    if len(legal) == 1:
        return ()
    return legal or tuple(Format)


def inferred_format(
    hero: Card,
    matchups: Iterable[FabraryMatchup],
    database: CardDatabase,
    nicknames: HeroNicknames,
) -> Format | None:
    """Return the format the matchup heroes tell for a CC-or-LL hero, else ``None``.

    Only for a hero legal in exactly Classic Constructed and Living Legend and
    not banned in CC (a banned one keeps the picker), with at least one matchup.
    Each matchup name is read as in the matchup import (``suggest_plan``, over
    the heroes legal in either format, ``nicknames`` included); the heroes it
    resolves to count once however many matchups name them. A name that names
    no hero, or only a short name a CC and an LL-only hero share, counts nobody.
    At most ``MAX_ROTATED_HEROES`` heroes legal in Living Legend only: CC, else LL.
    """
    if hero_formats(hero) != (Format.CC, Format.LL) or hero.banned.get(Format.CC):
        return None
    names = [matchup.name for matchup in matchups]
    if not names:
        return None
    heroes = [
        card
        for card in database
        if card.is_hero
        and not card.is_back_face
        and (card.legality.get(Format.CC, False) or card.legality.get(Format.LL, False))
    ]
    rotated = {card.key for card in heroes if not card.legality.get(Format.CC, False)}
    named = {
        key
        for name in names
        for key in suggest_plan(name, heroes, nicknames=nicknames).heroes
    }
    return Format.CC if len(named & rotated) <= MAX_ROTATED_HEROES else Format.LL


def _format(
    hero: Card,
    text: FabraryTextExport | None,
    chosen: Format | None,
    inferred: Callable[[], Format | None],
) -> tuple[Format | None, tuple[Format, ...]]:
    """Return the deck's format, or ``None`` and the formats to pick it from.

    The card list txt's, else ``chosen``, else the hero's one legal format, else
    ``inferred()`` (the matchup heroes tell).
    """
    if text is not None:
        return text.format, ()
    if chosen is not None:
        return chosen, ()
    legal = hero_formats(hero)
    if len(legal) == 1:
        return legal[0], ()
    if (found := inferred()) is not None:
        return found, ()
    return None, format_options(hero)


def _change_text(change: MatchupChange) -> str:
    return f"'{change.action}{change.count}x {change.key}'"


def _checked(
    matchup: FabraryMatchup, totals: Mapping[CardKey, int], database: CardDatabase
) -> FabraryMatchup:
    """Return ``matchup`` with only the lines naming a sideboardable decklist card.

    Every other line is left out with a warning. A Demi-Hero is no move
    (``_without_demi_heroes``), so it only has to be known and in the decklist.
    """
    kept: list[MatchupChange] = []
    problems: list[str] = []
    for change in matchup.changes:
        where = f"matchup {matchup.name!r}: {_change_text(change)}"
        try:
            card = database.get(change.key)
        except UnknownCardError as error:
            problems.append(f"{where}: {error}; {_NOTE_HINT}")
            continue
        if change.key not in totals:
            problems.append(f"{where}: the card is not in the decklist; {_NOTE_HINT}")
        elif not card.sideboardable and not card.is_demi_hero:
            problems.append(f"{where}: the card can't be sideboarded")
        else:
            kept.append(change)
    return _dropping(matchup, kept, problems)


def _without_demi_heroes(
    matchups: Iterable[FabraryMatchup], database: CardDatabase
) -> tuple[FabraryMatchup, ...]:
    """Return the matchups without their Demi-Hero change lines.

    A Demi-Hero is always in the sideboard's Demi-Hero zone (owner decision):
    a matchup that adds or cuts one moves nothing, so the line gives no split
    evidence and no deck size effect. Only a card that is itself a Demi-Hero:
    a deck card that flips into one still moves. Known and in the decklist
    (``_check_changes``) before this.
    """
    return tuple(
        matchup.model_copy(
            update={
                "changes": tuple(
                    change
                    for change in matchup.changes
                    if not database.get(change.key).is_demi_hero
                )
            }
        )
        for matchup in matchups
    )


def _per_matchup(
    matchup: FabraryMatchup,
) -> tuple[Counter[CardKey], Counter[CardKey]]:
    adds: Counter[CardKey] = Counter()
    removes: Counter[CardKey] = Counter()
    for change in matchup.changes:
        target = adds if change.action is ChangeAction.ADD else removes
        target[change.key] += change.count
    return adds, removes


def _clamp(
    matchup: FabraryMatchup, action: ChangeAction, room: Mapping[CardKey, int]
) -> FabraryMatchup:
    """Return ``matchup`` with its ``action`` lines cut to ``room`` copies per key.

    A line beyond the room keeps what fits, with a warning (left out when
    nothing fits).
    """
    used: Counter[CardKey] = Counter()
    kept: list[MatchupChange] = []
    warnings = list(matchup.warnings)
    for change in matchup.changes:
        if change.action is not action:
            kept.append(change)
            continue
        fits = min(change.count, room[change.key] - used[change.key])
        used[change.key] += fits
        if fits == change.count:
            kept.append(change)
            continue
        verb, limit = (
            ("adds", "the decklist has")
            if action is ChangeAction.ADD
            else ("cuts", "the main deck can hold")
        )
        problem = (
            f"matchup {matchup.name!r}: {verb} {change.count}x {change.key}, but "
            f"{limit} {room[change.key]}; {_NOTE_HINT}"
        )
        if fits:
            kept.append(change.model_copy(update={"count": fits}))
            warnings.append(f"{problem}; {fits} kept")
        else:
            warnings.append(_left_out(problem))
    return matchup.model_copy(
        update={"changes": tuple(kept), "warnings": tuple(warnings)}
    )


def _infer_sides(
    matchups: tuple[FabraryMatchup, ...], totals: Mapping[CardKey, int]
) -> tuple[tuple[FabraryMatchup, ...], Counter[CardKey]]:
    """Return the matchups and side = the most copies any one matchup adds, per key.

    Clamped first, so a bad line never shapes the split: a matchup adds at most
    the decklist's copies, and cuts at most what the inferred side leaves in
    main (``_clamp``).
    """
    matchups = tuple(_clamp(m, ChangeAction.ADD, totals) for m in matchups)
    side: Counter[CardKey] = Counter()
    for matchup in matchups:
        adds, _ = _per_matchup(matchup)
        for key, count in adds.items():
            side[key] = max(side[key], count)
    main = Counter({key: count - side[key] for key, count in totals.items()})
    matchups = tuple(_clamp(m, ChangeAction.REMOVE, main) for m in matchups)
    return matchups, side


def _side_rival_equipment(
    hero: CardKey,
    matchups: tuple[FabraryMatchup, ...],
    totals: Mapping[CardKey, int],
    side: Counter[CardKey],
    database: CardDatabase,
) -> None:
    """Move to ``side`` the loadout cards no matchup touches that rival a cut one.

    Only a card a matchup adds is inferred as sideboard, so two boots with
    one cut by a matchup are both main and the loadout needs a choice. A zone
    holds one item: the card a matchup cuts is the main one, and a rival no
    matchup adds or cuts is sideboard (all its copies). Only overfull zones:
    hands and modular items hold several, an untouched card there may be main.
    Which of several cut rivals is main stays the user's choice.
    """
    cut: set[CardKey] = set()
    touched: set[CardKey] = set()
    for matchup in matchups:
        adds, removes = _per_matchup(matchup)
        cut |= set(removes)
        touched |= set(adds) | set(removes)
    if not cut:
        return
    main: Counter[CardKey] = Counter()
    for key, total in totals.items():
        card = database.get(key)
        if (
            card.counts_toward_decklist
            and is_loadout_item(card)
            and not card.is_demi_hero
        ):
            main[key] = total - side[key]
    derived = derive_default(+main, database, hero)
    if not isinstance(derived, NeedsChoice):
        return
    zones = {zone.value for zone in EquipZone}
    for conflict in derived.options:
        if conflict.subject not in zones:
            continue
        candidates = set(conflict.candidates)
        if candidates & cut:
            for key in candidates - touched:
                side[key] = totals[key]


def _sizes(
    matchups: tuple[FabraryMatchup, ...],
    totals: Mapping[CardKey, int],
    side: Mapping[CardKey, int],
    database: CardDatabase,
) -> tuple[int, list[tuple[str, int]]]:
    """Return the main deck-card count and each matchup's default size.

    Default size: size - added + cut deck cards. A matchup that lost a line (it
    has warnings) gives none: Fabrary's size still counts the line.
    """

    def is_deck(key: CardKey) -> bool:
        return database.get(key).counts_in_match_deck

    main = sum(
        count - side.get(key, 0) for key, count in totals.items() if is_deck(key)
    )
    defaults: list[tuple[str, int]] = []
    for matchup in matchups:
        if matchup.warnings:
            continue
        adds, removes = _per_matchup(matchup)
        added = sum(count for key, count in adds.items() if is_deck(key))
        removed = sum(count for key, count in removes.items() if is_deck(key))
        defaults.append((matchup.name, matchup.deck_size - added + removed))
    return main, defaults


def _unsided_report(
    matchups: tuple[FabraryMatchup, ...],
    totals: Mapping[CardKey, int],
    side: Mapping[CardKey, int],
    database: CardDatabase,
) -> UnsidedReport | None:
    """Return the ``UnsidedReport`` of an inferred split, ``None`` with nothing to say."""
    main, defaults = _sizes(matchups, totals, side, database)
    sizes = {size for _, size in defaults}
    lost_a_line = len(defaults) < len(matchups)
    surplus = default = None
    if len(sizes) == 1 and not lost_a_line:
        if (default := sizes.pop()) >= main:
            return None
        surplus = main - default
    mentioned = {change.key for m in matchups for change in m.changes}
    cards = tuple(
        (key, count - side.get(key, 0))
        for key, count in sorted(totals.items())
        if key not in mentioned
        and count > side.get(key, 0)
        and database.get(key).counts_in_match_deck
    )
    if surplus is None and not cards:
        return None
    return UnsidedReport(surplus, default, cards)


def _size_notes(
    matchups: tuple[FabraryMatchup, ...],
    totals: Mapping[CardKey, int],
    side: Mapping[CardKey, int],
    database: CardDatabase,
) -> list[SplitNote]:
    """Cross-check the split with the matchup sizes (``docs/fabrary.md``).

    A matchup that lost a line (it has warnings) is not judged: Fabrary's size
    still counts the line, and the warning already names it.
    """
    main, defaults = _sizes(matchups, totals, side, database)
    sizes = {size for _, size in defaults}
    if not sizes or sizes == {main}:
        return []
    if len(sizes) == 1 and (default := sizes.pop()) < main:
        gap = main - default
        message = (
            f"the matchup sizes give a default deck of {default} cards, but "
            f"{main} deck cards are in main: {gap} of them are sideboard cards "
            "that no matchup brings in; mark them as sideboard"
        )
        return [SplitNote(SplitNoteKind.UNUSED_SIDEBOARD, message, count=gap)]
    listed = ", ".join(f"{name!r} {size}" for name, size in defaults)
    message = (
        f"the matchup sizes don't fit the inferred split ({main} deck cards in "
        f"main); default size per matchup (size - added + cut deck cards): "
        f"{listed}; check the split"
    )
    return [SplitNote(SplitNoteKind.SIZE_MISMATCH, message)]


def _copies(count: int) -> str:
    return f"{count} copy" if count == 1 else f"{count} copies"


def _carry_over(
    totals: Mapping[CardKey, int], previous: DeckList, database: CardDatabase
) -> tuple[Counter[CardKey], list[SplitNote]]:
    """Return the carried-over sideboard counts and notes on new/changed keys.

    Added copies go to main; removed copies come out of the sideboard first,
    then main (owner decision).
    """
    before = previous.sideboard
    side: Counter[CardKey] = Counter()
    notes: list[SplitNote] = []
    for key, total in sorted(totals.items()):
        if not database.get(key).sideboardable:
            continue
        was = previous.total_copies(key)
        side[key] = max(0, before[key] - max(0, was - total))
        if not was:
            message = f"{key}: new, {_copies(total)} in main"
            notes.append(SplitNote(SplitNoteKind.NEW_CARD, message, key, total))
        elif was != total:
            message = (
                f"{key}: {_copies(total)}, was {was}; {total - side[key]} in "
                f"main, {side[key]} in the sideboard"
            )
            notes.append(SplitNote(SplitNoteKind.COUNT_CHANGED, message, key, total))
    return +side, notes


def _route(
    hero: CardKey,
    totals: Mapping[CardKey, int],
    side: Mapping[CardKey, int],
    database: CardDatabase,
    warnings: list[str],
) -> DeckList:
    """Put each key into its zones by card data; drop what never counts."""
    zones: dict[str, Counter[CardKey]] = {
        name: Counter()
        for name in (
            "main",
            "default_loadout",
            "side_cards",
            "side_equipment",
            "demi_heroes",
        )
    }
    for key, total in sorted(totals.items()):
        card = database.get(key)
        if not card.counts_toward_decklist:
            warnings.append(f"{total}x {key} dropped: {_why_dropped(card)}")
            continue
        sided = side.get(key, 0)
        if card.is_demi_hero:
            zones["demi_heroes"][key] = total
            continue
        loadout = card.is_equipment or card.is_weapon
        main_zone, side_zone = (
            ("default_loadout", "side_equipment") if loadout else ("main", "side_cards")
        )
        zones[main_zone][key] = total - sided
        zones[side_zone][key] = sided
    return DeckList(
        hero,
        database,
        main=+zones["main"],
        default_loadout=+zones["default_loadout"],
        side_cards=+zones["side_cards"],
        side_equipment=+zones["side_equipment"],
        demi_heroes=+zones["demi_heroes"],
    )


def _why_dropped(card: Card) -> str:
    if card.is_token:
        return "a token"
    if card.is_back_face:
        return "a back face (only front faces count)"
    if card.is_hero:
        return "a hero card"
    return "not a playable card"


def _resolve(
    database: CardDatabase,
    text: FabraryTextExport | None,
    pdf: FabraryPdfExport | None,
) -> tuple[Card, Counter[CardKey]]:
    """Return the hero and the decklist counts (card list txt first)."""
    errors: list[str] = []
    hero: Card | None = None
    try:
        if text is not None:
            hero = _hero(text.hero, f"line {text.hero_line}", database)
        elif pdf is not None:
            hero = (
                _pictured_hero(pdf, database)
                if pdf.hero_image_box is not None
                else _hero(pdf.hero, "page 1", database)
            )
    except FabraryDeckError as error:
        errors.extend(error.errors)
    if text is not None:
        totals = _text_counts(text, database, errors)
    elif pdf is not None:
        totals = _pdf_counts(pdf, database, errors)
    else:
        errors.append(
            "no export given: give the card list txt, the decklist registration pdf or both"
        )
        totals = Counter()
    if errors or hero is None:
        raise FabraryDeckError(errors)
    return hero, totals


def deck_from_exports(
    database: CardDatabase,
    *,
    text: FabraryTextExport | None = None,
    pdf: FabraryPdfExport | None = None,
    previous: DeckList | None = None,
    keep_split: bool = False,
    **choice: Unpack[BuildChoice],
) -> ImportedDeck:
    """Build a deck from a card list txt, a decklist registration pdf, or both.

    The caller has checked that both list the same cards (``compare_decklists``)
    and, for a card list txt, run ``check_cards``. Deck facts: hero from either
    export; name, format and deck link from the card list txt. PDF only: the
    name is the hero's and the deck link ``None``; the format is ``fmt`` (the
    sync target deck's, or the user's pick), else the one format the hero is
    legal in, ignoring bans (``hero_formats``), else (CC and LL) the format the
    matchup heroes tell (``inferred_format``, with ``nicknames``), else open
    (``format`` is ``None``, ``format_options`` holds the choices). ``fmt`` is ignored with a
    card list txt. ``nicknames`` (the app-wide ones; none when left out) are used
    to read the matchup names. Nothing else in the build depends on the format, and no hero
    fails it for its legality.

    Split: with a PDF it is inferred from the matchups (``previous`` is not
    used); the matchup sizes cross-check it (``split_notes``). Without a PDF
    everything is main, or with ``previous`` (the target deck's last approved
    decklist) its sideboard counts carry over and new or changed keys are
    reported in ``split_notes``. ``keep_split`` (a deck whose PDF split mode
    is ``KEEP``) carries ``previous`` over with a PDF too: the matchup lines
    are still checked, so the same exports give the same warnings, but they
    don't set the split and give no size notes (they would judge a split the
    user chose to keep).

    A matchup line the decklist can't account for (unknown, unreadable or not
    in the decklist, not sideboardable, more copies than fit) is left out or
    cut to what fits, with a warning in its ``FabraryMatchup.warnings``; the
    rest of the matchup imports.

    Raises:
        FabraryDeckError: every problem of the decklist itself (unknown cards,
            unresolvable sheet lines, an unknown hero).
        ValueError: ``keep_split`` without ``previous``.

    """
    if keep_split and previous is None:
        msg = "keep_split needs the previous decklist (a new deck has no split)"
        raise ValueError(msg)
    if pdf is not None:
        pdf = _real_change_keys(pdf, database)
    hero, totals = _resolve(database, text, pdf)
    names = choice.get("nicknames") or HeroNicknames({})
    matchups_read = pdf.matchups if pdf is not None else ()
    fmt, options = _format(
        hero,
        text,
        choice.get("fmt"),
        lambda: inferred_format(hero, matchups_read, database, names),
    )
    if pdf is not None:
        pdf = _resolve_pictured(pdf, totals)
        pdf = _resolve_cut_changes(pdf, database, totals)
    if text is not None:
        name, link = text.name, text.deck_link
    else:
        name, link = hero.key.name, None
    warnings = [*(text.warnings if text else ()), *(pdf.warnings if pdf else ())]
    notes: list[SplitNote] = []
    side: Counter[CardKey] = Counter()
    matchups: tuple[FabraryMatchup, ...] = ()
    unsided = None
    if pdf is not None:
        checked = tuple(_checked(m, totals, database) for m in pdf.matchups)
        matchups, side = _infer_sides(_without_demi_heroes(checked, database), totals)
        if not keep_split:
            _side_rival_equipment(hero.key, matchups, totals, side, database)
        if matchups and not keep_split:
            notes = _size_notes(matchups, totals, side, database)
            unsided = _unsided_report(matchups, totals, side, database)
    if previous is not None and (pdf is None or keep_split):
        side, notes = _carry_over(totals, previous, database)
    decklist = _route(hero.key, totals, side, database, warnings)
    return ImportedDeck(
        decklist=decklist,
        name=name,
        format=fmt,
        deck_link=link,
        split_notes=tuple(notes),
        warnings=tuple(warnings),
        matchups=matchups,
        format_options=options,
        unsided=unsided,
    )
