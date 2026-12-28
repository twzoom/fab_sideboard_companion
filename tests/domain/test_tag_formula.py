"""Tests for the formula of a combined tag (``domain/tag_formula.py``)."""

import json
from typing import Any

import pytest

from fab_sideboard_companion.domain.tag_formula import MAX_PARTS, TagFormula


def both(*parts: str | TagFormula) -> TagFormula:
    return TagFormula(op="all", parts=parts)


def either(*parts: str | TagFormula) -> TagFormula:
    return TagFormula(op="any", parts=parts)


@pytest.mark.parametrize(
    ("formula", "tags", "expected"),
    [
        (both("a", "b"), {"a", "b", "c"}, True),
        (both("a", "b"), {"a"}, False),
        (either("a", "b"), {"b"}, True),
        (either("a", "b"), {"c"}, False),
        (both("a", either("b", "c")), {"a", "c"}, True),
        (both("a", either("b", "c")), {"b", "c"}, False),
        (either("a", both("b", "c")), {"b", "c"}, True),
        (either("a", both("b", "c")), {"b"}, False),
        (both("a"), {"A"}, False),
        (either("a"), set(), False),
    ],
)
def test_matches(formula: TagFormula, tags: set[str], *, expected: bool) -> None:
    assert formula.matches(tags) is expected


def test_json_round_trip() -> None:
    formula = both("talent:draconic", either("type:attack", "Größe / x"))
    stored = formula.to_json()
    assert json.loads(stored) == {
        "version": 1,
        "op": "all",
        "parts": [
            "talent:draconic",
            {"op": "any", "parts": ["type:attack", "Größe / x"]},
        ],
    }
    assert TagFormula.from_json(stored) == formula
    assert hash(TagFormula.from_json(stored)) == hash(formula)


@pytest.mark.parametrize(
    ("stored", "match"),
    [
        ("[]", "should be an object"),
        ('{"op": "all", "parts": ["a"]}', "version"),
        ('{"version": 2, "op": "all", "parts": ["a"]}', "version"),
        ('{"version": 1, "op": "not", "parts": ["a"]}', "op"),
        ('{"version": 1, "op": "all", "parts": ["a"], "x": 1}', "x"),
        ("{", "Invalid JSON"),
    ],
)
def test_bad_json_is_refused(stored: str, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        TagFormula.from_json(stored)


@pytest.mark.parametrize(
    ("parts", "match"),
    [
        ((), "at least 1"),
        (tuple(f"t{n}" for n in range(MAX_PARTS + 1)), "at most 20"),
        (("a", " "), "must not be blank"),
        (("a", " a "), "twice"),
        ((either("a", "b"), either("a", "b")), "twice"),
        ((both("a", either("b")),), "can't hold another group"),
        ((1,), "string"),
    ],
)
def test_refused_formulas(parts: tuple[Any, ...], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        TagFormula(op="all", parts=parts)


def test_names_and_text() -> None:
    formula = both("a", either("b", "a "))
    assert formula.names() == {"a", "b"}
    assert formula.text() == "a AND (b OR a)"
    assert formula.text(str.upper) == "A AND (B OR A)"


def test_renamed() -> None:
    formula = both("a", either("b", "c"))
    assert formula.renamed("b", "x") == both("a", either("x", "c"))
    assert formula.renamed("a", "x") == both("x", either("b", "c"))
    assert formula.renamed("nope", "x") is formula
    # Duplicates the rename makes are dropped, groups included.
    assert either("a", "b").renamed("a", "b") == either("b")
    grouped = both(either("a", "c"), either("b", "c")).renamed("a", "b")
    assert grouped == both(either("b", "c"))
