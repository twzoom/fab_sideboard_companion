"""Tests for the Fabrary deck id check."""

import pytest

from fab_sideboard_companion.domain.deck_id import is_deck_id

PLACEHOLDER = "01ARZ3NDEKTSV4RRFFQ69G5FAV"


def test_canonical_id_is_accepted() -> None:
    assert is_deck_id(PLACEHOLDER)


@pytest.mark.parametrize(
    "value",
    [
        "",
        PLACEHOLDER.lower(),
        f" {PLACEHOLDER} ",
        f"{PLACEHOLDER}\n",
        PLACEHOLDER[:-1],
        f"{PLACEHOLDER}A",
        "01ARZ3NDEKTSV4RRFFQ69G5FAI",  # I is not Crockford base32
        "01ARZ3NDEKTSV4RRFFQ69G5FAU",  # nor U
    ],
)
def test_other_spellings_are_rejected(value: str) -> None:
    assert not is_deck_id(value)
