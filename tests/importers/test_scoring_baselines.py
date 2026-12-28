"""Tests for the baseline generators."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Format
from fab_sideboard_companion.engine.plan_generator import (
    GeneratedPlan,
    PlanLine,
    PlanRequest,
    line_counts,
    plan_problems,
)
from fab_sideboard_companion.importers.scoring.baselines import (
    MAX_SIMILAR,
    RANDOM_FAMILY,
    SIMILAR_FAMILY,
    ChangeNothing,
    RandomSideboardCard,
    SimilarDecks,
)
from fab_sideboard_companion.importers.scoring.schema import SourceKind
from tests.importers.scoring_helpers import (
    GRAVY,
    PARRY_BLADE,
    SINK,
    STEELBLADE,
    TALISHAR,
    deck_with,
    loaded_deck,
    plan,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.importers.scoring.folder import LoadedDeck

KANO = CardKey("Kano")


def _request(database: CardDatabase, opponent: CardKey = GRAVY) -> PlanRequest:
    return PlanRequest(loaded_deck(database).decklist, Format.CC, opponent)


def test_change_nothing(scoring_db: CardDatabase) -> None:
    assert ChangeNothing().plan(_request(scoring_db)) == GeneratedPlan()


def test_random_swaps_cards_of_one_kind(scoring_db: CardDatabase) -> None:
    request = _request(scoring_db)
    plans = [RandomSideboardCard(seed).plan(request) for seed in range(20)]
    assert plans == [RandomSideboardCard(seed).plan(request) for seed in range(20)]
    swaps = set()
    for each in plans:
        assert not plan_problems(request, each)
        swaps.add((*line_counts(each.cards_in), *line_counts(each.cards_out)))
    assert swaps == {(STEELBLADE, SINK), (PARRY_BLADE, TALISHAR)}


def test_random_without_a_sideboard_or_a_card_to_cut(scoring_db: CardDatabase) -> None:
    hero = CardKey("Dorinthea Ironsong")
    bare = DeckList(hero, scoring_db, main={SINK: 3})
    request = PlanRequest(bare, Format.CC, GRAVY)
    assert RandomSideboardCard().plan(request) == GeneratedPlan()
    unarmed = DeckList(
        hero, scoring_db, main={SINK: 3}, side_equipment={PARRY_BLADE: 1}
    )
    found = RandomSideboardCard().plan(PlanRequest(unarmed, Format.CC, GRAVY))
    assert found == GeneratedPlan((PlanLine(PARRY_BLADE, 1, RANDOM_FAMILY),))


def test_similar_does_what_most_decks_do(scoring_db: CardDatabase) -> None:
    pool = [
        loaded_deck(scoring_db, 1, deck=deck_with(plan(steelblade=2, sink=2))),
        loaded_deck(scoring_db, 2, deck=deck_with(plan(steelblade=1, sink=3))),
        loaded_deck(scoring_db, 3, deck=deck_with(plan())),
        loaded_deck(scoring_db, 4, deck=deck_with(plan(sink=1, opponent=KANO))),
    ]
    found = SimilarDecks(pool).plan(_request(scoring_db))
    # 2 of 3 decks bring in at least one and cut at least two; half isn't most.
    assert found.cards_in == (PlanLine(STEELBLADE, 1, SIMILAR_FAMILY),)
    assert found.cards_out == (PlanLine(SINK, 2, SIMILAR_FAMILY),)
    assert found.similar_decks == 3
    half = SimilarDecks(pool[1:3]).plan(_request(scoring_db))
    assert half == GeneratedPlan(similar_decks=2)


def test_similar_gives_each_deck_one_vote(scoring_db: CardDatabase) -> None:
    many = deck_with(*[plan(steelblade=2, sink=2)] * 3)
    pool = [
        loaded_deck(scoring_db, 1, deck=many),
        loaded_deck(scoring_db, 2, deck=deck_with(plan())),
    ]
    found = SimilarDecks(pool).plan(_request(scoring_db))
    assert found == GeneratedPlan(similar_decks=2)


def test_similar_moves_only_what_the_deck_has(scoring_db: CardDatabase) -> None:
    big = deck_with(plan(sink=5, main=6), main=6)
    pool = [loaded_deck(scoring_db, 1, deck=big)]
    found = SimilarDecks(pool).plan(_request(scoring_db))
    assert found.cards_out == (PlanLine(SINK, 3, SIMILAR_FAMILY),)


def test_similar_asks_the_closest_crawled_decks(scoring_db: CardDatabase) -> None:
    def far(number: int) -> LoadedDeck:
        deck = deck_with(plan(sink=1, main=2), main=2)
        return loaded_deck(scoring_db, number, deck=deck)

    close = [
        loaded_deck(scoring_db, 100 + n, deck=deck_with(plan(sink=2)))
        for n in range(MAX_SIMILAR)
    ]
    pool = [*(far(n) for n in range(1, 30)), *close]
    found = SimilarDecks(pool).plan(_request(scoring_db))
    assert found.cards_out == (PlanLine(SINK, 2, SIMILAR_FAMILY),)
    assert found.similar_decks == MAX_SIMILAR

    own = [loaded_deck(scoring_db, 1, source=SourceKind.OWN)]
    assert SimilarDecks(own).plan(_request(scoring_db)).similar_decks == 0
    other_format = PlanRequest(loaded_deck(scoring_db).decklist, Format.LL, GRAVY)
    assert SimilarDecks(close).plan(other_format).similar_decks == 0
