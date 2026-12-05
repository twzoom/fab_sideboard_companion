"""Resolve a stored deck's matchups: load from the store, run the engine, read only.

``load_inputs`` loads a deck's ``DeckInputs`` (newest version, tags, rules,
matchups, stacking pair acknowledgments and the app-wide pitch warning
settings); ``engine.deck_resolution`` resolves them. ``resolve_matchup`` and ``resolve_all`` do both and return each
matchup's ``MatchupResult``. ``not_started`` lists the heroes legal in the
deck's format that have no matchup yet and that no class or tag matchup covers;
``covered`` the covered ones.

Same conventions as ``store/repo.py``: the ``Session`` comes first; nothing is
written or committed. ``cards`` is the ``CardDatabase`` of the deck's
``card_db_version`` (the caller loads and caches it); a versioned database of
another version raises ``ValueError``, an unversioned one (``version`` None,
test data) is not checked. ``load_inputs`` does not check the version.
``today`` is the system date (tests pass a fixed one).

The newest version is loaded leniently (``repo.load_latest``): cards the card
data can't read are left out and every result carries their Errors
(``repo.left_out_flags``). ``deck_checks`` returns the deck's own flags.
"""

from collections import Counter
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.flags import FlagSet
from fab_sideboard_companion.domain.loadout import DerivedLoadout, derive_default
from fab_sideboard_companion.engine import deck_resolution
from fab_sideboard_companion.engine.matching import covering_targets
from fab_sideboard_companion.formats.validate import validate_deck
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.models import decode_choice

if TYPE_CHECKING:
    import datetime as dt

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.enums import Format
    from fab_sideboard_companion.domain.flags import Flag
    from fab_sideboard_companion.domain.loadout import LoadoutChoice
    from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
    from fab_sideboard_companion.domain.tags import DeckTags
    from fab_sideboard_companion.domain.targets import Target
    from fab_sideboard_companion.store.models import Deck


def deck_checks(
    stored: repo.StoredDeckList,
    cards: CardDatabase,
    deck_format: Format,
    choice: LoadoutChoice | None,
    today: dt.date,
) -> tuple[Flag, ...]:
    """Return the deck checks of a loaded version, in ``FlagSet`` order.

    ``validate_deck``, the default loadout's warnings (empty slot, unused
    quiver, spare modular: ``derive_default`` with the saved ``choice`` and
    ``stored.modular_zones``; none
    for an overflowing loadout) and one Error per left-out card.
    """
    decklist = stored.decklist
    flags = validate_deck(decklist, cards, deck_format, today=today)
    kept = stored.loadout_choice(None if choice is None else Counter(choice))
    derived = derive_default(
        decklist.default_loadout, cards, decklist.hero, kept, stored.modular_zones
    )
    if isinstance(derived, DerivedLoadout):
        flags |= derived.flags
    return tuple(flags | FlagSet(repo.left_out_flags(stored.left_out, cards.version)))


def current_tags(
    session: Session, deck: Deck, decklist: DeckList, cards: CardDatabase
) -> DeckTags:
    """Return the deck's stored tags with rankings synced to ``decklist``.

    Nothing is written: save the result (``plans.save_tags``) when the tags
    are edited, so the synced rankings are kept. Known limit: a tag edit while
    a card is left out saves rankings synced without it, so the card rejoins at
    the bottom when it returns (role tags and ``core`` stay).

    Raises:
        ValueError: ``deck`` is not loaded in ``session``.
        UnknownCardError: a decklist card is missing from ``cards``.

    """
    stored = plans.load_tags(session, deck)
    return deck_resolution.sync_tags(stored, decklist, cards)


def _load_deck(session: Session, deck_id: int, cards: CardDatabase) -> Deck:
    deck = repo.get_deck(session, deck_id)
    if cards.version is not None and cards.version != deck.card_db_version:
        msg = (
            f"Deck {deck_id} ({deck.name!r}) uses card data "
            f"{deck.card_db_version}, not {cards.version}"
        )
        raise ValueError(msg)
    return deck


def load_inputs(
    session: Session,
    deck_id: int,
    cards: CardDatabase,
    *,
    matchups: tuple[Matchup, ...] | None = None,
) -> deck_resolution.DeckInputs:
    """Load what resolving the deck's matchups reads, from the newest version.

    ``matchups`` None loads every stored matchup, sorted by plan; a given tuple
    is resolved instead (``all_matchups`` holds the stored ones either way).
    ``cards`` may be another card
    data version than the deck's ``card_db_version`` (nothing is checked); the
    inputs belong to it, so load once per version to compare card data.

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.
        NoDeckVersionError: the deck has no version.
        UnknownCardError: the deck's hero is missing from ``cards``.

    """
    deck = repo.get_deck(session, deck_id)
    stored = repo.load_latest(session, deck, cards)
    every = tuple(plans.list_matchups(session, deck))
    return deck_resolution.DeckInputs(
        deck_id=deck_id,
        name=deck.name,
        format=deck.format,
        decklist=stored.decklist,
        loadout_choice=stored.loadout_choice(
            decode_choice(deck.default_loadout_choice)
        ),
        modular_zones=stored.modular_zones,
        tags=plans.load_tags(session, deck),
        rules=plans.list_rules(session, deck),
        matchups=every if matchups is None else matchups,
        all_matchups=every,
        pair_acks=plans.load_pair_acks(session, deck),
        left_out=repo.left_out_flags(stored.left_out, cards.version),
        pitch_warning=repo.get_pitch_warning(session),
    )


def resolve_matchup(
    session: Session,
    deck_id: int,
    key: PlanKey,
    cards: CardDatabase,
    *,
    today: dt.date,
) -> deck_resolution.MatchupResult:
    """Resolve the deck's matchup ``key`` (its hero pitchless).

    Raises:
        ValueError: the hero is not pitchless, or ``cards`` is another card
            data version than the deck's.
        DeckNotFoundError: no deck has ``deck_id``.
        MatchupNotFoundError: the deck has no matchup ``key``.
        LoadoutChoiceNeededError: the default loadout needs a choice.
        UnknownCardError: the deck's hero is missing from ``cards``.

    """
    if key.hero.pitch is not Pitch.WHITE:
        msg = f"Hero {key.hero} must be pitchless (Pitch.WHITE)"
        raise ValueError(msg)
    deck = _load_deck(session, deck_id, cards)
    matchup = plans.get_matchup(session, deck, key)
    if matchup is None:
        msg = f"Deck {deck_id} ({deck.name!r}) has no matchup {str(key)!r}"
        raise plans.MatchupNotFoundError(msg)
    inputs = load_inputs(session, deck_id, cards, matchups=(matchup,))
    return deck_resolution.resolve_deck_matchup(inputs, matchup, cards, today=today)


def resolve_all(
    session: Session, deck_id: int, cards: CardDatabase, *, today: dt.date
) -> list[deck_resolution.MatchupResult]:
    """Resolve every matchup of the deck, sorted by hero.

    Raises like ``resolve_matchup`` (without the hero and matchup checks);
    a deck without matchups returns ``[]`` after the same deck checks.
    """
    _load_deck(session, deck_id, cards)
    inputs = load_inputs(session, deck_id, cards)
    return deck_resolution.resolve_deck(inputs, cards, today=today)


def not_started(session: Session, deck_id: int, cards: CardDatabase) -> list[Card]:
    """Return the heroes legal in the deck's format without a matchup, by key.

    Every hero with a matchup is left out, whatever its status; a matchup
    whose hero is no longer legal adds nothing. So is every hero a class,
    talent or tag matchup covers (``covered``).

    Raises:
        ValueError: ``cards`` is another card data version than the deck's.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    return [card for card, by in _without_matchup(session, deck_id, cards) if not by]


def covered(
    session: Session, deck_id: int, cards: CardDatabase
) -> list[tuple[Card, tuple[Target, ...]]]:
    """Return the heroes without a matchup that a target matchup covers, by key.

    Each comes with the targets covering it. Raises like ``not_started``.
    """
    return [(card, by) for card, by in _without_matchup(session, deck_id, cards) if by]


def _without_matchup(
    session: Session, deck_id: int, cards: CardDatabase
) -> list[tuple[Card, tuple[Target, ...]]]:
    deck = _load_deck(session, deck_id, cards)
    matchups = plans.list_matchups(session, deck)
    taken = {matchup.hero for matchup in matchups}
    tags = plans.load_tags(session, deck)
    return [
        (card, covering_targets(matchups, tags, card))
        for card in cards.heroes(deck.format)
        if card.key not in taken
    ]
