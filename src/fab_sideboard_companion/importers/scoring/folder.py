"""A scoring set on disk: add decks, load them back, make author keys.

The folder (``paths.scoring_dir``) is private: it lies outside the repository,
and the ``.gitignore`` it gets when it has none hides it wherever it is copied. A deck goes in only
when it would load again, so every name in a file is a name of the card data.
"""

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from typing import TYPE_CHECKING, TypedDict, Unpack

from pydantic import ValidationError

from fab_sideboard_companion import paths
from fab_sideboard_companion.cards.database import UnknownCardError
from fab_sideboard_companion.domain.decklist import DeckList, DeckListError
from fab_sideboard_companion.importers.scoring.schema import (
    Manifest,
    ManifestEntry,
    ScoringDeck,
    counts_of,
    is_target,
    schema_problems,
)

if TYPE_CHECKING:
    from pathlib import Path

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.importers.scoring.reading import ReadDeck
    from fab_sideboard_companion.importers.scoring.schema import SourceKind

MANIFEST_FILE = "manifest.json"
_IGNORE_FILE = ".gitignore"
_KEY_LENGTH = 16
_SALT_BYTES = 32


class ScoringSetError(ValueError):
    """The set can't be read or added to; ``problems`` lists why."""

    def __init__(self, reason: str, problems: tuple[str, ...] = ()) -> None:
        """Join the reason and the problems into the message."""
        self.problems = problems
        super().__init__("\n".join((reason, *(f"- {each}" for each in problems))))


class _Facts(TypedDict):
    """The manifest facts that don't come from the read deck."""

    source: SourceKind
    card_data: str
    author_key: str | None


@dataclass(frozen=True, slots=True)
class LoadedDeck:
    """A deck of the set, checked against the card data."""

    entry: ManifestEntry
    deck: ScoringDeck
    decklist: DeckList


@dataclass(frozen=True, slots=True)
class LoadedSet:
    """The decks that load, and what is wrong with the others (by file)."""

    decks: tuple[LoadedDeck, ...]
    problems: tuple[str, ...]


def _hero_problems(key: CardKey, database: CardDatabase) -> list[str]:
    try:
        card = database.get(key)
    except UnknownCardError as error:
        return [str(error)]
    return [] if card.is_hero else [f"{key} is not a hero"]


def _check(
    entry: ManifestEntry, deck: ScoringDeck, database: CardDatabase
) -> LoadedDeck | list[str]:
    """Return the deck, else everything the card data refuses."""
    opponents = {matchup.opponent for matchup in deck.matchups}
    heroes = {entry.hero, *(key for key in opponents if not is_target(key))}
    problems = [p for hero in sorted(heroes) for p in _hero_problems(hero, database)]
    main, loadout = counts_of(deck.main), counts_of(deck.default_loadout)
    side, side_loadout = counts_of(deck.side_cards), counts_of(deck.side_equipment)
    demi_heroes = counts_of(deck.demi_heroes)
    # A plan's lines hold only cards of the zones (the schema checks it).
    for key in sorted({*main, *loadout, *side, *side_loadout, *demi_heroes}):
        try:
            database.get(key)
        except UnknownCardError as error:
            problems.append(str(error))
    if problems:
        return problems
    try:
        decklist = DeckList(
            entry.hero,
            database,
            main=main,
            default_loadout=loadout,
            side_cards=side,
            side_equipment=side_loadout,
            demi_heroes=demi_heroes,
        )
    except DeckListError as error:
        return [str(error)]
    return LoadedDeck(entry, deck, decklist)


def _read_manifest(folder: Path) -> Manifest:
    """Read the manifest.

    Raises:
        FileNotFoundError: there is none.
        ScoringSetError: it is not valid.

    """
    data = (folder / MANIFEST_FILE).read_bytes()
    try:
        return Manifest.model_validate_json(data)
    except ValidationError as error:
        problems = schema_problems(error)
    # Outside the handler: a chained ValidationError would print the input.
    msg = f"The scoring set's {MANIFEST_FILE} is not valid."
    raise ScoringSetError(msg, problems)


def _write(path: Path, model: Manifest | ScoringDeck) -> None:
    """Write a file whole or not at all."""
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.write_text(f"{model.model_dump_json(indent=1)}\n", encoding="utf-8")
    temporary.replace(path)


def _next_number(folder: Path, manifest: Manifest) -> int:
    """Return a number no listed deck and no file on disk has."""
    names = {entry.file for entry in manifest.decks}
    names |= {path.name for path in folder.glob("deck-*")}
    found = (re.match(r"deck-([0-9]+)", name) for name in names)
    return 1 + max((int(match[1]) for match in found if match), default=0)


def _entry(file: str, read: ReadDeck, **facts: Unpack[_Facts]) -> ManifestEntry:
    """Return the deck's manifest entry.

    Raises:
        ScoringSetError: a wrong author key or card data version.

    """
    try:
        return ManifestEntry(
            file=file,
            hero=read.hero,
            format=read.format,
            updated=read.updated,
            **facts,
        )
    except ValidationError as error:
        problems = schema_problems(error)
    # Outside the handler, as in ``_read_manifest``: the key may be a name.
    msg = "The deck can't be listed in the manifest."
    raise ScoringSetError(msg, problems)


def add_deck(
    database: CardDatabase,
    read: ReadDeck,
    source: SourceKind,
    *,
    author_key: str | None = None,
    folder: Path | None = None,
) -> ManifestEntry:
    """Add a read deck to the set in ``folder`` (default ``paths.scoring_dir``).

    ``database`` is the card data the deck was read with. ``read.notes`` are not
    stored. A deck the set already holds is added again: the caller keeps track
    of what it added. A new set gets its folder and manifest.

    Raises:
        ScoringSetError: the card data has no version or doesn't know a name of
            the deck, ``author_key`` is no key, or the manifest is not valid (it
            is left as it is).

    """
    folder = folder or paths.scoring_dir()
    if database.version is None:
        msg = "A scoring set needs card data with a version."
        raise ScoringSetError(msg)
    try:
        manifest = _read_manifest(folder)
    except FileNotFoundError:
        manifest = Manifest(version=1, decks=())
    entry = _entry(
        f"deck-{_next_number(folder, manifest):04d}.json",
        read,
        source=source,
        card_data=database.version,
        author_key=author_key,
    )
    checked = _check(entry, read.deck, database)
    if isinstance(checked, list):
        msg = "The deck does not fit the card data."
        raise ScoringSetError(msg, tuple(checked))
    folder.mkdir(parents=True, exist_ok=True)
    ignore = folder / _IGNORE_FILE
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")
    _write(folder / entry.file, read.deck)
    _write(folder / MANIFEST_FILE, Manifest(version=1, decks=(*manifest.decks, entry)))
    return entry


def _load_deck(
    entry: ManifestEntry, folder: Path, database: CardDatabase
) -> LoadedDeck | list[str]:
    try:
        data = (folder / entry.file).read_bytes()
    except OSError as error:
        return [f"can't be read ({error.strerror or type(error).__name__})"]
    try:
        deck = ScoringDeck.model_validate_json(data)
    except ValidationError as error:
        return list(schema_problems(error))
    return _check(entry, deck, database)


def load_set(database: CardDatabase, folder: Path | None = None) -> LoadedSet:
    """Load the set in ``folder`` (default ``paths.scoring_dir``).

    A deck that can't be loaded (its file is missing or not valid, or the card
    data doesn't know one of its names) is left out and reported; the others
    load. A deck file the manifest doesn't list is reported too.

    Raises:
        ScoringSetError: no manifest, or one that is not valid.

    """
    folder = folder or paths.scoring_dir()
    try:
        manifest = _read_manifest(folder)
    except FileNotFoundError:
        msg = f"There is no scoring set in {folder} (no {MANIFEST_FILE})."
        raise ScoringSetError(msg) from None
    decks: list[LoadedDeck] = []
    problems: list[str] = []
    for entry in manifest.decks:
        loaded = _load_deck(entry, folder, database)
        if isinstance(loaded, LoadedDeck):
            decks.append(loaded)
        else:
            problems.extend(f"{entry.file}: {problem}" for problem in loaded)
    listed = {entry.file for entry in manifest.decks}
    problems.extend(
        f"{path.name}: not listed in {MANIFEST_FILE}"
        for path in sorted(folder.glob("deck-*.json"))
        if path.name not in listed
    )
    return LoadedSet(tuple(decks), tuple(problems))


def _salt(file: Path) -> bytes:
    try:
        salt = file.read_bytes()
    except FileNotFoundError:
        file.parent.mkdir(parents=True, exist_ok=True)
        salt = secrets.token_bytes(_SALT_BYTES)
        with file.open("xb") as new:
            new.write(salt)
    if len(salt) != _SALT_BYTES:
        msg = f"The salt file {file} is damaged, so author keys can't be made."
        raise ScoringSetError(msg)
    return salt


def author_key(author: str, salt_file: Path | None = None) -> str:
    """Return the opaque key of a deck's author (ignoring case and outer spaces).

    The salt (``salt_file``, default ``paths.scoring_salt_file``) is created on
    first use and stays outside the set: whoever gets only the set can't test
    names against the keys. Without the salt, the same author gets a new key.

    Raises:
        ValueError: a blank author.
        ScoringSetError: the salt file is damaged.

    """
    name = author.strip().casefold()
    if not name:
        msg = "an author key needs an author"
        raise ValueError(msg)
    salt = _salt(salt_file or paths.scoring_salt_file())
    return hmac.new(salt, name.encode(), hashlib.sha256).hexdigest()[:_KEY_LENGTH]
