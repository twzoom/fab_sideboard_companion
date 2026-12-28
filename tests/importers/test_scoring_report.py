"""Tests for the report of a generator's scores."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.importers.scoring.baselines import BASELINES
from fab_sideboard_companion.importers.scoring.parts import Part, part_of
from fab_sideboard_companion.importers.scoring.report import build_report
from fab_sideboard_companion.importers.scoring.schema import Split, SplitKind
from fab_sideboard_companion.importers.scoring.score import score_set
from tests.importers.scoring_helpers import (
    deck_with,
    loaded_deck,
    numbers_in,
    plan,
    small_deck,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase

AUTHOR = "0123456789abcdef"


def test_report(scoring_db: CardDatabase) -> None:
    first, second, third = numbers_in(Part.TUNING, scoring_db, 3)
    scored = loaded_deck(scoring_db, first, author_key=AUTHOR)
    assert part_of(scored) is Part.TUNING
    guide = small_deck().model_copy(update={"split": Split(kind=SplitKind.STATED)})
    twin = deck_with(plan(steelblade=2, sink=1, main=2), main=2)
    decks = [
        scored,
        loaded_deck(scoring_db, second, deck=twin),
        loaded_deck(scoring_db, third, deck=guide),
    ]
    text = build_report(
        "similar", score_set(decks, BASELINES["similar"]), card_data="vault-x"
    )
    assert "- Part of the set: tuning" in text
    assert "- Scored: 2 decks, 2 matchups" in text
    assert "- Left out, their split isn't exact: 1 decks (1 stated)" in text
    # Each deck gets the other's plan; the first also swaps the weapon and cuts
    # one more Sink Below.
    assert "| Cards in | 80.0% | 80.0% | 4 | 5 | 5 |" in text
    assert "| Cards out | 50.0% | 50.0% | 2 | 4 | 4 |" in text
    assert "| similar-decks | 80.0% | 80.0% | 5 | 50.0% | 50.0% | 4 |" in text
    assert "| Parry Blade | 1 | 1 Gravy Bones, Shipwrecked Looter | 0 | - |" in text
    assert "No role scores" in text
    assert f"| {first:04d} | Dorinthea Ironsong |" in text
    assert AUTHOR not in text


def test_same_set_same_report(scoring_db: CardDatabase) -> None:
    numbers = numbers_in(Part.TUNING, scoring_db, 6)
    decks = [
        loaded_deck(scoring_db, n, deck=deck_with(plan(sink=1, main=m), main=m))
        for m, n in enumerate(numbers, 2)
    ]
    for maker in BASELINES.values():
        first, second = (
            build_report("x", score_set(decks, maker), card_data="v") for _ in range(2)
        )
        assert first == second


def test_role_scores_and_an_empty_part(scoring_db: CardDatabase) -> None:
    (number,) = numbers_in(Part.TUNING, scoring_db, 1)
    decks = [loaded_deck(scoring_db, number)]

    def roles(_key: object) -> frozenset[str]:
        return frozenset({"role"})

    scored = score_set(decks, BASELINES["random"], roles=roles)
    text = build_report("random", scored, card_data="v")
    assert "| Roles in | 100.0% |" in text
    assert "Role in precision" in text

    empty = score_set(decks, BASELINES["random"], part=Part.HELD_BACK, all_splits=True)
    text = build_report("random", empty, card_data="v")
    assert "- Scored: 0 decks, 0 matchups" in text
    assert "never tune" in text
    assert "split isn't exact are scored too" in text
    assert "| Cards in | - | - | 0 | 0 | 0 |" in text
