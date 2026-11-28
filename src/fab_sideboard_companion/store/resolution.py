"""Resolve a stored deck's matchups: load everything, run the engine, read only.

``resolve_matchup`` and ``resolve_all`` load the deck's newest version, tags,
rules, matchups and stacking pair acknowledgments, run
``engine.matchup.resolve_matchup`` and return each matchup's resolved
configuration, open flags and status (``MatchupResult``). ``not_started``
lists the heroes legal in the deck's format that have no matchup yet.

Same conventions as ``store/repo.py``: the ``Session`` comes first; nothing is
written or committed. ``cards`` is the ``CardDatabase`` of the deck's
``card_db_version`` (the caller loads and caches it); a versioned database of
another version raises ``ValueError``, an unversioned one (``version`` None,
test data) is not checked. ``today`` is the system date (tests pass a fixed
one).

The start configuration is the deck's default loadout
(``derive_default`` with the saved choice) and its main deck
(``default_config``). A loadout that needs a choice has no default
configuration: ``LoadoutChoiceNeededError``, checked once per call before any
matchup.

The newest version is loaded leniently (``repo.load_latest``): cards the card
data can't read are left out and every result carries their Errors
(``repo.left_out_flags``). A matchup whose opponent hero is missing from
``cards`` is not resolved: it keeps the start configuration with the
``HERO_NOT_IN_DATA`` Error and the left-out Errors (M5's archiving handles
heroes that leave). ``deck_checks`` returns the deck's own flags.

Rankings: the stored rankings may be stale against the newest version, so the
tags are synced first (``current_tags``: ``DeckTags.sync_rankings``), in
memory only. Known limit: a card that leaves and returns while nothing saved
the tags in between keeps its stored slot instead of joining at the bottom
(writing synced rankings back at sync approval belongs to M5 change handling).
"""

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import UnknownCardError
from fab_sideboard_companion.domain.enums import FlagLevel, Pitch
from fab_sideboard_companion.domain.flags import Flag, FlagSet
from fab_sideboard_companion.domain.loadout import (
    DerivedLoadout,
    NeedsChoice,
    derive_default,
)
from fab_sideboard_companion.engine import matchup as engine_matchup
from fab_sideboard_companion.engine.config import Configuration, default_config
from fab_sideboard_companion.engine.resolve import ResolveInputs
from fab_sideboard_companion.engine.tags import inferred_tags
from fab_sideboard_companion.formats.validate import validate_deck
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.models import decode_choice

if TYPE_CHECKING:
    import datetime as dt

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card, CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.enums import Format, MatchupStatus
    from fab_sideboard_companion.domain.loadout import LoadoutChoice
    from fab_sideboard_companion.domain.matchup import Matchup
    from fab_sideboard_companion.domain.rules import Rule, RulePair
    from fab_sideboard_companion.domain.tags import DeckTags
    from fab_sideboard_companion.store.models import Deck

HERO_NOT_IN_DATA = "matchup.hero_not_in_data"
"""Error code: the matchup's opponent hero is missing from the card data."""


class LoadoutChoiceNeededError(ValueError):
    """The deck's default loadout overflows: the user must pick one first."""


@dataclass(frozen=True, slots=True)
class MatchupResult:
    """One resolved matchup: the stored matchup, its result, open flags, status.

    ``open_flags`` and ``status`` apply the matchup's acknowledgments and the
    deck's stacking pair acknowledgments (``engine.matchup``).
    """

    matchup: Matchup
    resolved: engine_matchup.ResolvedMatchup
    open_flags: tuple[Flag, ...]
    status: MatchupStatus
    start: Configuration
    """The default configuration the matchup started from (same for every
    matchup of one call): Out and In are the match deck's difference to it."""
    tags: DeckTags
    """The deck's tags with synced rankings (``current_tags``; the same value for
    every matchup of one call)."""


@dataclass(frozen=True, slots=True)
class _Plan:
    """Everything loaded once per call, shared by every matchup."""

    deck: Deck
    decklist: DeckList
    start: Configuration
    tags: DeckTags
    rules: tuple[Rule, ...]
    pair_acks: frozenset[RulePair]
    left_out: tuple[Flag, ...]
    """The Errors of the cards the decklist leaves out."""


def deck_checks(
    stored: repo.StoredDeckList,
    cards: CardDatabase,
    deck_format: Format,
    choice: LoadoutChoice | None,
    today: dt.date,
) -> tuple[Flag, ...]:
    """Return the deck checks of a loaded version, in ``FlagSet`` order.

    ``validate_deck``, the default loadout's warnings (empty slot, unused
    quiver, spare modular: ``derive_default`` with the saved ``choice``; none
    for an overflowing loadout) and one Error per left-out card.
    """
    decklist = stored.decklist
    flags = validate_deck(decklist, cards, deck_format, today=today)
    kept = stored.loadout_choice(None if choice is None else Counter(choice))
    derived = derive_default(decklist.default_loadout, cards, decklist.hero, kept)
    if isinstance(derived, DerivedLoadout):
        flags |= derived.flags
    return tuple(flags | FlagSet(repo.left_out_flags(stored.left_out, cards.version)))


def current_tags(
    session: Session, deck: Deck, decklist: DeckList, cards: CardDatabase
) -> DeckTags:
    """Return the deck's stored tags with rankings synced to ``decklist``.

    Nothing is written: save the result (``plans.save_tags``) when the tags
    are edited, so the synced rankings are kept.

    Raises:
        ValueError: ``deck`` is not loaded in ``session``.
        UnknownCardError: a decklist card is missing from ``cards``.

    """
    stored = plans.load_tags(session, deck)
    inferred = {key: inferred_tags(cards.get(key)) for key in decklist.card_keys}
    return stored.sync_rankings(inferred)


def _load_deck(session: Session, deck_id: int, cards: CardDatabase) -> Deck:
    deck = repo.get_deck(session, deck_id)
    if cards.version is not None and cards.version != deck.card_db_version:
        msg = (
            f"Deck {deck_id} ({deck.name!r}) uses card data "
            f"{deck.card_db_version}, not {cards.version}"
        )
        raise ValueError(msg)
    return deck


def _load_plan(session: Session, deck: Deck, cards: CardDatabase) -> _Plan:
    """Load what every matchup shares; ``deck`` comes from ``_load_deck``."""
    stored = repo.load_latest(session, deck, cards)
    decklist = stored.decklist
    derived = derive_default(
        decklist.default_loadout,
        cards,
        decklist.hero,
        stored.loadout_choice(decode_choice(deck.default_loadout_choice)),
    )
    if isinstance(derived, NeedsChoice):
        msg = (
            f"Deck {deck.id} ({deck.name!r}) needs a default loadout choice "
            "before its matchups can be resolved"
        )
        raise LoadoutChoiceNeededError(msg)
    return _Plan(
        deck=deck,
        decklist=decklist,
        start=default_config(decklist, derived),
        tags=current_tags(session, deck, decklist, cards),
        rules=plans.list_rules(session, deck),
        pair_acks=plans.load_pair_acks(session, deck),
        left_out=repo.left_out_flags(stored.left_out, cards.version),
    )


def _unresolved(
    plan: _Plan, matchup: Matchup, cards: CardDatabase
) -> engine_matchup.ResolvedMatchup:
    """Return the start configuration with the gone hero's Error."""
    name = matchup.hero.name
    data = "the card data"
    if cards.version is not None:
        data += f" {cards.version}"
    flag = Flag.create(
        FlagLevel.ERROR,
        HERO_NOT_IN_DATA,
        f"{name} is not in {data}",
        str(matchup.hero),
        condition={"hero": name, "version": cards.version},
    )
    config = Configuration(
        plan.start.match_deck, plan.start.loadout, FlagSet([flag, *plan.left_out])
    )
    return engine_matchup.ResolvedMatchup(config, ())


def _resolve(
    plan: _Plan, matchup: Matchup, cards: CardDatabase, today: dt.date
) -> MatchupResult:
    try:
        cards.get(matchup.hero)
    except UnknownCardError:
        resolved = _unresolved(plan, matchup, cards)
    else:
        inputs = ResolveInputs(plan.decklist, cards, plan.tags, plan.rules, matchup)
        found = engine_matchup.resolve_matchup(
            plan.start, inputs, fmt=plan.deck.format, today=today
        )
        resolved = engine_matchup.ResolvedMatchup(
            found.config.with_flags(plan.left_out), found.stacking
        )
    return MatchupResult(
        matchup=matchup,
        resolved=resolved,
        open_flags=engine_matchup.open_flags(resolved, matchup, plan.pair_acks),
        status=engine_matchup.matchup_status(resolved, matchup, plan.pair_acks),
        start=plan.start,
        tags=plan.tags,
    )


def resolve_matchup(
    session: Session,
    deck_id: int,
    hero: CardKey,
    cards: CardDatabase,
    *,
    today: dt.date,
) -> MatchupResult:
    """Resolve the deck's matchup against ``hero`` (pitchless).

    Raises:
        ValueError: ``hero`` is not pitchless, or ``cards`` is another card
            data version than the deck's.
        DeckNotFoundError: no deck has ``deck_id``.
        MatchupNotFoundError: the deck has no matchup against ``hero``.
        LoadoutChoiceNeededError: the default loadout needs a choice.
        UnknownCardError: the deck's hero is missing from ``cards``.

    """
    if hero.pitch is not Pitch.WHITE:
        msg = f"Hero {hero} must be pitchless (Pitch.WHITE)"
        raise ValueError(msg)
    deck = _load_deck(session, deck_id, cards)
    matchup = plans.get_matchup(session, deck, hero)
    if matchup is None:
        msg = f"Deck {deck_id} ({deck.name!r}) has no matchup against {hero.name!r}"
        raise plans.MatchupNotFoundError(msg)
    return _resolve(_load_plan(session, deck, cards), matchup, cards, today)


def resolve_all(
    session: Session, deck_id: int, cards: CardDatabase, *, today: dt.date
) -> list[MatchupResult]:
    """Resolve every matchup of the deck, sorted by hero.

    Raises like ``resolve_matchup`` (without the hero and matchup checks);
    a deck without matchups returns ``[]`` after the same deck checks.
    """
    plan = _load_plan(session, _load_deck(session, deck_id, cards), cards)
    matchups = plans.list_matchups(session, plan.deck)
    return [_resolve(plan, matchup, cards, today) for matchup in matchups]


def not_started(session: Session, deck_id: int, cards: CardDatabase) -> list[Card]:
    """Return the heroes legal in the deck's format without a matchup, by key.

    Every hero with a matchup is left out, whatever its status; a matchup
    whose hero is no longer legal adds nothing.

    Raises:
        ValueError: ``cards`` is another card data version than the deck's.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    deck = _load_deck(session, deck_id, cards)
    taken = {matchup.hero for matchup in plans.list_matchups(session, deck)}
    return [card for card in cards.heroes(deck.format) if card.key not in taken]
