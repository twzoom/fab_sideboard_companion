"""Tests for the core domain enums."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.enums import (
    EquipZone,
    FlagLevel,
    Format,
    HandUse,
    PdfSplitMode,
    Pitch,
    TurnOrder,
)

if TYPE_CHECKING:
    from enum import Enum

STR_ENUMS: list[type[Enum]] = [
    Format,
    EquipZone,
    HandUse,
    FlagLevel,
    TurnOrder,
    PdfSplitMode,
]

EXPECTED_VALUES: dict[type[Enum], list[str | int]] = {
    Format: ["CC", "SAGE", "LL"],
    Pitch: [0, 1, 2, 3, 4],
    EquipZone: ["head", "chest", "arms", "legs"],
    HandUse: ["one_handed", "two_handed", "off_hand", "quiver"],
    FlagLevel: ["error", "warning", "info"],
    TurnOrder: ["first", "second", "no_preference"],
    PdfSplitMode: ["infer", "keep"],
}


@pytest.mark.parametrize(
    "member",
    [member for enum in STR_ENUMS for member in enum],
    ids=str,
)
def test_values_roundtrip_from_str(member: Enum) -> None:
    assert type(member)(str(member)) is member


@pytest.mark.parametrize("pitch", list(Pitch), ids=lambda p: p.name)
def test_pitch_roundtrip_from_str(pitch: Pitch) -> None:
    assert Pitch(int(str(pitch))) is pitch


@pytest.mark.parametrize("enum", list(EXPECTED_VALUES), ids=lambda e: e.__name__)
def test_enum_values_match_spec(enum: type[Enum]) -> None:
    assert [member.value for member in enum] == EXPECTED_VALUES[enum]


def test_pitch_name_is_color() -> None:
    assert [p.name.lower() for p in Pitch] == [
        "white",
        "red",
        "yellow",
        "blue",
        "purple",
    ]


def test_unknown_value_rejected() -> None:
    with pytest.raises(ValueError, match="'Blitz'"):
        Format("Blitz")
