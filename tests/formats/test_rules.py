"""Tests for format rules."""

import dataclasses

import pytest

from fab_sideboard_companion.domain.enums import Format
from fab_sideboard_companion.formats.rules import FormatRules, rules_for


def test_cc_rules_values() -> None:
    """CC: decklist <= 80, match deck >= 60, 3 copies, legendary 1."""
    rules = rules_for(Format.CC)
    assert rules == FormatRules(
        max_decklist=80,
        min_match_deck=60,
        exact_match_deck=None,
        max_copies=3,
        legendary_copies=1,
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        delattr(rules, "max_copies")


def test_sage_rules_values() -> None:
    """SAGE: decklist <= 55, match deck exactly 40, 2 copies, legendary 1."""
    assert rules_for(Format.SAGE) == FormatRules(
        max_decklist=55,
        min_match_deck=40,
        exact_match_deck=40,
        max_copies=2,
        legendary_copies=1,
    )


def test_living_legend_rules_values() -> None:
    """LL has the CC deck rules."""
    rules = rules_for(Format.LL)
    assert rules == FormatRules(
        max_decklist=80,
        min_match_deck=60,
        exact_match_deck=None,
        max_copies=3,
        legendary_copies=1,
    )
    assert rules == rules_for(Format.CC)


@pytest.mark.parametrize(
    ("fmt", "allowed"),
    [(Format.CC, True), (Format.SAGE, False), (Format.LL, True)],
)
def test_allows_fat_deck(fmt: Format, *, allowed: bool) -> None:
    assert rules_for(fmt).allows_fat_deck is allowed


@pytest.mark.parametrize("fmt", list(Format))
def test_every_format_has_rules(fmt: Format) -> None:
    assert isinstance(rules_for(fmt), FormatRules)
