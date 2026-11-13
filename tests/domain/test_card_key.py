"""Tests for the CardKey value object."""

import dataclasses
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch

if TYPE_CHECKING:
    from collections.abc import Callable


def test_card_key_identity_by_name_and_pitch() -> None:
    red = CardKey("Snatch", Pitch.RED)
    blue = CardKey("Snatch", Pitch.BLUE)
    white = CardKey("Fyendal's Spring Tunic")

    assert red != blue
    assert red == CardKey("Snatch", Pitch.RED)
    assert hash(red) == hash(CardKey("Snatch", Pitch.RED))
    assert white == CardKey("Fyendal's Spring Tunic", Pitch.WHITE)
    assert white != CardKey("Fyendal's Spring Tunic", Pitch.RED)
    assert {red, blue, white, CardKey("Snatch", Pitch.RED)} == {red, blue, white}


def test_sorting_mixes_white_and_pitched() -> None:
    keys = [
        CardKey("Snatch", Pitch.BLUE),
        CardKey("Arknight Shard"),
        CardKey("Snatch", Pitch.RED),
        CardKey("Snatch"),
        CardKey("Snatch", Pitch.YELLOW),
    ]

    assert sorted(keys) == [
        CardKey("Arknight Shard"),
        CardKey("Snatch"),
        CardKey("Snatch", Pitch.RED),
        CardKey("Snatch", Pitch.YELLOW),
        CardKey("Snatch", Pitch.BLUE),
    ]


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        (CardKey("Snatch", Pitch.RED), "Snatch (red)"),
        (CardKey("Snatch", Pitch.YELLOW), "Snatch (yellow)"),
        (CardKey("Snatch", Pitch.BLUE), "Snatch (blue)"),
        (CardKey("Some Card", Pitch.PURPLE), "Some Card (purple)"),
        (CardKey("Arknight Shard"), "Arknight Shard"),
    ],
    ids=str,
)
def test_str(key: CardKey, expected: str) -> None:
    assert str(key) == expected


def test_default_pitch_is_white_never_none() -> None:
    key = CardKey("Arknight Shard")
    assert key.pitch is Pitch.WHITE


def test_frozen() -> None:
    key = CardKey("Snatch", Pitch.RED)
    field = "name"
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(key, field, "Other")


@pytest.mark.parametrize("name", ["", "   "])
def test_blank_name_rejected(name: str) -> None:
    with pytest.raises(ValueError, match="blank"):
        CardKey(name, Pitch.RED)


@pytest.mark.parametrize("pitch", [None, 1, 0, "red"])
def test_non_pitch_rejected(pitch: object) -> None:
    make: Callable[..., CardKey] = CardKey
    with pytest.raises(TypeError, match="Pitch"):
        make("Snatch", pitch)
