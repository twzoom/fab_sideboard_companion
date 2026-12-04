"""Resolve a deck's matchups from in-memory inputs; no database session.

``DeckInputs`` is everything resolution reads about one deck
(``store.resolution.load_inputs`` loads it; it can be built or changed in
memory). ``resolve_deck`` resolves every matchup of the inputs,
``resolve_deck_matchup`` one matchup, which need not be among them; both run
``engine.matchup.resolve_matchup`` (spec "Resolution order") and return each
matchup's resolved configuration, open flags and status (``MatchupResult``).
``today`` is the system date (tests pass a fixed one).

The start configuration is the deck's default loadout
(``derive_default`` with the saved choice) and its main deck
(``default_config``). A loadout that needs a choice has no default
configuration: ``LoadoutChoiceNeededError``, checked once per call before any
matchup.

Every result carries the Errors of the cards the decklist leaves out
(``DeckInputs.left_out``). A matchup whose opponent hero is missing from
``cards`` is not resolved: it keeps the start configuration with the
``HERO_NOT_IN_DATA`` Error and the left-out Errors (M5's archiving handles
heroes that leave). A matchup target (``domain.targets``) is no card and
resolves like any matchup.

Rankings: the stored rankings may be stale against the decklist, so the tags
are synced first (``sync_tags``: ``DeckTags.sync_rankings``), in memory only.
Known limit: a card that leaves and returns while nothing saved the tags in
between keeps its stored slot instead of joining at the bottom (writing synced
rankings back at sync approval belongs to M5 change handling).
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import FlagLevel, MatchupStatus, PlanKind
from fab_sideboard_companion.domain.flags import Flag, FlagSet
from fab_sideboard_companion.domain.loadout import NeedsChoice, derive_default
from fab_sideboard_companion.domain.pitch_warning import DEFAULT_PITCH_WARNING
from fab_sideboard_companion.domain.targets import parse_target
from fab_sideboard_companion.engine import matchup as engine_matchup
from fab_sideboard_companion.engine.config import Configuration, default_config
from fab_sideboard_companion.engine.resolve import ResolveInputs
from fab_sideboard_companion.engine.tags import inferred_tags

if TYPE_CHECKING:
    import datetime as dt
    from collections import Counter

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.enums import Format, TurnOrder
    from fab_sideboard_companion.domain.loadout import ModularZones
    from fab_sideboard_companion.domain.matchup import Matchup
    from fab_sideboard_companion.domain.pitch_warning import PitchWarningSettings
    from fab_sideboard_companion.domain.rules import Rule, RulePair
    from fab_sideboard_companion.domain.tags import DeckTags

HERO_NOT_IN_DATA = "matchup.hero_not_in_data"
"""Error code: the matchup's opponent hero is missing from the card data."""


class LoadoutChoiceNeededError(ValueError):
    """The deck's default loadout overflows: the user must pick one first."""


@dataclass(frozen=True, slots=True)
class DeckInputs:
    """Everything resolution reads about one deck, apart from the card data.

    The card data is passed to each function, but the inputs belong to the card
    data they were loaded with (``decklist`` and ``left_out`` come from it, and
    the left-out Errors name its version): to compare card data, load once per
    version. Passing other ``cards`` is valid only when they read every card of
    the decklist.
    """

    deck_id: int
    """Only used in messages, like ``name``."""
    name: str
    format: Format
    decklist: DeckList
    loadout_choice: Counter[CardKey] | None
    """The saved default loadout choice, without left-out equipment."""
    tags: DeckTags
    """As stored: the rankings are synced when resolving."""
    rules: tuple[Rule, ...]
    matchups: tuple[Matchup, ...]
    """Resolved in this order."""
    pair_acks: frozenset[RulePair]
    modular_zones: ModularZones = ()
    """The saved slots of modular equipment (a placement preference)."""
    left_out: tuple[Flag, ...] = ()
    """The Errors of the cards the decklist leaves out."""
    pitch_warning: PitchWarningSettings = DEFAULT_PITCH_WARNING
    """The app-wide pitch warning settings."""
    all_matchups: tuple[Matchup, ...] = ()
    """Every stored matchup, also when ``matchups`` holds only some: a plan
    reads its hero's other plans (``hero_plans``)."""

    def __post_init__(self) -> None:
        """Freeze the rules and matchups."""
        object.__setattr__(self, "rules", tuple(self.rules))
        object.__setattr__(self, "matchups", tuple(self.matchups))
        object.__setattr__(self, "all_matchups", tuple(self.all_matchups))

    def hero_plans(self, hero: CardKey) -> list[Matchup]:
        """Return the deck's plans against ``hero``, sorted by plan.

        ``matchups`` overrides ``all_matchups`` for the plans in both.
        """
        found = {
            m.key: m for m in (*self.all_matchups, *self.matchups) if m.hero == hero
        }
        return [found[key] for key in sorted(found)]

    def plain_turn_order(self, hero: CardKey) -> TurnOrder | None:
        """Return the own turn order of the plain matchup against ``hero``."""
        plain = (m for m in self.hero_plans(hero) if m.kind is PlanKind.PLAIN)
        return next((m.turn_order for m in plain), None)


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
    """The deck's tags with synced rankings (``sync_tags``; the same value for
    every matchup of one call)."""
    plain_turn_order: TurnOrder | None = None
    """The turn order chosen in the hero's plain matchup, which the built-in
    variants prefer (``Matchup.effective_turn_order``)."""


@dataclass(frozen=True, slots=True)
class _Prepared:
    """What every matchup of one call shares."""

    inputs: DeckInputs
    cards: CardDatabase
    start: Configuration
    tags: DeckTags


def sync_tags(tags: DeckTags, decklist: DeckList, cards: CardDatabase) -> DeckTags:
    """Return ``tags`` with rankings synced to ``decklist``.

    Raises:
        UnknownCardError: a decklist card is missing from ``cards``.

    """
    inferred = {key: inferred_tags(cards.get(key)) for key in decklist.card_keys}
    return tags.sync_rankings(inferred)


def _prepare(inputs: DeckInputs, cards: CardDatabase) -> _Prepared:
    decklist = inputs.decklist
    derived = derive_default(
        decklist.default_loadout,
        cards,
        decklist.hero,
        inputs.loadout_choice,
        inputs.modular_zones,
    )
    if isinstance(derived, NeedsChoice):
        msg = (
            f"Deck {inputs.deck_id} ({inputs.name!r}) needs a default loadout "
            "choice before its matchups can be resolved"
        )
        raise LoadoutChoiceNeededError(msg)
    return _Prepared(
        inputs=inputs,
        cards=cards,
        start=default_config(decklist, derived),
        tags=sync_tags(inputs.tags, decklist, cards),
    )


def _unresolved(
    prepared: _Prepared, matchup: Matchup
) -> engine_matchup.ResolvedMatchup:
    """Return the start configuration with the gone hero's Error."""
    name = matchup.hero.name
    version = prepared.cards.version
    data = "the card data"
    if version is not None:
        data += f" {version}"
    flag = Flag.create(
        FlagLevel.ERROR,
        HERO_NOT_IN_DATA,
        f"{name} is not in {data}",
        str(matchup.hero),
        condition={"hero": name, "version": version},
    )
    start = prepared.start
    config = Configuration(
        start.match_deck, start.loadout, FlagSet([flag, *prepared.inputs.left_out])
    )
    return engine_matchup.ResolvedMatchup(config, ())


def _resolve(prepared: _Prepared, matchup: Matchup, today: dt.date) -> MatchupResult:
    inputs = prepared.inputs
    cards = prepared.cards
    if parse_target(matchup.hero.name) is None and matchup.hero not in cards:
        resolved = _unresolved(prepared, matchup)
    else:
        found = engine_matchup.resolve_matchup(
            prepared.start,
            ResolveInputs(inputs.decklist, cards, prepared.tags, inputs.rules, matchup),
            fmt=inputs.format,
            today=today,
            pitch_warning=inputs.pitch_warning,
        )
        resolved = engine_matchup.ResolvedMatchup(
            found.config.with_flags(inputs.left_out), found.stacking, found.applied
        )
    return MatchupResult(
        matchup=matchup,
        resolved=resolved,
        open_flags=engine_matchup.open_flags(resolved, matchup, inputs.pair_acks),
        status=(
            MatchupStatus.ARCHIVED
            if matchup.archived
            else engine_matchup.matchup_status(resolved, matchup, inputs.pair_acks)
        ),
        start=prepared.start,
        tags=prepared.tags,
        plain_turn_order=inputs.plain_turn_order(matchup.hero),
    )


def resolve_deck_matchup(
    inputs: DeckInputs, matchup: Matchup, cards: CardDatabase, *, today: dt.date
) -> MatchupResult:
    """Resolve ``matchup`` with the deck's inputs.

    ``matchup`` need not be in ``inputs.matchups``, so an unsaved or edited
    matchup can be previewed.

    Raises:
        LoadoutChoiceNeededError: the default loadout needs a choice.
        UnknownCardError: a decklist card is missing from ``cards``.

    """
    return _resolve(_prepare(inputs, cards), matchup, today)


def resolve_deck(
    inputs: DeckInputs, cards: CardDatabase, *, today: dt.date
) -> list[MatchupResult]:
    """Resolve every matchup of ``inputs.matchups``, in order.

    Raises like ``resolve_deck_matchup``, also for a deck without matchups.
    """
    prepared = _prepare(inputs, cards)
    return [_resolve(prepared, matchup, today) for matchup in inputs.matchups]
