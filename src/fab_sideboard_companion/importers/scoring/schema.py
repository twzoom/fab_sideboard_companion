"""The files of a scoring set: a manifest and one JSON file per deck.

A scoring set holds other people's decks, so no field takes free text: cards and
heroes are card names (checked against the card data by ``folder``), an opponent
that is no hero is a class, a talent or a word of ``ARCHETYPES``, and an author
is at most an opaque key. Never add a field for a deck name, link, note or
matchup name. What can be checked without card data is checked here.
"""

import datetime as dt
import re
from collections import Counter
from enum import StrEnum
from typing import TYPE_CHECKING, Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, Field, model_validator

from fab_sideboard_companion.cards.database import VERSION_PATTERN
from fab_sideboard_companion.domain.cards import CLASSES, TALENTS, CardKey
from fab_sideboard_companion.domain.enums import Format, Pitch, TurnOrder
from fab_sideboard_companion.domain.rules import MODEL_CONFIG, StoredKey
from fab_sideboard_companion.domain.targets import TargetKind, parse_target

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Set as AbstractSet

    from pydantic import ValidationError

ARCHETYPES = frozenset(
    {"aggro", "arcane", "control", "fatigue", "go-wide", "midrange", "on-hit"}
)
"""The only opponent tags a file may name: a typed tag could name a person."""

_ALLOWED_TARGETS = {
    TargetKind.CLASS: CLASSES,
    TargetKind.TALENT: TALENTS,
    TargetKind.TAG: ARCHETYPES,
}
_TARGET_PREFIX = "@"


def is_target(opponent: CardKey) -> bool:
    """Whether an opponent key is a class, talent or tag, not a hero."""
    return opponent.name.startswith(_TARGET_PREFIX)


# The messages of the checks never quote the value: it may be private text.


def _check_hero(key: CardKey) -> CardKey:
    if key.pitch is not Pitch.WHITE or is_target(key):
        msg = "expected a hero, without a pitch"
        raise ValueError(msg)
    return key


def _check_opponent(key: CardKey) -> CardKey:
    if not is_target(key):
        return _check_hero(key)
    target = parse_target(key.name)
    if (
        key.pitch is not Pitch.WHITE
        or target is None
        or target.value not in _ALLOWED_TARGETS.get(target.kind, frozenset())
    ):
        msg = "expected a hero, a class, a talent or a known archetype"
        raise ValueError(msg)
    return key


def _check_card_data(version: str) -> str:
    if VERSION_PATTERN.fullmatch(version) is None:
        msg = "not a card data version"
        raise ValueError(msg)
    return version


def _check_file(name: str) -> str:
    if re.fullmatch(r"deck-[0-9]{4,}\.json", name) is None:
        msg = "expected a deck file name such as deck-0001.json"
        raise ValueError(msg)
    return name


def _check_turn_order(order: TurnOrder | None) -> TurnOrder | None:
    if order is TurnOrder.NO_PREFERENCE:
        msg = "leave the turn order out when there is no preference"
        raise ValueError(msg)
    return order


type _Hero = Annotated[StoredKey, AfterValidator(_check_hero)]
type _Opponent = Annotated[StoredKey, AfterValidator(_check_opponent)]
type _Count = Annotated[int, Field(ge=1)]


class SourceKind(StrEnum):
    """Where a deck of the set comes from."""

    CRAWL = "crawl"
    OWN = "own"
    PDF = "pdf"
    """A volunteered decklist registration pdf."""
    GUIDE = "guide"
    """A published guide typed in by hand."""


class SplitKind(StrEnum):
    """How the main and sideboard split of a deck was found."""

    EXACT = "exact"
    """Inferred from the matchups, and every matchup's size equals the printed one."""
    INFERRED = "inferred"
    """Inferred, but the sizes don't confirm it."""
    STATED = "stated"
    """Written in the source (a guide), so nothing was inferred or checked."""


class ManifestEntry(BaseModel):
    """One deck of the manifest.

    ``updated`` is when the deck was last changed at its source, ``card_data``
    the card data version it was read against and ``author_key`` the opaque key
    of ``folder.author_key``. Hero and format are only here, so they can't
    disagree with the deck's file.
    """

    model_config = MODEL_CONFIG

    file: Annotated[str, AfterValidator(_check_file)]
    hero: _Hero
    format: Format
    updated: dt.date
    source: SourceKind
    card_data: Annotated[str, AfterValidator(_check_card_data)]
    author_key: Annotated[str, Field(pattern=r"^[0-9a-f]{16}$")] | None = None


class Manifest(BaseModel):
    """The list of the set's decks (``manifest.json``).

    ``version`` is the schema's; raise it with any change old readers can't take.
    """

    model_config = MODEL_CONFIG

    version: Literal[1]
    decks: tuple[ManifestEntry, ...]

    @model_validator(mode="after")
    def _files_once(self) -> Self:
        if len({entry.file for entry in self.decks}) < len(self.decks):
            msg = "a deck file is listed twice"
            raise ValueError(msg)
        return self


class CardCount(BaseModel):
    """Copies of one card."""

    model_config = MODEL_CONFIG

    card: StoredKey
    count: _Count


def _check_once(cards: tuple[CardCount, ...]) -> tuple[CardCount, ...]:
    if len({item.card for item in cards}) < len(cards):
        msg = "a card is listed twice"
        raise ValueError(msg)
    return cards


type CardCounts = Annotated[tuple[CardCount, ...], AfterValidator(_check_once)]
"""A card list, each card once."""


def counts_of(cards: Iterable[CardCount]) -> Counter[CardKey]:
    """Return a file's card list as counts."""
    return Counter({item.card: item.count for item in cards})


def card_list(counts: Mapping[CardKey, int]) -> tuple[CardCount, ...]:
    """Return counts as a file's card list, sorted by card."""
    return tuple(CardCount(card=key, count=n) for key, n in sorted(counts.items()))


class Split(BaseModel):
    """How the split was found; ``extra_main`` only for an inferred one.

    ``extra_main`` is how many deck cards main holds beyond the size all
    matchups agree on (sideboard cards no matchup brings in); ``None`` when
    the matchups give no such number.
    """

    model_config = MODEL_CONFIG

    kind: SplitKind
    extra_main: _Count | None = None

    @model_validator(mode="after")
    def _extra_is_inferred(self) -> Self:
        if self.extra_main is not None and self.kind is not SplitKind.INFERRED:
            msg = "only an inferred split has extra cards in main"
            raise ValueError(msg)
        return self


class ScoringMatchup(BaseModel):
    """One plan of the deck: the lines against its default deck and loadout.

    ``opponent`` is a hero, or a class, talent or archetype target
    (``domain.targets``). An opponent can appear more than once: the names that
    told such plans apart are not kept. ``turn_order`` is ``None`` without a
    preference. ``deck_size`` counts deck cards only, so equipment lines don't
    change it.
    """

    model_config = MODEL_CONFIG

    opponent: _Opponent
    turn_order: Annotated[TurnOrder | None, AfterValidator(_check_turn_order)] = None
    deck_size: _Count
    cards_in: CardCounts = ()
    cards_out: CardCounts = ()

    @model_validator(mode="after")
    def _one_way(self) -> Self:
        if counts_of(self.cards_in).keys() & counts_of(self.cards_out).keys():
            msg = "a card goes both in and out"
            raise ValueError(msg)
        return self


class ScoringDeck(BaseModel):
    """One deck file: the zones of its ``DeckList``, the split and the plans.

    ``default_loadout`` is all main equipment, as in ``DeckList``: it may be
    more than the slots hold (``domain.loadout.derive_default`` picks).
    ``unknown_equipment`` is the part of it that competes for a slot and that no
    plan moves: the source doesn't tell whether it is worn or in the sideboard.
    ``version`` is as in ``Manifest``.
    """

    model_config = MODEL_CONFIG

    version: Literal[1]
    split: Split
    main: CardCounts
    default_loadout: CardCounts = ()
    unknown_equipment: CardCounts = ()
    side_cards: CardCounts = ()
    side_equipment: CardCounts = ()
    demi_heroes: CardCounts = ()
    matchups: tuple[ScoringMatchup, ...]

    @model_validator(mode="after")
    def _plans_fit(self) -> Self:
        if not self.matchups:  # min_length also complains about a refused matchup
            msg = "a deck needs a matchup"
            raise ValueError(msg)
        if not counts_of(self.unknown_equipment) <= counts_of(self.default_loadout):
            msg = "the unknown equipment is not in the default loadout"
            raise ValueError(msg)
        default = counts_of(self.main) + counts_of(self.default_loadout)
        side = counts_of(self.side_cards) + counts_of(self.side_equipment)
        for number, matchup in enumerate(self.matchups, 1):
            if not counts_of(matchup.cards_in) <= side:
                msg = f"matchup {number} brings in more than the sideboard has"
                raise ValueError(msg)
            if not counts_of(matchup.cards_out) <= default:
                msg = f"matchup {number} takes out more than the default deck has"
                raise ValueError(msg)
        if self.split.kind is SplitKind.INFERRED and self.split.extra_main is None:
            return self
        main = counts_of(self.main)
        deck_cards = main.keys() | counts_of(self.side_cards).keys()
        expected = self.split.extra_main or 0
        for number, matchup in enumerate(self.matchups, 1):
            size = (
                main.total()
                + _total(matchup.cards_in, deck_cards)
                - _total(matchup.cards_out, deck_cards)
            )
            if size - matchup.deck_size != expected:
                msg = f"the size of matchup {number} does not fit the split"
                raise ValueError(msg)
        return self


def _total(cards: Iterable[CardCount], among: AbstractSet[CardKey]) -> int:
    return sum(item.count for item in cards if item.card in among)


def schema_problems(error: ValidationError) -> tuple[str, ...]:
    """Return a file's schema errors as ``where: what``.

    They never quote the input, which may be the text that must not be there;
    an unknown field is not named either.
    """
    problems = []
    for found in error.errors(
        include_url=False, include_context=False, include_input=False
    ):
        location, message = found["loc"], found["msg"]
        if found["type"] == "extra_forbidden":
            location, message = location[:-1], "unknown field"
        where = ".".join(str(part) for part in location)
        problems.append(f"{where}: {message}" if where else message)
    return tuple(problems)
