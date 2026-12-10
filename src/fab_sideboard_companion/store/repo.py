"""Deck repository: create, find, list and delete decks, add and load versions.

Also the app-wide settings (``get_pitch_display`` / ``set_pitch_display``,
``get_print_needs_attention`` / ``set_print_needs_attention``,
``get_pitch_warning`` / ``set_pitch_warning``,
``get_hero_nicknames`` / ``set_hero_nicknames`` and
``get_pdf_layout`` / ``set_pdf_layout`` / ``delete_pdf_layout``).

Every function takes the ``Session`` first and never commits: the caller owns
the transaction (``with get_session() as session: ...; session.commit()``), so
a sync can move a link, add a version and update the deck in one commit.
Functions that write flush, so ids are set on return. A failed flush leaves
the session needing ``session.rollback()``.

A ``Deck`` passed in must be loaded in the same session (``get_deck``):
keep deck ids across sessions and UI reruns, never ``Deck`` rows. A deck from
another session, or a detached one, raises ``ValueError`` before any change.
``get_session`` expires objects on commit: read a returned ``Deck``'s fields
before the session closes, or keep the session open while using it.
"""

import logging
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import text
from sqlmodel import col, select

from fab_sideboard_companion.cards.database import UnknownCardError
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.deck_id import is_deck_id
from fab_sideboard_companion.domain.decklist import DeckZone, zone_problem
from fab_sideboard_companion.domain.enums import FlagLevel, Pitch, PitchDisplay
from fab_sideboard_companion.domain.flags import Flag
from fab_sideboard_companion.domain.hero_names import (
    DEFAULT_HERO_NICKNAMES,
    HeroNicknames,
)
from fab_sideboard_companion.domain.pitch_warning import (
    DEFAULT_PITCH_WARNING,
    PitchWarningSettings,
)
from fab_sideboard_companion.store._session import (
    check_session,
    flushed_id,
    require_foreign_keys,
)
from fab_sideboard_companion.store.models import (
    AppSetting,
    Deck,
    DeckVersion,
    DeckVersionCard,
    decklist_from_rows,
    decode_modular_zones,
    encode_choice,
    encode_modular_zones,
    version_cards,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.enums import Format, PdfSplitMode, TurnOrder
    from fab_sideboard_companion.domain.loadout import LoadoutChoice, ModularZones


PITCH_DISPLAY_SETTING = "pitch_display"
"""``AppSetting.name`` of the pitch display (a ``PitchDisplay`` value)."""

PRINT_NEEDS_ATTENTION_SETTING = "pdf_needs_attention"
"""``AppSetting.name`` of the PDF's NEEDS ATTENTION switch (``true``/``false``)."""

SHOW_UNRELEASED_SETTING = "show_unreleased_heroes"
"""``AppSetting.name`` of the Unreleased list's switch (``true``/``false``)."""

AUTO_ARCHIVE_SETTING = "auto_archive"
"""``AppSetting.name`` of the card update's automatic archiving (``true``/``false``)."""

CARD_DATA_APPLIED_SETTING = "card_data_applied"
"""App setting: the card data version every deck was last moved to."""

CARD_UPDATE_SUMMARY_SETTING = "card_update_summary"
"""App setting: the card update summary not yet dismissed (JSON)."""

PDF_LAYOUT_SETTING = "pdf_layout"
"""``AppSetting.name`` of the saved PDF layout."""

PITCH_WARNING_SETTING = "pitch_warning"
"""``AppSetting.name`` of the pitch warning settings (JSON)."""

HERO_NICKNAMES_SETTING = "hero_nicknames"
"""``AppSetting.name`` of the hero nicknames (JSON)."""

CARD_NOT_IN_DATA = "deck.card_not_in_data"
"""Error code: a stored card is missing from the card data."""

CARD_DOES_NOT_FIT = "deck.card_does_not_fit"
"""Error code: a stored card no longer fits its zone in the card data."""

_MAX_SUGGESTIONS = 3

_ZONE_PHRASES = {
    DeckZone.MAIN: "the main deck",
    DeckZone.DEFAULT_LOADOUT: "the main-deck equipment",
    DeckZone.SIDE_CARDS: "the sideboard",
    DeckZone.SIDE_EQUIPMENT: "the sideboard equipment",
    DeckZone.DEMI_HEROES: "the Demi-Heroes",
}

_LOG = logging.getLogger(__name__)


def _now() -> datetime:
    """Return the current UTC time (the one clock the deck stamps use; tests patch it)."""
    return datetime.now(UTC)


def now() -> datetime:
    """Return the deck clock for the other store modules (tests patch ``_now``)."""
    return _now()


def touch_deck(deck: Deck) -> None:
    """Stamp ``deck.modified_at`` (every writer of a deck calls this, plans too)."""
    deck.modified_at = _now()


def _check_fabrary_name(fabrary_name: str | None) -> None:
    if fabrary_name is not None and not fabrary_name.strip():
        msg = "fabrary_name must not be blank"
        raise ValueError(msg)


class DeckNotFoundError(LookupError):
    """No deck has the given id."""


class NoDeckVersionError(LookupError):
    """The deck has no stored version (``create_deck`` always adds one)."""


def _check_link(link: str) -> None:
    if not is_deck_id(link):
        msg = (
            f"{link!r} is not a Fabrary deck id: expected 26 upper-case letters "
            "and digits (e.g. 01ARZ3NDEKTSV4RRFFQ69G5FAV)"
        )
        raise ValueError(msg)


def create_deck(
    session: Session,
    *,
    name: str,
    deck_format: Format,
    decklist: DeckList,
    card_db_version: str,
) -> Deck:
    """Add a deck with ``decklist`` as its first version; return it, flushed.

    The hero comes from ``decklist.hero``; ``card_db_version`` is the version
    of the card data ``decklist`` was built with. The deck starts with the turn
    order default SECOND and no default loadout choice (set them on the
    returned deck), PDF split mode ``INFER``, and without a Fabrary link
    (``set_link`` sets it) or Fabrary name (``set_fabrary_name`` sets it).
    ``modified_at`` is stamped now.

    Raises:
        ValueError: ``card_db_version`` is blank.

    """
    if not card_db_version.strip():
        msg = "card_db_version must name the card data version"
        raise ValueError(msg)
    hero = decklist.hero
    deck = Deck(
        name=name,
        modified_at=_now(),
        format=deck_format,
        hero_name=hero.name,
        hero_pitch=hero.pitch.value,
        card_db_version=card_db_version,
    )
    session.add(deck)
    session.flush()
    add_version(session, deck, decklist)
    return deck


def get_deck(session: Session, deck_id: int) -> Deck:
    """Return the deck with ``deck_id``.

    Raises:
        DeckNotFoundError: no deck has that id.

    """
    deck = session.get(Deck, deck_id)
    if deck is None:
        msg = f"No saved deck has id {deck_id}"
        raise DeckNotFoundError(msg)
    return deck


def list_decks(session: Session) -> list[Deck]:
    """Return every deck, most recently modified first, then highest id."""
    decks = session.exec(select(Deck)).all()
    return sorted(
        decks, key=lambda deck: (-deck.modified_at.timestamp(), -(deck.id or 0))
    )


def newest_deck_id(session: Session) -> int | None:
    """Return the highest deck id ever given; None or 0 when no deck was ever saved.

    A file built by the migrations has ``('deck', 0)`` in ``sqlite_sequence``
    before its first deck; one made with ``create_all`` (the test fixtures)
    has no row until then (None).

    Deck ids are ``AUTOINCREMENT``, so this reads SQLite's ``sqlite_sequence``:
    it counts deleted decks too and never goes down (migrations that recreate
    ``deck`` restore it), so a deck created and deleted between a new-deck
    stage and its confirm still makes it stale.
    """
    query = text("SELECT seq FROM sqlite_sequence WHERE name = :table")
    seq = session.connection().execute(query, {"table": "deck"}).scalar_one_or_none()
    return None if seq is None else int(seq)


def find_decks_by_link(session: Session, link: str) -> list[Deck]:
    """Return every deck with the Fabrary ``link``, newest ``modified_at`` first.

    Ties go to the highest id.

    Raises:
        ValueError: ``link`` is not a canonical deck id (``is_deck_id``).

    """
    _check_link(link)
    query = (
        select(Deck)
        .where(Deck.fabrary_link == link)
        .order_by(col(Deck.modified_at).desc(), col(Deck.id).desc())
    )
    return list(session.exec(query).all())


def set_link(session: Session, deck: Deck, link: str | None) -> None:
    """Give ``deck`` the Fabrary ``link`` (None clears its own); flush.

    Other decks keep their links: several decks may share one.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or
            ``link`` is not a canonical deck id (``is_deck_id``).

    """
    check_session(session, deck)
    flushed_id(deck)
    if link is not None:
        _check_link(link)
    deck.fabrary_link = link
    touch_deck(deck)
    session.add(deck)
    session.flush()


def update_deck(
    session: Session,
    deck: Deck,
    *,
    name: str | None = None,
    deck_format: Format | None = None,
    card_db_version: str | None = None,
) -> None:
    """Set the deck's name, format or card data version (None: unchanged); flush.

    Stamps ``modified_at``.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or
            ``name`` or ``card_db_version`` is blank.

    """
    check_session(session, deck)
    flushed_id(deck)
    for what, value in (("name", name), ("card_db_version", card_db_version)):
        if value is not None and not value.strip():
            msg = f"{what} must not be blank"
            raise ValueError(msg)
    if name is not None:
        deck.name = name
    if deck_format is not None:
        deck.format = deck_format
    if card_db_version is not None:
        deck.card_db_version = card_db_version
    touch_deck(deck)
    session.add(deck)
    session.flush()


def set_card_db_version(session: Session, deck: Deck, version: str) -> None:
    """Move the deck to card data ``version``; flush.

    Unlike every other deck writer it does not stamp ``modified_at``: applying
    new card data is not a change the user made.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or
            ``version`` is blank.

    """
    check_session(session, deck)
    flushed_id(deck)
    if not version.strip():
        msg = "version must name the card data version"
        raise ValueError(msg)
    deck.card_db_version = version
    session.add(deck)
    session.flush()


def set_fabrary_name(session: Session, deck: Deck, fabrary_name: str | None) -> None:
    """Set the name Fabrary gave the deck (None clears it); flush.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or
            ``fabrary_name`` is blank (never stored as "").

    """
    check_session(session, deck)
    flushed_id(deck)
    _check_fabrary_name(fabrary_name)
    deck.fabrary_name = fabrary_name
    touch_deck(deck)
    session.add(deck)
    session.flush()


def set_pdf_split_mode(session: Session, deck: Deck, mode: PdfSplitMode) -> None:
    """Set how a PDF re-sync of ``deck`` treats the main/sideboard split; flush.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet.

    """
    check_session(session, deck)
    flushed_id(deck)
    deck.pdf_split_mode = mode
    touch_deck(deck)
    session.add(deck)
    session.flush()


def set_turn_order_default(session: Session, deck: Deck, order: TurnOrder) -> None:
    """Set the deck's turn-order default (matchups without their own use it); flush.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet.

    """
    check_session(session, deck)
    flushed_id(deck)
    deck.turn_order_default = order
    touch_deck(deck)
    session.add(deck)
    session.flush()


def delete_deck(session: Session, deck: Deck) -> None:
    """Delete ``deck`` with everything stored for it; flush.

    The database cascades the delete (``ON DELETE CASCADE``) to the deck's
    versions and their cards, and to every later per-deck table (each needs
    that cascade). Its id is
    never given again (``AUTOINCREMENT``, with migrations keeping the
    sequence; see ``Deck``). Drop every reference to the deck
    and its versions after the call (ids kept by the UI included).

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or
            the connection does not enforce foreign keys (the cascade would
            not run; the app engine always does).

    """
    check_session(session, deck)
    flushed_id(deck)
    require_foreign_keys(session)
    session.delete(deck)
    session.flush()


def set_modular_zones(session: Session, deck: Deck, zones: ModularZones) -> None:
    """Store the slots chosen for modular equipment (empty clears); flush.

    The only writer of ``Deck.default_modular_zones``; it stamps the deck.
    ``StoredDeckList.modular_zones`` reads it.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet.

    """
    check_session(session, deck)
    flushed_id(deck)
    deck.default_modular_zones = encode_modular_zones(zones)
    touch_deck(deck)
    session.add(deck)
    session.flush()


def set_loadout_choice(
    session: Session, deck: Deck, choice: LoadoutChoice | None
) -> None:
    """Store ``choice`` as the deck's default loadout choice (None clears); flush.

    The choice is not checked against the deck's equipment (``derive_default``
    drops what is stale).

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet.

    """
    check_session(session, deck)
    flushed_id(deck)
    deck.default_loadout_choice = encode_choice(choice)
    touch_deck(deck)
    session.add(deck)
    session.flush()


def add_version(session: Session, deck: Deck, decklist: DeckList) -> DeckVersion:
    """Store ``decklist`` as the deck's newest version; return it, flushed.

    Versions store cards only: the deck must already have ``decklist``'s hero.

    Raises:
        ValueError: the deck is not loaded in ``session`` or not saved yet, or
            its hero differs from ``decklist.hero``.

    """
    check_session(session, deck)
    deck_id = flushed_id(deck)
    if decklist.hero != deck.hero_key:
        msg = (
            f"The decklist's hero {decklist.hero.name!r} is not deck "
            f"{deck_id}'s hero {deck.hero_name!r}"
        )
        raise ValueError(msg)
    version = DeckVersion(deck_id=deck_id)
    touch_deck(deck)
    session.add(deck)
    session.add(version)
    session.flush()
    version_id = flushed_id(version)
    rows = version_cards(decklist)
    for row in rows:
        row.version_id = version_id
    session.add_all(rows)
    session.flush()
    return version


def latest_version_id(session: Session, deck: Deck) -> int:
    """Return the id of the deck's newest version (the highest version id).

    Raises:
        ValueError: ``deck`` is not loaded in ``session``.
        NoDeckVersionError: the deck has no version.

    """
    check_session(session, deck)
    query = (
        select(DeckVersion.id)
        .where(DeckVersion.deck_id == deck.id)
        .order_by(col(DeckVersion.id).desc())
        .limit(1)
    )
    version_id = session.exec(query).first()
    if version_id is None:
        msg = f"Deck {deck.id} ({deck.name!r}) has no saved version"
        raise NoDeckVersionError(msg)
    return version_id


def latest_version(session: Session, deck: Deck, card_db: CardDatabase) -> DeckList:
    """Return the deck's newest version (highest version id) as a ``DeckList``.

    The newest version is the last approved state (only a confirmed sync adds
    one). It is rebuilt with the deck's hero and validated against
    ``card_db``.

    Raises:
        ValueError: ``deck`` is not loaded in ``session``.
        NoDeckVersionError: the deck has no version.
        DeckListError: a stored card no longer fits its zone in ``card_db``.
        UnknownCardError: a stored card is missing from ``card_db``.

    """
    rows = _latest_rows(session, deck)
    return decklist_from_rows(deck.hero_key, rows, card_db)


def _latest_rows(session: Session, deck: Deck) -> Sequence[DeckVersionCard]:
    version_id = latest_version_id(session, deck)
    return session.exec(
        select(DeckVersionCard).where(DeckVersionCard.version_id == version_id)
    ).all()


class LeftOutReason(StrEnum):
    """Why ``load_latest`` leaves a stored card out."""

    MISSING = "missing"
    DOES_NOT_FIT = "does_not_fit"


@dataclass(frozen=True, slots=True)
class LeftOutCard:
    """A stored card the lenient decklist leaves out (one per card and zone).

    ``detail`` follows the card and says what is wrong ("is not in the card
    data", "is a token"); ``suggestions`` holds at most 3 close matches of a
    missing card.
    """

    key: CardKey
    zone: DeckZone
    count: int
    reason: LeftOutReason
    detail: str
    suggestions: tuple[str, ...] = ()

    def problem(self, version: str | None) -> str:
        """Return "2 copies in <zone> are not in the card data <version>" etc."""
        data = "the card data" if version is None else f"the card data {version}"
        one = self.count == 1
        copies = "1 copy" if one else f"{self.count} copies"
        where = f"{copies} in {_ZONE_PHRASES[self.zone]}"
        if self.reason is LeftOutReason.MISSING:
            return f"{where} {'is' if one else 'are'} not in {data}"
        verb = "doesn't" if one else "don't"
        return f"{where} {verb} fit there in {data} (the card {self.detail})"


@dataclass(frozen=True, slots=True)
class StoredDeckList:
    """The newest version as far as the card data can read it."""

    decklist: DeckList
    left_out: tuple[LeftOutCard, ...] = ()
    modular_zones: ModularZones = ()
    """The deck's saved modular slots (entries for gone cards match nothing)."""

    def loadout_choice(
        self, stored: Counter[CardKey] | None
    ) -> Counter[CardKey] | None:
        """Return the stored loadout choice without the left-out equipment.

        ``None`` when nothing is left of it (as without a choice). A rest that
        no longer fits is ignored by ``derive_default``.
        """
        if stored is None:
            return None
        gone = {c.key for c in self.left_out if c.zone is DeckZone.DEFAULT_LOADOUT}
        kept = Counter({k: n for k, n in stored.items() if k not in gone})
        return kept or None


def _left_out_card(
    key: CardKey, zone: DeckZone, count: int, card_db: CardDatabase
) -> LeftOutCard | None:
    try:
        card = card_db.get(key)
    except UnknownCardError as error:
        return LeftOutCard(
            key,
            zone,
            count,
            LeftOutReason.MISSING,
            "is not in the card data",
            tuple(error.suggestions[:_MAX_SUGGESTIONS]),
        )
    problem = zone_problem(zone, card)
    if problem is None:
        return None
    return LeftOutCard(key, zone, count, LeftOutReason.DOES_NOT_FIT, problem)


def _place_of(row: DeckVersionCard) -> tuple[DeckZone, CardKey]:
    return DeckZone(row.zone), CardKey(row.name, Pitch(row.pitch))


def load_latest(session: Session, deck: Deck, card_db: CardDatabase) -> StoredDeckList:
    """Return the deck's newest version, leaving out cards ``card_db`` can't read.

    A stored card that is missing from ``card_db`` or no longer fits its zone
    is not in the ``DeckList`` and is listed in ``left_out`` (by zone, then
    card). The stored rows are never changed, so a card returns with card data
    that has it. Everything else is what ``latest_version`` returns. Use this
    wherever a deck must stay usable; ``latest_version`` is for callers that
    must refuse.

    Raises:
        ValueError: ``deck`` is not loaded in ``session``.
        NoDeckVersionError: the deck has no version.
        DeckListError: the deck's hero is no longer a hero in ``card_db``.
        UnknownCardError: the deck's hero is missing from ``card_db``.

    """
    rows = _latest_rows(session, deck)
    counts: Counter[tuple[DeckZone, CardKey]] = Counter()
    for row in rows:
        counts[_place_of(row)] += row.count
    order = list(DeckZone)
    places = sorted(counts, key=lambda place: (order.index(place[0]), place[1]))
    found = (
        _left_out_card(key, zone, counts[zone, key], card_db) for zone, key in places
    )
    left_out = tuple(card for card in found if card is not None)
    gone = {(card.zone, card.key) for card in left_out}
    kept = [row for row in rows if _place_of(row) not in gone]
    return StoredDeckList(
        decklist_from_rows(deck.hero_key, kept, card_db),
        left_out,
        decode_modular_zones(deck.default_modular_zones),
    )


def left_out_flags(
    left_out: Iterable[LeftOutCard], version: str | None
) -> tuple[Flag, ...]:
    """Return one Error flag per left-out card, naming it and the card data."""
    flags: list[Flag] = []
    for card in left_out:
        verb = "is" if card.count == 1 else "are"
        message = f"{card.key}: {card.problem(version)} and {verb} left out."
        if card.suggestions:
            message += f" Did you mean {', '.join(card.suggestions)}?"
        missing = card.reason is LeftOutReason.MISSING
        flags.append(
            Flag.create(
                FlagLevel.ERROR,
                CARD_NOT_IN_DATA if missing else CARD_DOES_NOT_FIT,
                message,
                str(card.key),
                condition={"card": card.key, "zone": card.zone, "count": card.count},
            )
        )
    return tuple(flags)


# --- App settings -------------------------------------------------------------


def _setting(session: Session, name: str) -> str | None:
    row = session.get(AppSetting, name)
    return None if row is None else row.value


def _set_setting(session: Session, name: str, value: str) -> None:
    row = session.get(AppSetting, name)
    if row is None:
        row = AppSetting(name=name, value=value)
    else:
        row.value = value
    session.add(row)
    session.flush()


def _delete_setting(session: Session, name: str) -> None:
    row = session.get(AppSetting, name)
    if row is not None:
        session.delete(row)
        session.flush()


def get_pitch_display(session: Session) -> PitchDisplay:
    """Return how the UI shows pitch; ``TEXT`` until the user picks another.

    A stored value this app does not know (written by a newer app, or edited
    by hand) is logged and read as ``TEXT``: it is a display choice only.
    """
    stored = _setting(session, PITCH_DISPLAY_SETTING)
    if stored is None:
        return PitchDisplay.TEXT
    try:
        return PitchDisplay(stored)
    except ValueError:
        _LOG.warning("Unknown pitch display setting %r, using text", stored)
        return PitchDisplay.TEXT


def set_pitch_display(session: Session, display: PitchDisplay) -> None:
    """Store how the UI shows pitch (app-wide); flush, never commit.

    Raises:
        TypeError: ``display`` is not a ``PitchDisplay``.

    """
    if not isinstance(display, PitchDisplay):
        msg = f"display must be a PitchDisplay, got {display!r}"
        raise TypeError(msg)
    _set_setting(session, PITCH_DISPLAY_SETTING, display.value)


def get_print_needs_attention(session: Session) -> bool:
    """Return whether the PDF prints NEEDS ATTENTION; ``True`` until turned off.

    An unknown stored value is logged and read as ``True``: it is a display
    choice only.
    """
    stored = _setting(session, PRINT_NEEDS_ATTENTION_SETTING)
    if stored is None or stored == "true":
        return True
    if stored == "false":
        return False
    _LOG.warning("Unknown NEEDS ATTENTION setting %r, using on", stored)
    return True


def set_print_needs_attention(session: Session, *, on: bool) -> None:
    """Store whether the PDF prints NEEDS ATTENTION (app-wide); flush, never commit.

    Raises:
        TypeError: ``on`` is not a ``bool``.

    """
    if not isinstance(on, bool):
        msg = f"on must be a bool, got {on!r}"
        raise TypeError(msg)
    _set_setting(session, PRINT_NEEDS_ATTENTION_SETTING, "true" if on else "false")


def get_pitch_warning(session: Session) -> PitchWarningSettings:
    """Return the pitch warning settings; the defaults until others are saved.

    An unreadable stored value is logged and read as the default. Unlike the
    display-only settings this one changes matchup statuses; falling back is
    still intended: the defaults are the safe, documented behavior and the app
    must keep working.
    """
    stored = _setting(session, PITCH_WARNING_SETTING)
    if stored is None:
        return DEFAULT_PITCH_WARNING
    try:
        return PitchWarningSettings.from_json(stored)
    except ValueError:
        _LOG.warning("Unreadable pitch warning setting %r, using defaults", stored)
        return DEFAULT_PITCH_WARNING


def set_pitch_warning(session: Session, settings: PitchWarningSettings) -> None:
    """Store the pitch warning settings (app-wide); flush, never commit.

    Raises:
        TypeError: ``settings`` is not a ``PitchWarningSettings``.

    """
    if not isinstance(settings, PitchWarningSettings):
        msg = f"settings must be PitchWarningSettings, got {settings!r}"
        raise TypeError(msg)
    _set_setting(session, PITCH_WARNING_SETTING, settings.to_json())


def get_hero_nicknames(session: Session) -> HeroNicknames:
    """Return the hero nicknames; the prefilled ones until others are saved.

    The saved list is the whole list (a removed prefill stays removed). An
    unreadable stored value is logged and read as the default: it is a display
    choice only.
    """
    stored = _setting(session, HERO_NICKNAMES_SETTING)
    if stored is None:
        return DEFAULT_HERO_NICKNAMES
    try:
        return HeroNicknames.from_json(stored)
    except ValueError:
        _LOG.warning("Unreadable hero nicknames setting %r, using defaults", stored)
        return DEFAULT_HERO_NICKNAMES


def set_hero_nicknames(session: Session, nicknames: HeroNicknames) -> None:
    """Store the hero nicknames (app-wide); flush, never commit.

    Raises:
        TypeError: ``nicknames`` is not a ``HeroNicknames``.

    """
    if not isinstance(nicknames, HeroNicknames):
        msg = f"nicknames must be HeroNicknames, got {nicknames!r}"
        raise TypeError(msg)
    _set_setting(session, HERO_NICKNAMES_SETTING, nicknames.to_json())


def get_show_unreleased(session: Session) -> bool:
    """Return whether unreleased heroes are listed; ``True`` until turned off.

    An unknown stored value is logged and read as ``True``: it is a display
    choice only.
    """
    stored = _setting(session, SHOW_UNRELEASED_SETTING)
    if stored is None or stored == "true":
        return True
    if stored == "false":
        return False
    _LOG.warning("Unknown unreleased heroes setting %r, using on", stored)
    return True


def set_show_unreleased(session: Session, *, on: bool) -> None:
    """Store whether unreleased heroes are listed (app-wide); flush, never commit.

    Raises:
        TypeError: ``on`` is not a ``bool``.

    """
    if not isinstance(on, bool):
        msg = f"on must be a bool, got {on!r}"
        raise TypeError(msg)
    _set_setting(session, SHOW_UNRELEASED_SETTING, "true" if on else "false")


def get_auto_archive(session: Session) -> bool:
    """Return whether a card update archives illegal heroes itself; ``False`` until on.

    An unknown stored value is logged and read as ``False``: archiving is never
    done without the user's say.
    """
    stored = _setting(session, AUTO_ARCHIVE_SETTING)
    if stored is None or stored == "false":
        return False
    if stored == "true":
        return True
    _LOG.warning("Unknown automatic archiving setting %r, using off", stored)
    return False


def set_auto_archive(session: Session, *, on: bool) -> None:
    """Store whether a card update archives illegal heroes; flush, never commit.

    Raises:
        TypeError: ``on`` is not a ``bool``.

    """
    if not isinstance(on, bool):
        msg = f"on must be a bool, got {on!r}"
        raise TypeError(msg)
    _set_setting(session, AUTO_ARCHIVE_SETTING, "true" if on else "false")


def get_pdf_layout(session: Session) -> str | None:
    """Return the saved PDF layout, ``None`` when none is saved.

    The text is opaque here (``pdf.settings`` owns its format).
    """
    return _setting(session, PDF_LAYOUT_SETTING)


def set_pdf_layout(session: Session, layout: str) -> None:
    """Save the PDF layout (app-wide); flush, never commit."""
    _set_setting(session, PDF_LAYOUT_SETTING, layout)


def delete_pdf_layout(session: Session) -> None:
    """Forget the saved PDF layout, if any; flush, never commit."""
    _delete_setting(session, PDF_LAYOUT_SETTING)


def get_card_data_applied(session: Session) -> str | None:
    """Return the card data version the decks were last moved to, if any."""
    return _setting(session, CARD_DATA_APPLIED_SETTING)


def set_card_data_applied(session: Session, version: str) -> None:
    """Record the card data version the decks were moved to; flush, never commit.

    Raises:
        ValueError: ``version`` is blank.

    """
    if not version.strip():
        msg = "version must name the card data version"
        raise ValueError(msg)
    _set_setting(session, CARD_DATA_APPLIED_SETTING, version)


def get_card_update_summary(session: Session) -> str | None:
    """Return the pending card update summary, ``None`` when there is none.

    The text is opaque here (``changes.card_update`` owns its format).
    """
    return _setting(session, CARD_UPDATE_SUMMARY_SETTING)


def set_card_update_summary(session: Session, summary: str) -> None:
    """Store the pending card update summary; flush, never commit."""
    _set_setting(session, CARD_UPDATE_SUMMARY_SETTING, summary)


def delete_card_update_summary(session: Session) -> None:
    """Forget the pending card update summary, if any; flush, never commit."""
    _delete_setting(session, CARD_UPDATE_SUMMARY_SETTING)
