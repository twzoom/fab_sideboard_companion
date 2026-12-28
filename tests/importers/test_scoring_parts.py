"""Tests for the held-back part and what a generator may learn from."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.importers.scoring.parts import (
    Part,
    learning_pool,
    part_of,
)
from tests.importers.scoring_helpers import (
    deck_with,
    loaded_deck,
    numbers_in,
    plan,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase


def test_about_a_fifth_is_held_back(scoring_db: CardDatabase) -> None:
    parts = [part_of(loaded_deck(scoring_db, n)) for n in range(1, 501)]
    assert 70 < parts.count(Part.HELD_BACK) < 130
    # Fixed for good: a changed seed or hash would mix tuned decks into the part.
    assert numbers_in(Part.HELD_BACK, scoring_db, 4) == [1, 2, 4, 10]


def test_an_authors_decks_of_a_hero_stay_together(scoring_db: CardDatabase) -> None:
    for author in range(20):
        key = f"{author:016x}"
        decks = [loaded_deck(scoring_db, n, author_key=key) for n in range(1, 11)]
        assert len({part_of(deck) for deck in decks}) == 1


def test_the_pool_is_the_other_tuning_decks(scoring_db: CardDatabase) -> None:
    author = "0123456789abcdef"
    tuning = numbers_in(Part.TUNING, scoring_db, 4)
    held_back = numbers_in(Part.HELD_BACK, scoring_db, 1)
    other = deck_with(plan(main=2), main=2)
    third = deck_with(plan(main=1), main=1)
    deck = loaded_deck(scoring_db, tuning[0])
    copy = loaded_deck(scoring_db, tuning[1])
    learnable = loaded_deck(scoring_db, tuning[2], deck=other)
    kept_out = loaded_deck(scoring_db, held_back[0], deck=third)
    decks = (deck, copy, learnable, kept_out)
    assert learning_pool(deck, decks) == (learnable,)
    assert learning_pool(kept_out, decks) == (deck, copy, learnable)

    mine = loaded_deck(scoring_db, tuning[0], author_key=author)
    version = loaded_deck(scoring_db, tuning[3], deck=other, author_key=author)
    assert learning_pool(mine, (mine, version, learnable)) == (learnable,)
