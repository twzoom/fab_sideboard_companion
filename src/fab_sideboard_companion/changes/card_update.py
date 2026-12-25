"""Move every saved deck to new card data and summarize what changed.

``apply_card_data`` moves every deck to the installed card data at once (no
review, owner decision) and stores a pending ``CardUpdateSummary`` as an
app setting, which stays until ``dismiss_summary`` (the app calls it for a
summary without flagged decks once it has shown it). ``pending_summary`` reads
it, ``summary_lines`` renders it as plain text. Same conventions as
``store/repo.py``: the ``Session`` comes first; writes flush, never commit.

Legality overrides apply to old card data too: an override entry that doesn't
fit an old version makes that version unloadable, so no card changes are listed
and every current flag of its decks counts as new (accepted,
``docs/card_data.md``).
"""

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, ValidationError

from fab_sideboard_companion.cards.database import CardDataError, UnknownCardError
from fab_sideboard_companion.cards.legality import LegalityError
from fab_sideboard_companion.changes.matchup_lifecycle import (
    Lifecycle,
    suggest_new_heroes,
    sync_archive,
)
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckListError
from fab_sideboard_companion.domain.enums import FlagLevel, Format, MatchupStatus
from fab_sideboard_companion.engine import deck_resolution
from fab_sideboard_companion.store import repo, resolution
from fab_sideboard_companion.store.models import decode_choice

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Callable

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card
    from fab_sideboard_companion.domain.flags import Flag
    from fab_sideboard_companion.domain.matchup import PlanKey
    from fab_sideboard_companion.store.models import Deck

_UNLOADABLE = (CardDataError, LegalityError, OSError)
"""Why old card data can't be loaded (a missing download is an ``OSError``)."""

_UNREADABLE = (DeckListError, UnknownCardError, repo.NoDeckVersionError)
"""Why a stored deck can't be read with some card data."""

NO_COMPARISON = (
    "The old card data could not be loaded, so new heroes and legality changes "
    "are not listed."
)
_NEEDS_CHOICE = "needs a default loadout choice"
_LOG = logging.getLogger(__name__)


class _Stored(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")


class NewHero(_Stored):
    """A hero the old data did not have, with the formats it is legal in."""

    key: CardKey
    formats: tuple[Format, ...]


class FormatChanges(_Stored):
    """One format's legality changes among the cards of both versions."""

    format: Format
    banned: tuple[CardKey, ...] = ()
    unbanned: tuple[CardKey, ...] = ()
    legal: tuple[CardKey, ...] = ()
    """Newly legal."""
    not_legal: tuple[CardKey, ...] = ()
    """No longer legal."""


class CardChanges(_Stored):
    """What differs between two card data versions (back faces left out).

    ``formats`` holds only the formats with a change, ``living_legends`` the
    heroes that became Living Legends (not also "no longer legal" in CC).
    """

    new_heroes: tuple[NewHero, ...] = ()
    formats: tuple[FormatChanges, ...] = ()
    living_legends: tuple[CardKey, ...] = ()
    new_cards: int = 0
    gone: tuple[CardKey, ...] = ()


class NewFlag(_Stored):
    """A deck-check Error or Warning the deck didn't have before."""

    level: FlagLevel
    message: str


class FlaggedDeck(_Stored):
    """A deck the update raised something new on.

    ``not_ready`` names the matchups (hero, then any variant) that were Ready and
    no longer are,
    ``reason`` says why the deck can't be read or resolved any more.
    """

    deck_id: int
    name: str
    flags: tuple[NewFlag, ...] = ()
    """Errors first."""
    not_ready: tuple[str, ...] = ()
    reason: str | None = None
    archived: tuple[str, ...] = ()
    restored: tuple[str, ...] = ()


class MovedDeck(_Stored):
    """A moved deck with nothing new."""

    deck_id: int
    name: str
    archived: tuple[str, ...] = ()
    """Heroes whose matchup the update archived."""
    restored: tuple[str, ...] = ()
    """Heroes whose matchup the update restored."""


class CardUpdateSummary(_Stored):
    """What one update (or several not yet dismissed) changed.

    ``cards`` is ``None`` when the old card data could not be loaded.
    ``moved`` holds the ids of every moved deck, deleted ones included.
    """

    from_version: str
    to_version: str
    cards: CardChanges | None
    moved: tuple[int, ...] = ()
    flagged: tuple[FlaggedDeck, ...] = ()
    unflagged_decks: tuple[MovedDeck, ...] = ()

    @property
    def deck_count(self) -> int:
        """The number of decks moved."""
        return len(self.moved)

    @property
    def unflagged(self) -> tuple[str, ...]:
        """The names of the moved decks with nothing new, sorted."""
        return tuple(
            sorted(
                deck.name
                for deck in self.unflagged_decks
                if not (deck.archived or deck.restored)
            )
        )

    @property
    def has_lifecycle(self) -> bool:
        """Whether any deck had a matchup archived or restored (never quiet)."""
        return any(
            deck.archived or deck.restored
            for deck in (*self.flagged, *self.unflagged_decks)
        )


@dataclass(frozen=True, slots=True)
class _DeckState:
    """A deck as far as one card data version can read and resolve it."""

    checks: tuple[Flag, ...] = ()
    ready: tuple[PlanKey, ...] = ()
    reason: str | None = None


def _deck_id(deck: Deck) -> int:
    if deck.id is None:
        msg = f"deck {deck.name!r} is not saved"
        raise ValueError(msg)
    return deck.id


def _playable(cards: CardDatabase) -> dict[CardKey, Card]:
    return {card.key: card for card in cards if not card.is_back_face}


def _format_changes(
    fmt: Format,
    both: list[tuple[Card, Card]],
    living_legends: set[CardKey],
) -> FormatChanges:
    banned: list[CardKey] = []
    unbanned: list[CardKey] = []
    legal: list[CardKey] = []
    not_legal: list[CardKey] = []
    for before, after in both:
        was_legal = before.legality.get(fmt, False)
        is_legal = after.legality.get(fmt, False)
        was_banned = before.banned.get(fmt, False)
        is_banned = after.banned.get(fmt, False)
        if is_banned and not was_banned:
            banned.append(after.key)
        elif was_legal and not is_legal:
            if fmt is not Format.CC or after.key not in living_legends:
                not_legal.append(after.key)
        elif was_banned and not is_banned and is_legal:
            unbanned.append(after.key)
        elif is_legal and not was_legal and not is_banned:
            legal.append(after.key)
    return FormatChanges(
        format=fmt,
        banned=tuple(banned),
        unbanned=tuple(unbanned),
        legal=tuple(legal),
        not_legal=tuple(not_legal),
    )


def card_changes(old: CardDatabase, new: CardDatabase) -> CardChanges:
    """Return what ``new`` changes against ``old``; lists are sorted by card."""
    before = _playable(old)
    after = _playable(new)
    heroes: dict[CardKey, list[Format]] = {}
    for fmt in Format:
        for hero in new.heroes(fmt):
            if hero.key not in old:
                heroes.setdefault(hero.key, []).append(fmt)
    both = [(before[key], after[key]) for key in sorted(before.keys() & after.keys())]
    legends = [
        now.key for was, now in both if now.living_legend and not was.living_legend
    ]
    formats = (_format_changes(fmt, both, set(legends)) for fmt in Format)
    return CardChanges(
        new_heroes=tuple(
            NewHero(key=key, formats=tuple(heroes[key])) for key in sorted(heroes)
        ),
        formats=tuple(
            found
            for found in formats
            if found.banned or found.unbanned or found.legal or found.not_legal
        ),
        living_legends=tuple(legends),
        new_cards=len(after.keys() - before.keys()),
        gone=tuple(sorted(before.keys() - after.keys())),
    )


def _deck_state(
    session: Session, deck: Deck, cards: CardDatabase, today: dt.date
) -> _DeckState:
    deck_id = _deck_id(deck)
    try:
        stored = repo.load_latest(session, deck, cards)
    except _UNREADABLE as error:
        return _DeckState(reason=str(error))
    choice = decode_choice(deck.default_loadout_choice)
    checks = resolution.deck_checks(stored, cards, deck.format, choice, today)
    try:
        inputs = resolution.load_inputs(session, deck_id, cards)
        results = deck_resolution.resolve_deck(inputs, cards, today=today)
    except deck_resolution.LoadoutChoiceNeededError:
        return _DeckState(checks, reason=_NEEDS_CHOICE)
    ready = tuple(r.matchup.key for r in results if r.status is MatchupStatus.READY)
    return _DeckState(checks, ready)


def _newly_flagged(
    deck_id: int,
    name: str,
    old: _DeckState | None,
    new: _DeckState,
    lifecycle: Lifecycle,
) -> FlaggedDeck | None:
    """Return what ``new`` has that ``old`` (None: unknown) did not, if anything.

    New are: a deck-check Error or Warning fingerprint, a matchup that left
    Ready (archived ones aside), and a deck newly unreadable or needing a
    loadout choice.
    """
    had = set() if old is None else {flag.fingerprint for flag in old.checks}
    flags = tuple(
        NewFlag(level=flag.level, message=flag.message)
        for flag in new.checks
        if flag.level is not FlagLevel.INFO and flag.fingerprint not in had
    )
    ready = () if old is None else old.ready
    gone = set(lifecycle.archived)
    not_ready = tuple(
        str(plan) for plan in ready if plan not in new.ready and plan.hero not in gone
    )
    new_reason = old is None or old.reason is None
    reason = new.reason if new_reason else None
    if not flags and not not_ready and reason is None:
        return None
    return FlaggedDeck(
        deck_id=deck_id,
        name=name,
        flags=flags,
        not_ready=not_ready,
        reason=reason,
        archived=_names(lifecycle.archived),
        restored=_names(lifecycle.restored),
    )


def _names(keys: tuple[CardKey, ...]) -> tuple[str, ...]:
    return tuple(key.name for key in keys)


type _Moves = tuple[tuple[str, ...], tuple[str, ...]]
"""The archived and the restored heroes of one deck."""


def _cancel(earlier: _Moves, later: _Moves) -> _Moves:
    """Merge (archived, restored) of two updates: opposite moves cancel out."""
    archived = (set(earlier[0]) | set(later[0])) - set(later[1]) - set(earlier[1])
    restored = (set(earlier[1]) | set(later[1])) - set(later[0]) - set(earlier[0])
    return tuple(sorted(archived)), tuple(sorted(restored))


def _combine(earlier: FlaggedDeck, later: FlaggedDeck) -> FlaggedDeck:
    """Return ``later`` with everything ``earlier`` listed too (owner decision).

    Flags are united without duplicates, errors first, as are the heroes no
    longer Ready; the reason is the later one, else the earlier one. ``_merge``
    sets the archived and restored heroes.
    """
    flags = dict.fromkeys((*later.flags, *earlier.flags))
    return later.model_copy(
        update={
            "flags": tuple(sorted(flags, key=lambda f: f.level is not FlagLevel.ERROR)),
            "not_ready": tuple(sorted({*earlier.not_ready, *later.not_ready})),
            "reason": later.reason or earlier.reason,
        }
    )


def _moves(summary: CardUpdateSummary) -> dict[int, _Moves]:
    """Return the (archived, restored) heroes of every deck of ``summary``."""
    return {
        deck.deck_id: (deck.archived, deck.restored)
        for deck in (*summary.flagged, *summary.unflagged_decks)
    }


def _merge(earlier: CardUpdateSummary, later: CardUpdateSummary) -> CardUpdateSummary:
    """Return ``later`` with the decks of the not yet dismissed ``earlier``.

    A deck may be flagged in only one of them: its archived and restored heroes
    come from both all the same.
    """
    before, after = _moves(earlier), _moves(later)
    none: _Moves = ((), ())

    def settled[D: (FlaggedDeck, MovedDeck)](deck: D) -> D:
        key = deck.deck_id
        archived, restored = _cancel(before.get(key, none), after.get(key, none))
        return deck.model_copy(update={"archived": archived, "restored": restored})

    flagged = {deck.deck_id: deck for deck in later.flagged}
    for deck in earlier.flagged:
        newer = flagged.get(deck.deck_id)
        flagged[deck.deck_id] = deck if newer is None else _combine(deck, newer)
    unflagged = {
        deck.deck_id: deck
        for deck in (*earlier.unflagged_decks, *later.unflagged_decks)
    }
    return later.model_copy(
        update={
            "from_version": earlier.from_version,
            "moved": tuple(sorted({*earlier.moved, *later.moved})),
            "flagged": tuple(settled(deck) for deck in flagged.values()),
            "unflagged_decks": tuple(
                settled(deck) for key, deck in unflagged.items() if key not in flagged
            ),
        }
    )


def _stored_summary(session: Session) -> CardUpdateSummary | None:
    stored = repo.get_card_update_summary(session)
    if stored is None:
        return None
    try:
        return CardUpdateSummary.model_validate_json(stored)
    except ValidationError as error:
        _LOG.warning("Unreadable card update summary, ignoring it: %s", error)
        return None


def _old_loader(
    new: CardDatabase, load_old: Callable[[str], CardDatabase]
) -> Callable[[str], CardDatabase | None]:
    """Return ``load_old`` loading each version once, ``None`` when it can't."""
    loaded: dict[str, CardDatabase | None] = {new.version or "": new}

    def old_data(version: str) -> CardDatabase | None:
        if version not in loaded:
            try:
                loaded[version] = load_old(version)
            except _UNLOADABLE as error:
                _LOG.warning("Could not load the card data %s: %s", version, error)
                loaded[version] = None
        return loaded[version]

    return old_data


@dataclass(frozen=True, slots=True)
class _Update:
    """The card data being applied and what it is compared with."""

    new: CardDatabase
    old_data: Callable[[str], CardDatabase | None]
    today: dt.date
    new_heroes: frozenset[CardKey]


def _move_decks(
    session: Session, decks: list[Deck], update: _Update
) -> tuple[tuple[FlaggedDeck, ...], tuple[MovedDeck, ...]]:
    """Move ``decks`` to the update's data; return those with something new."""
    new, old_data, today = update.new, update.old_data, update.today
    new_heroes = update.new_heroes
    auto_archive = repo.get_auto_archive(session)
    flagged: list[FlaggedDeck] = []
    unflagged: list[MovedDeck] = []
    for deck in decks:
        deck_id = _deck_id(deck)
        old = old_data(deck.card_db_version)
        before = None if old is None else _deck_state(session, deck, old, today)
        lifecycle = sync_archive(session, deck, new, auto_archive=auto_archive)
        suggest_new_heroes(session, deck, new_heroes, new, today)
        after = _deck_state(session, deck, new, today)
        repo.set_card_db_version(session, deck, new.version or "")
        found = _newly_flagged(deck_id, deck.name, before, after, lifecycle)
        if found is None:
            unflagged.append(
                MovedDeck(
                    deck_id=deck_id,
                    name=deck.name,
                    archived=_names(lifecycle.archived),
                    restored=_names(lifecycle.restored),
                )
            )
        else:
            flagged.append(found)
    return tuple(flagged), tuple(unflagged)


def apply_card_data(
    session: Session,
    new: CardDatabase,
    *,
    load_old: Callable[[str], CardDatabase],
    today: dt.date,
) -> CardUpdateSummary | None:
    """Move every deck to ``new`` and store the pending summary; flush, no commit.

    ``load_old`` loads an earlier card data version; one that can't be loaded
    gives no card comparison, or counts a deck's current flags as new. A deck's
    ``modified_at`` is not changed. A summary not yet dismissed is merged in.
    Returns the pending summary, or ``None`` when there was nothing to move and
    ``new`` was already applied, or when no earlier version is known (a first
    run: only ``new``'s version is recorded).

    Raises:
        ValueError: ``new`` has no version.

    """
    version = new.version
    if version is None:
        msg = "new must be versioned card data"
        raise ValueError(msg)
    applied = repo.get_card_data_applied(session)
    decks = [d for d in repo.list_decks(session) if d.card_db_version != version]
    if not decks and applied == version:
        return None
    previous = applied
    if decks and applied in (None, version):
        previous = max(deck.card_db_version for deck in decks)
    repo.set_card_data_applied(session, version)
    if previous is None:
        return None

    old_data = _old_loader(new, load_old)
    moved = tuple(sorted(_deck_id(deck) for deck in decks))
    compared = old_data(previous)
    heroes = (
        frozenset()
        if compared is None
        else frozenset(hero.key for hero in card_changes(compared, new).new_heroes)
    )
    flagged, unflagged = _move_decks(
        session, decks, _Update(new, old_data, today, heroes)
    )
    summary = CardUpdateSummary(
        from_version=previous,
        to_version=version,
        cards=None if compared is None else card_changes(compared, new),
        moved=moved,
        flagged=flagged,
        unflagged_decks=unflagged,
    )
    earlier = _stored_summary(session)
    if earlier is not None:
        summary = _merge(earlier, summary)
        first = old_data(earlier.from_version)
        if first is not None:
            summary = summary.model_copy(update={"cards": card_changes(first, new)})
    repo.set_card_update_summary(session, summary.model_dump_json())
    return summary


def pending_summary(session: Session) -> CardUpdateSummary | None:
    """Return the summary not yet dismissed, without decks deleted since.

    Deleted decks are dropped from its lists, not from ``deck_count``. An
    unreadable stored value (also one of a changed model) is logged and read
    as none.
    """
    summary = _stored_summary(session)
    if summary is None:
        return None
    saved = {deck.id for deck in repo.list_decks(session)}
    return summary.model_copy(
        update={
            "flagged": tuple(d for d in summary.flagged if d.deck_id in saved),
            "unflagged_decks": tuple(
                d for d in summary.unflagged_decks if d.deck_id in saved
            ),
        }
    )


def dismiss_summary(session: Session) -> None:
    """Forget the pending summary, if any; flush, never commit."""
    repo.delete_card_update_summary(session)


def _count(number: int, what: str) -> str:
    return f"{number} {what}{'' if number == 1 else 's'}"


def _listed(keys: tuple[CardKey, ...]) -> str:
    # "; " because card names may contain commas.
    return "; ".join(str(key) for key in keys)


def _card_lines(cards: CardChanges) -> list[str]:
    lines: list[str] = []
    if cards.new_heroes:
        heroes = "; ".join(
            f"{hero.key} ({', '.join(fmt.value for fmt in hero.formats)})"
            for hero in cards.new_heroes
        )
        lines.append(f"New heroes: {heroes}")
    for changes in cards.formats:
        sections = (
            ("banned", changes.banned),
            ("unbanned", changes.unbanned),
            ("newly legal", changes.legal),
            ("no longer legal", changes.not_legal),
        )
        lines.extend(
            f"{changes.format.value}: {label} {_listed(keys)}"
            for label, keys in sections
            if keys
        )
    if cards.living_legends:
        lines.append(f"Living Legend: {_listed(cards.living_legends)}")
    if cards.gone:
        lines.append(f"Gone from the card data: {_listed(cards.gone)}")
    return lines


def lifecycle_lines(
    archived: tuple[str, ...], restored: tuple[str, ...]
) -> tuple[str, ...]:
    """Return the archive and restore lines of one deck (empty when none)."""
    lines: list[str] = []
    if archived:
        lines.append(f"Archived (no longer legal): {'; '.join(archived)}")
    if restored:
        lines.append(f"Restored (legal again): {'; '.join(restored)}")
    return tuple(lines)


def _deck_line(deck: FlaggedDeck) -> str:
    parts: list[str] = []
    for level in (FlagLevel.ERROR, FlagLevel.WARNING):
        number = sum(flag.level is level for flag in deck.flags)
        if number:
            parts.append(_count(number, f"new {level.value}"))
    if deck.not_ready:
        parts.append(f"no longer Ready: {'; '.join(deck.not_ready)}")
    if deck.reason is not None:
        parts.append(deck.reason)
    return f"  {deck.name}: {'; '.join(parts)}"


def summary_lines(summary: CardUpdateSummary) -> list[str]:
    """Return the summary as plain text lines (the fetch script prints them)."""
    header = (
        f"Card data {summary.from_version} -> {summary.to_version}, "
        f"applied to {_count(summary.deck_count, 'deck')}"
    )
    cards = summary.cards
    if cards is None:
        body = [NO_COMPARISON]
    else:
        counts: list[str] = []
        if cards.new_cards:
            counts.append(_count(cards.new_cards, "new card"))
        if cards.gone:
            counts.append(f"{_count(len(cards.gone), 'card')} gone")
        if counts:
            header += f" ({', '.join(counts)})"
        body = _card_lines(cards)
    if summary.flagged:
        body.append("Newly flagged decks:")
        body.extend(_deck_line(deck) for deck in summary.flagged)
    for deck in (*summary.flagged, *summary.unflagged_decks):
        body.extend(
            f"  {deck.name}: {line}"
            for line in lifecycle_lines(deck.archived, deck.restored)
        )
    if summary.unflagged:
        body.append(f"{', '.join(summary.unflagged)}: nothing new.")
    return [header, *(body or ["Nothing else changed."])]


__all__ = [
    "NO_COMPARISON",
    "CardChanges",
    "CardUpdateSummary",
    "FlaggedDeck",
    "FormatChanges",
    "MovedDeck",
    "NewFlag",
    "NewHero",
    "apply_card_data",
    "card_changes",
    "dismiss_summary",
    "lifecycle_lines",
    "pending_summary",
    "summary_lines",
]
