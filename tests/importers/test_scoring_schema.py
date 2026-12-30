"""Tests for the scoring set's files: their schema and what it keeps out."""

import json
from typing import Any

import pytest
from pydantic import ValidationError

from fab_sideboard_companion.importers.scoring.schema import (
    Manifest,
    ScoringDeck,
    schema_problems,
)
from tests.importers.scoring_helpers import small_deck

PRIVATE = "Jane Doe"


def _deck() -> dict[str, Any]:
    return json.loads(small_deck().model_dump_json())


def _manifest() -> dict[str, Any]:
    entry = {
        "file": "deck-0001.json",
        "hero": {"name": "Dorinthea Ironsong", "pitch": 0},
        "format": "CC",
        "updated": "2026-01-05",
        "source": "crawl",
        "card_data": "vault-2026-01-02-0123abcd",
        "author_key": "0123456789abcdef",
    }
    return {"version": 1, "decks": [entry]}


def _problems(model: type[Manifest | ScoringDeck], data: object) -> tuple[str, ...]:
    with pytest.raises(ValidationError) as raised:
        model.model_validate_json(json.dumps(data))
    return schema_problems(raised.value)


def test_round_trip() -> None:
    deck = small_deck()
    assert ScoringDeck.model_validate_json(deck.model_dump_json()) == deck
    manifest = Manifest.model_validate_json(json.dumps(_manifest()))
    assert Manifest.model_validate_json(manifest.model_dump_json()) == manifest


@pytest.mark.parametrize(
    ("field", "value", "problem"),
    [
        ("version", 2, "version: "),
        ("split", {"kind": "exact", "extra_main": 2}, "split: "),
        ("matchups", [], "Value error, a deck needs a matchup"),
        ("deck_name", PRIVATE, "unknown field"),
    ],
)
def test_refuses_bad_deck_files(field: str, value: object, problem: str) -> None:
    (found,) = _problems(ScoringDeck, _deck() | {field: value})
    assert found.startswith(problem)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("file", "../deck-0001.json"),
        ("file", "deck-1.json"),
        ("updated", "last week"),
        ("source", "friend"),
        ("card_data", "newest"),
        ("hero", {"name": "Dorinthea Ironsong", "pitch": 1}),
    ],
)
def test_refuses_bad_manifests(field: str, value: object) -> None:
    data = _manifest()
    data["decks"][0][field] = value
    (found,) = _problems(Manifest, data)
    assert found.startswith(f"decks.0.{field}")


def test_a_file_is_listed_once() -> None:
    data = _manifest()
    data["decks"] *= 2
    assert "listed twice" in _problems(Manifest, data)[0]


@pytest.mark.parametrize("name", ["@class:wizard", "@talent:royal", "@tag:go-wide"])
def test_opponents_without_a_hero(name: str) -> None:
    data = _deck()
    data["matchups"][0]["opponent"]["name"] = name
    deck = ScoringDeck.model_validate_json(json.dumps(data))
    assert deck.matchups[0].opponent.name == name


@pytest.mark.parametrize(
    "name", ["@name:Jane Doe", "@tag:Jane Doe", "@class:Jane Doe", "@Jane Doe"]
)
def test_redaction_rules_for_opponents(name: str) -> None:
    data = _deck()
    data["matchups"][0]["opponent"]["name"] = name
    (found,) = _problems(ScoringDeck, data)
    assert "expected a hero, a class" in found
    assert PRIVATE not in found


@pytest.mark.parametrize("key", [PRIVATE, "0123456789ABCDEF", "0123456789abcdef\n"])
def test_redaction_rules_for_authors(key: str) -> None:
    data = _manifest()
    data["decks"][0]["author_key"] = key
    (found,) = _problems(Manifest, data)
    assert found.startswith("decks.0.author_key")
    assert PRIVATE not in found


def test_problems_hide_input() -> None:
    data = _manifest()
    data["decks"][0] |= {PRIVATE: 1, "format": PRIVATE, "updated": PRIVATE}
    data["decks"][0]["hero"] = f"@{PRIVATE}"
    found = _problems(Manifest, data)
    assert len(found) == 4
    assert PRIVATE not in "".join(found)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"deck_size": 4}, "size of matchup 1"),
        (
            {"cards_in": [{"card": {"name": "Kano", "pitch": 0}, "count": 1}]},
            "brings in more",
        ),
        (
            {"cards_out": [{"card": {"name": "Sink Below", "pitch": 1}, "count": 4}]},
            "takes out more",
        ),
        ({"turn_order": "no_preference"}, "leave the turn order out"),
    ],
    ids=["size", "not in the sideboard", "too many out", "turn order"],
)
def test_split_must_fit_the_sizes(change: dict[str, object], problem: str) -> None:
    data = _deck()
    data["matchups"][0] |= change
    (found,) = _problems(ScoringDeck, data)
    assert problem in found


def test_inferred_split_sizes() -> None:
    data = _deck()
    data["matchups"][0]["deck_size"] = 2  # one card of main is never cut
    data["split"] = {"kind": "inferred", "extra_main": 1}
    ScoringDeck.model_validate_json(json.dumps(data))
    data["split"]["extra_main"] = 2
    assert "size of matchup 1" in _problems(ScoringDeck, data)[0]
    data["split"] = {"kind": "inferred"}  # extra cards unknown: nothing to check
    ScoringDeck.model_validate_json(json.dumps(data))


def test_unknown_equipment_is_default_equipment() -> None:
    data = _deck()
    del data["unknown_equipment"]  # a file from before the field
    ScoringDeck.model_validate_json(json.dumps(data))
    data["unknown_equipment"] = data["default_loadout"]
    ScoringDeck.model_validate_json(json.dumps(data))
    data["unknown_equipment"] = data["side_equipment"]
    assert "not in the default loadout" in _problems(ScoringDeck, data)[0]


def test_cards_are_listed_once() -> None:
    data = _deck()
    data["main"] *= 2
    assert "listed twice" in _problems(ScoringDeck, data)[0]
    data = _deck()
    data["matchups"][0]["cards_out"] = data["matchups"][0]["cards_in"]
    assert "both in and out" in _problems(ScoringDeck, data)[0]
