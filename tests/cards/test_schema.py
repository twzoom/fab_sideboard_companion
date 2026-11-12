"""Tests for the raw card JSON schema."""

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from fab_sideboard_companion.cards.schema import (
    RawCard,
    load_raw_cards,
    parse_raw_cards,
)

SAMPLE = Path(__file__).parent.parent / "fixtures" / "cards_sample.json"


def _sample_dicts() -> list[dict[str, Any]]:
    return json.loads(SAMPLE.read_text(encoding="utf-8"))


def _card(**overrides: object) -> dict[str, Any]:
    return {**_sample_dicts()[0], **overrides}


def test_sample_parses() -> None:
    cards = load_raw_cards(SAMPLE)
    by_name = {(c.name, c.pitch): c for c in cards}
    assert len(cards) == len(_sample_dicts()) >= 30
    singularity = by_name["Singularity", "1"]
    info = singularity.printings[0].double_sided_card_info[0]
    assert info.is_front
    assert info.is_dfc
    assert by_name["Hyper Scrapper", "3"].cost == "X"
    assert by_name["Cosmic Awakening", "3"].power == "*"
    assert by_name["Dorinthea Ironsong", ""].pitch == ""
    assert by_name["Ball Lightning", "2"].cc_banned


def test_missing_required_field_fails_loudly() -> None:
    data = _card()
    del data["types"]
    with pytest.raises(ValidationError):
        RawCard.model_validate(data)


def test_wrong_type_fails() -> None:
    with pytest.raises(ValidationError):
        RawCard.model_validate(_card(cc_legal="true"))


def test_unknown_fields_ignored() -> None:
    assert RawCard.model_validate(_card(brand_new_field=1)).name


@pytest.mark.parametrize("pitch", ["", "1", "2", "3", "4"])
def test_valid_pitch(pitch: str) -> None:
    assert RawCard.model_validate(_card(pitch=pitch)).pitch == pitch


def test_missing_pitch_is_blank() -> None:
    data = _card()
    del data["pitch"]
    assert RawCard.model_validate(data).pitch == ""


@pytest.mark.parametrize("pitch", ["0", "5", "red", None, 1])
def test_unknown_pitch_fails(pitch: object) -> None:
    with pytest.raises(ValidationError):
        RawCard.model_validate(_card(pitch=pitch))


def test_parse_raw_cards_rejects_non_list() -> None:
    with pytest.raises(ValidationError):
        parse_raw_cards({"name": "x"})
