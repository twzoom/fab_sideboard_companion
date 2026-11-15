"""Tests for TagRanking."""

import dataclasses
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.tags import TagRanking

A = CardKey("Alpha", Pitch.RED)
B = CardKey("Bravo", Pitch.RED)
C = CardKey("Charlie", Pitch.RED)
D = CardKey("Delta", Pitch.RED)
TAG = "kw:go-again"


def _rank(*keys: CardKey) -> TagRanking:
    return TagRanking(TAG, keys)


def test_new_cards_join_bottom() -> None:
    ranking = _rank(C, A)

    synced = ranking.sync_members([D, A, B])

    assert synced.order == (A, B, D)  # C dropped; B, D join below A alphabetically


def test_first_fill_is_alphabetical() -> None:
    assert _rank().sync_members([C, A, B]).order == (A, B, C)


def test_input_order_and_duplicates_do_not_matter() -> None:
    ranking = _rank(D)

    one = ranking.sync_members([A, B, C, D])
    two = ranking.sync_members([C, B, D, A, A, B])

    assert one == two
    assert one.order == (D, A, B, C)


def test_accepts_a_set() -> None:
    assert _rank().sync_members({B, A}).order == (A, B)


def test_returning_card_joins_bottom() -> None:
    ranking = _rank(A, B, C)

    gone = ranking.sync_members([B, C])
    back = gone.sync_members([A, B, C])

    assert gone.order == (B, C)
    assert back.order == (B, C, A)


def test_sync_does_not_mutate() -> None:
    ranking = _rank(A, B)
    ranking.sync_members([C])
    assert ranking.order == (A, B)


def test_same_name_different_pitch_are_distinct() -> None:
    white = CardKey("Snatch")
    red = CardKey("Snatch", Pitch.RED)
    blue = CardKey("Snatch", Pitch.BLUE)

    synced = _rank(blue).sync_members([red, white, blue])

    assert synced.order == (blue, white, red)
    assert white in synced
    assert synced.position(white) == 1


@pytest.mark.parametrize(
    ("index", "expected"),
    [(0, (C, A, B, D)), (3, (A, B, D, C)), (1, (A, C, B, D)), (2, (A, B, C, D))],
)
def test_reorder(index: int, expected: tuple[CardKey, ...]) -> None:
    ranking = _rank(A, B, C, D)

    assert ranking.move(C, index).order == expected


def test_move_returns_new_ranking() -> None:
    ranking = _rank(A, B)
    moved = ranking.move(B, 0)
    assert ranking.order == (A, B)
    assert moved.tag == TAG


def test_move_unknown_key() -> None:
    with pytest.raises(ValueError, match="not in ranking"):
        _rank(A).move(B, 0)


@pytest.mark.parametrize("index", [-1, 2, 99])
def test_move_bad_index(index: int) -> None:
    with pytest.raises(IndexError, match="outside"):
        _rank(A, B).move(A, index)


def test_duplicate_keys_rejected() -> None:
    with pytest.raises(ValueError, match="twice"):
        _rank(A, B, A)


def test_position_unknown_key() -> None:
    with pytest.raises(ValueError, match="not in ranking"):
        _rank(A).position(B)


def test_is_frozen_and_stores_tuple() -> None:
    ranking = _rank(A)
    assert isinstance(ranking.order, tuple)
    assert len(ranking) == 1
    field = "tag"
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(ranking, field, "other")


_keys = st.builds(
    CardKey,
    st.sampled_from(["a", "b", "c", "d"]),
    st.sampled_from(list(Pitch)),
)


@given(st.lists(_keys, unique=True), st.lists(_keys))
def test_sync_property(start: list[CardKey], current: list[CardKey]) -> None:
    synced = TagRanking(TAG, tuple(start)).sync_members(current)

    assert set(synced.order) == set(current)
    assert len(synced) == len(set(current))
    retained = [k for k in start if k in set(current)]
    assert list(synced.order[: len(retained)]) == retained
    assert list(synced.order[len(retained) :]) == sorted(set(current) - set(start))


@given(st.lists(_keys, unique=True, min_size=1), st.data())
def test_move_property(keys: list[CardKey], data: st.DataObject) -> None:
    key = data.draw(st.sampled_from(keys))
    index = data.draw(st.integers(0, len(keys) - 1))

    moved = TagRanking(TAG, tuple(keys)).move(key, index)

    assert set(moved.order) == set(keys)
    assert len(moved) == len(keys)
    assert moved.order[index] == key
    assert [k for k in moved.order if k != key] == [k for k in keys if k != key]


@pytest.mark.parametrize("order", [[A, B], "ab", (A, "b")])
def test_order_must_be_a_tuple_of_card_keys(order: object) -> None:
    with pytest.raises(TypeError, match="tuple of CardKey"):
        TagRanking(TAG, cast("Any", order))


@pytest.mark.parametrize("tag", [None, 1, CardKey("x")])
def test_non_str_tag_rejected(tag: object) -> None:
    with pytest.raises(TypeError, match="tag must be a str"):
        TagRanking(cast("Any", tag), (A,))


@pytest.mark.parametrize("tag", ["", "  "])
def test_blank_tag_rejected(tag: str) -> None:
    with pytest.raises(ValueError, match="blank"):
        TagRanking(tag, (A,))


def test_equal_and_hashable_by_value() -> None:
    assert _rank(A, B) == _rank(A, B)
    assert hash(_rank(A, B)) == hash(_rank(A, B))
    assert _rank(A, B) != _rank(B, A)
