"""Baseline generators: what a real generator of sideboard plans has to beat.

A ``GeneratorMaker`` builds a generator from the decks it may learn from
(``parts.learning_pool``), one per scored deck, so no generator can see the plans
it is scored on.
"""

import hashlib
from collections import Counter, defaultdict
from fractions import Fraction
from functools import cache
from typing import TYPE_CHECKING, override

from fab_sideboard_companion.engine.plan_generator import (
    GeneratedPlan,
    PlanGenerator,
    PlanLine,
    PlanRequest,
)
from fab_sideboard_companion.importers.scoring.folder import LoadedDeck
from fab_sideboard_companion.importers.scoring.schema import SourceKind, counts_of

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.enums import Format
    from fab_sideboard_companion.importers.scoring.schema import (
        CardCounts,
        ScoringMatchup,
    )

type GeneratorMaker = Callable[[tuple[LoadedDeck, ...]], PlanGenerator]

RANDOM_FAMILY = "random"
SIMILAR_FAMILY = "similar-decks"

RANDOM_SEED = 1
MAX_SIMILAR = 10
"""How many of the most similar decks are asked, whatever the opponent."""


class ChangeNothing(PlanGenerator):
    """Plays the default deck against everyone."""

    @override
    def plan(self, request: PlanRequest) -> GeneratedPlan:
        """Return an empty plan."""
        return GeneratedPlan()


class RandomSideboardCard(PlanGenerator):
    """Brings in one random sideboard card, for a random card of the same kind.

    All copies come in; as many copies of one main-deck card (for equipment: of
    the default loadout) go out, or as many as there are. The draw depends only
    on the seed, the deck and the opponent, not on the other decks of the set.
    """

    def __init__(self, seed: int = RANDOM_SEED) -> None:
        """Keep the seed."""
        self._seed = seed

    @override
    def plan(self, request: PlanRequest) -> GeneratedPlan:
        """Return one swap, or an empty plan without a sideboard."""
        deck = request.decklist
        card_in = self._draw(request, "in", deck.sideboard)
        if card_in is None:
            return GeneratedPlan()
        count = deck.sideboard[card_in]
        is_equipment = card_in in deck.side_equipment
        default = deck.default_loadout if is_equipment else deck.main
        del default[card_in]
        card_out = self._draw(request, "out", default)
        return GeneratedPlan(
            (PlanLine(card_in, count, RANDOM_FAMILY),),
            ()
            if card_out is None
            else (PlanLine(card_out, min(count, default[card_out]), RANDOM_FAMILY),),
        )

    def _draw(
        self, request: PlanRequest, what: str, cards: Iterable[CardKey]
    ) -> CardKey | None:
        """Return the card with the lowest hash: a draw without a random state."""
        deck = request.decklist
        listed = sorted(_cards_of(deck).items())
        text = f"{self._seed}\n{what}\n{deck.hero}\n{request.opponent}\n{listed}"
        return min(
            cards,
            key=lambda key: hashlib.sha256(f"{text}\n{key}".encode()).digest(),
            default=None,
        )


@cache
def _cards_of(deck: DeckList) -> Counter[CardKey]:
    """Return all copies of the deck; kept, so never change the result."""
    return deck.main + deck.default_loadout + deck.sideboard


def _majority(
    plans: Iterable[tuple[Fraction, CardCounts]],
    decks: int,
    available: Counter[CardKey],
) -> tuple[PlanLine, ...]:
    """Return the copies that more than half of the decks move, by card.

    Each plan comes with its share of its deck's one vote. A deck that moves 3
    copies also moves 2, so the copies kept are the most that a majority reaches.
    """
    votes: defaultdict[tuple[CardKey, int], Fraction] = defaultdict(Fraction)
    for share, cards in plans:
        for key, count in counts_of(cards).items():
            for copy in range(1, count + 1):
                votes[key, copy] += share
    agreed: Counter[CardKey] = Counter()
    for (key, copy), vote in votes.items():
        if 2 * vote > decks:
            agreed[key] = max(agreed[key], copy)
    return tuple(
        PlanLine(key, count, SIMILAR_FAMILY)
        for key, count in sorted((agreed & available).items())
    )


class SimilarDecks(PlanGenerator):
    """Does what most similar crawled decks of the hero do.

    The ``MAX_SIMILAR`` decks of the same hero and format that share the most
    copies with the deck (sideboard and loadout included) are asked; the plan
    counts those that have a plan against the opponent. Without any the default
    deck is played.
    """

    def __init__(self, pool: Iterable[LoadedDeck]) -> None:
        """Keep the crawled decks of the pool."""
        self._pool = [deck for deck in pool if deck.entry.source is SourceKind.CRAWL]
        self._found: dict[tuple[DeckList, Format], tuple[LoadedDeck, ...]] = {}

    def _similar(self, request: PlanRequest) -> tuple[LoadedDeck, ...]:
        """Return the most similar decks, ties by file (kept: one search per deck)."""
        wanted = (request.decklist, request.format)
        if wanted not in self._found:
            own = _cards_of(request.decklist)
            same_hero = (
                deck
                for deck in self._pool
                if deck.entry.hero == request.decklist.hero
                and deck.entry.format is request.format
            )
            ranked = sorted(
                same_hero,
                key=lambda deck: (
                    -(own & _cards_of(deck.decklist)).total(),
                    deck.entry.file,
                ),
            )
            self._found[wanted] = tuple(ranked[:MAX_SIMILAR])
        return self._found[wanted]

    @override
    def plan(self, request: PlanRequest) -> GeneratedPlan:
        """Return what most of the similar decks do against the opponent."""
        asked: list[tuple[Fraction, ScoringMatchup]] = []
        decks = 0
        for deck in self._similar(request):
            plans = [
                plan for plan in deck.deck.matchups if plan.opponent == request.opponent
            ]
            decks += bool(plans)
            asked.extend((Fraction(1, len(plans)), plan) for plan in plans)
        own = request.decklist
        return GeneratedPlan(
            _majority(
                ((share, plan.cards_in) for share, plan in asked), decks, own.sideboard
            ),
            _majority(
                ((share, plan.cards_out) for share, plan in asked),
                decks,
                own.main + own.default_loadout,
            ),
            similar_decks=decks,
        )


BASELINES: dict[str, GeneratorMaker] = {
    "nothing": lambda _pool: ChangeNothing(),
    "random": lambda _pool: RandomSideboardCard(),
    "similar": SimilarDecks,
}
"""The baselines by the name the script takes."""
