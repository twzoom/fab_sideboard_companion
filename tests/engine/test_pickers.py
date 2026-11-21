"""Tests for the tag swap pickers."""

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.tags import TagRanking
from fab_sideboard_companion.engine.pickers import Pick, pick_adds, pick_cuts

A = CardKey("A", Pitch.RED)
B = CardKey("B", Pitch.BLUE)
C = CardKey("C", Pitch.RED)
D = CardKey("D", Pitch.WHITE)
RANKING = TagRanking("slow", (A, B, C))


def test_minus2_slow_cuts_top_two() -> None:
    pick = pick_cuts(RANKING, {A: 3, B: 3, C: 3}, set(), 2)
    assert pick == Pick((A, B), 0)


def test_concentrate() -> None:
    avail = {A: 2, B: 3, C: 1}
    assert pick_cuts(RANKING, avail, set(), 3, concentrate=True) == Pick((A, A, B), 0)
    assert pick_cuts(RANKING, avail, set(), 4, concentrate=True) == Pick(
        (A, A, B, B), 0
    )


def test_cycle() -> None:
    avail = {A: 2, B: 1, C: 1}
    assert pick_cuts(RANKING, avail, set(), 4) == Pick((A, B, C, A), 0)


def test_skip_protected() -> None:
    avail = {A: 2, B: 2, C: 2}
    assert pick_cuts(RANKING, avail, {A}, 3) == Pick((B, C, B), 0)
    assert pick_adds(RANKING, avail, {A, B}, 2) == Pick((C, C), 0)


def test_add_follows_ranking() -> None:
    # The same name at two pitches is two ranked items, each in its own place.
    red, blue = CardKey("X", Pitch.RED), CardKey("X", Pitch.BLUE)
    ranking = TagRanking("slow", (blue, A, red))
    avail = {A: 1, red: 1, blue: 1}
    assert pick_adds(ranking, avail, set(), 3) == Pick((blue, A, red), 0)
    assert pick_adds(ranking, avail, {A}, 2) == Pick((blue, red), 0)
    # A white card is ranked like any other, and rounds cycle to the top.
    ranked = TagRanking("slow", (A, D, B))
    assert pick_adds(ranked, {A: 2, B: 1, D: 1}, set(), 4) == Pick((A, D, B, A), 0)


def test_shortfall_error() -> None:
    assert pick_cuts(RANKING, {A: 1, C: 1}, {C}, 3) == Pick((A,), 2)
    assert pick_adds(RANKING, {B: 1}, set(), 3) == Pick((B,), 2)
    assert pick_cuts(RANKING, {}, set(), 2) == Pick((), 2)
