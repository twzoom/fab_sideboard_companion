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


def test_sage_rules_not_yet_supported() -> None:
    """SAGE raises a clear error until T66 adds it."""
    with pytest.raises(NotImplementedError, match="T66"):
        rules_for(Format.SAGE)
