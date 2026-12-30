"""Tests for the scores of generated plans."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.tags import PREFIXES
from fab_sideboard_companion.engine.plan_generator import (
    GeneratedPlan,
    PlanGenerator,
    PlanLine,
)
from fab_sideboard_companion.importers.scoring import score as score_module
from fab_sideboard_companion.importers.scoring.baselines import BASELINES
from fab_sideboard_companion.importers.scoring.parts import Part
from fab_sideboard_companion.importers.scoring.schema import Split, SplitKind
from fab_sideboard_companion.importers.scoring.score import (
    GeneratorError,
    MissedSwap,
    Sides,
    Tally,
    card_roles,
    score_set,
)
from tests.importers.scoring_helpers import (
    GRAVY,
    PARRY_BLADE,
    SINK,
    STEELBLADE,
    TALISHAR,
    deck_with,
    loaded_deck,
    numbers_in,
    plan,
    small_deck,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.engine.plan_generator import PlanRequest
    from fab_sideboard_companion.importers.scoring.baselines import GeneratorMaker
    from fab_sideboard_companion.importers.scoring.folder import LoadedDeck

PLAIN_PREFIXES = {
    "pitch",
    "cost",
    "power",
    "defense",
    "type",
    "class",
    "talent",
    "kw",
    "kw-unconditional",
    "kw-conditional",
    "token-makes",
    "token-uses",
}
"""The tag prefixes that say what a card is, not what it is good for."""


class _Fixed(PlanGenerator):
    """Always suggests the same plan."""

    def __init__(self, fixed: GeneratedPlan) -> None:
        self._fixed = fixed

    def plan(self, request: PlanRequest) -> GeneratedPlan:
        return self._fixed


def _always(fixed: GeneratedPlan) -> GeneratorMaker:
    return lambda _pool: _Fixed(fixed)


def _tuning(database: CardDatabase, count: int = 1) -> list[LoadedDeck]:
    return [loaded_deck(database, n) for n in numbers_in(Part.TUNING, database, count)]


def test_precision_and_recall_per_side(scoring_db: CardDatabase) -> None:
    fixed = GeneratedPlan(
        (PlanLine(STEELBLADE, 1, "threats"),),
        (PlanLine(SINK, 3, "threats"),),
    )
    score = score_set(_tuning(scoring_db, 2), _always(fixed))
    (matchup, _) = score.matchups
    assert matchup.cards == Sides(Tally(1, 3, 1), Tally(3, 3, 2))
    assert score.cards == Sides(Tally(2, 6, 2), Tally(6, 6, 4))
    assert score.cards.cards_in.precision == 1
    assert score.cards.cards_in.recall == pytest.approx(1 / 3)
    assert matchup.missed == (
        MissedSwap(GRAVY, STEELBLADE, goes_in=True, count=1),
        MissedSwap(GRAVY, PARRY_BLADE, goes_in=True, count=1),
        MissedSwap(GRAVY, TALISHAR, goes_in=False, count=1),
    )


def test_change_nothing_has_no_recall(scoring_db: CardDatabase) -> None:
    score = score_set(_tuning(scoring_db), BASELINES["nothing"])
    assert score.cards.cards_in.recall == 0
    assert score.cards.cards_in.precision is None
    assert not score.families


def test_families_share_the_right_copies(scoring_db: CardDatabase) -> None:
    fixed = GeneratedPlan(
        (PlanLine(STEELBLADE, 1, "threats"), PlanLine(STEELBLADE, 1, "answers")),
        (PlanLine(SINK, 1, "pace"), PlanLine(SINK, 2, "answers")),
    )
    score = score_set(_tuning(scoring_db), _always(fixed))
    # The player cuts 2: "pace" is right with its one, "answers" with one of two.
    assert score.families == {
        "answers": Sides(Tally(1, 3, 1), Tally(2, 3, 1)),
        "pace": Sides(Tally(0, 3, 0), Tally(1, 3, 1)),
        "threats": Sides(Tally(1, 3, 1), Tally(0, 3, 0)),
    }


def test_a_family_answers_for_matchups_it_skips(scoring_db: CardDatabase) -> None:
    class OnlyGravy(PlanGenerator):
        def plan(self, request: PlanRequest) -> GeneratedPlan:
            if request.opponent != GRAVY:
                return GeneratedPlan()
            return GeneratedPlan(cards_out=(PlanLine(SINK, 1, "pace"),))

    (number,) = numbers_in(Part.TUNING, scoring_db, 1)
    deck = deck_with(plan(sink=1), plan(sink=2, opponent=CardKey("Kano")))
    decks = [loaded_deck(scoring_db, number, deck=deck)]
    score = score_set(decks, lambda _pool: OnlyGravy())
    assert score.families["pace"].cards_out == Tally(1, 3, 1)


def test_roles_compare_the_kind_of_card(scoring_db: CardDatabase) -> None:
    roles = {
        SINK: frozenset({"defense"}),
        TALISHAR: frozenset({"defense", "weapon"}),
    }
    fixed = GeneratedPlan(cards_out=(PlanLine(SINK, 3, "pace"),))
    score = score_set(
        _tuning(scoring_db),
        _always(fixed),
        roles=lambda key: roles.get(key, frozenset()),
    )
    # The player cuts 2 Sink Below and Talishar: 3 "defense", 1 "weapon".
    assert score.has_roles
    assert score.roles == Sides(Tally(), Tally(3, 4, 3))
    assert score.cards.cards_out == Tally(3, 3, 2)


def test_role_prefixes_are_decided() -> None:
    """A new tag prefix that marks card roles belongs in ``ROLE_PREFIXES``."""
    assert set(PREFIXES) == PLAIN_PREFIXES | score_module.ROLE_PREFIXES


def test_card_roles_read_the_role_prefixes(
    scoring_db: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    shipped = card_roles(scoring_db)
    assert shipped is not None
    assert shipped(SINK) == {"card-role:defensive"}
    monkeypatch.setattr(score_module, "ROLE_PREFIXES", frozenset())
    assert card_roles(scoring_db) is None
    monkeypatch.setattr(score_module, "ROLE_PREFIXES", frozenset({"pitch"}))
    roles = card_roles(scoring_db)
    assert roles is not None
    assert roles(SINK) == {"pitch:1"}


def test_only_exact_splits_are_scored(scoring_db: CardDatabase) -> None:
    first, second, third = numbers_in(Part.TUNING, scoring_db, 3)
    guide = small_deck().model_copy(update={"split": Split(kind=SplitKind.STATED)})
    guess = small_deck().model_copy(update={"split": Split(kind=SplitKind.INFERRED)})
    decks = [
        loaded_deck(scoring_db, first),
        loaded_deck(scoring_db, second, deck=guide),
        loaded_deck(scoring_db, third, deck=guess),
    ]
    seen: list[int] = []

    def maker(pool: tuple[LoadedDeck, ...]) -> PlanGenerator:
        seen.append(len(pool))
        return _Fixed(GeneratedPlan())

    score = score_set(decks, maker)
    assert (score.decks, len(score.matchups)) == (1, 1)
    assert score.left_out == {SplitKind.STATED: 1, SplitKind.INFERRED: 1}
    everything = score_set(decks, maker, all_splits=True)
    assert (everything.decks, everything.left_out) == (3, {})
    assert set(seen) == {0}  # the other decks are copies of the scored one


def test_the_parts_are_scored_apart(scoring_db: CardDatabase) -> None:
    held_back = numbers_in(Part.HELD_BACK, scoring_db, 1)
    decks = [
        *_tuning(scoring_db, 2),
        *(loaded_deck(scoring_db, number) for number in held_back),
    ]
    tuning = score_set(decks, BASELINES["nothing"])
    final = score_set(decks, BASELINES["nothing"], part=Part.HELD_BACK)
    files = {matchup.file for matchup in tuning.matchups}
    assert (tuning.decks, final.decks) == (2, 1)
    assert files.isdisjoint(matchup.file for matchup in final.matchups)


def test_a_plan_that_does_not_fit_is_an_error(scoring_db: CardDatabase) -> None:
    fixed = GeneratedPlan((PlanLine(SINK, 1, "threats"),))
    with pytest.raises(GeneratorError, match="Sink Below"):
        score_set(_tuning(scoring_db), _always(fixed))
