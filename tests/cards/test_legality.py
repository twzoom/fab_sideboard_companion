"""Tests for the official card vault legality snapshot."""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from fab_sideboard_companion.cards.legality import (
    LegalityError,
    LegalityIndex,
    VaultCard,
    load_pinned_snapshot,
    load_snapshot,
    parse_snapshot,
    pinned_snapshot_path,
)
from fab_sideboard_companion.domain.enums import Format

FIXTURES = Path(__file__).parents[1] / "fixtures"
SAMPLE = FIXTURES / "legality_sample.json"
PINNED_DIR = Path(__file__).parents[2] / "data" / "cards"
NOT_LEGAL_HEROES = (
    "Brutus, Summa Rudis",
    "Ruu'di, Gem Keeper",
    "Taipanis, Dracai of Judgement",
    "The Librarian, Magister of History",
    "Theryon, Magister of Justice",
)
"""Heroes legal in neither CC nor SAGE and not Living Legends (owner-verified)."""


def _vault(name: str, pitch: int = 0, **fields: object) -> VaultCard:
    data: dict[str, Any] = {
        "card_id": name.lower(),
        "name": name,
        "pitch": pitch,
        "cc": "legal",
        "sage": "legal",
    }
    return VaultCard.model_validate(data | fields)


def test_index_looks_up_card_ids() -> None:
    index = LegalityIndex([_vault("Comet Storm||Shock", 1, sage="banned")])
    card = index.get("comet storm||shock")
    assert card is not None
    assert card.status(Format.SAGE) == "banned"
    assert card.status(Format.CC) == "legal"
    assert index.get("comet-storm--shock-2") is None
    assert len(index) == 1


def test_index_rejects_a_card_id_listed_twice() -> None:
    with pytest.raises(LegalityError, match="twice"):
        LegalityIndex([_vault("Olé", 3), _vault("Ole", 3, card_id="olé")])


def test_index_keeps_same_named_cards_apart() -> None:
    """The vault lists Olé (blue) twice, as ``ol-3`` and ``ole-3``."""
    index = LegalityIndex([_vault("Olé", 3, card_id="ol-3"), _vault("Olé", 3)])
    assert len(index) == 2


@pytest.mark.parametrize(
    "fields",
    [{"cc": "suspended"}, {"pitch": 5}, {"pitch": None}, {"extra": 1}],
)
def test_vault_card_is_strict(fields: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        VaultCard.model_validate(_vault("Kano").model_dump() | fields)


def test_sample_snapshot_parses() -> None:
    snapshot = load_snapshot(SAMPLE)
    assert snapshot.fetched == "2026-11-11"
    index = LegalityIndex(snapshot.cards)
    chane = index.get("chane")
    assert chane is not None
    assert (chane.sage, chane.checked) == ("banned", True)


def test_snapshot_date_is_checked() -> None:
    data = json.loads(SAMPLE.read_bytes()) | {"fetched": "11/11/2026"}
    with pytest.raises(ValidationError):
        parse_snapshot(json.dumps(data).encode())


def _pin(directory: Path, content: bytes, digest: str | None = None) -> None:
    (directory / "legality").mkdir()
    (directory / "legality" / "vault.json").write_bytes(content)
    digest = digest or hashlib.sha256(content).hexdigest()
    pointer = f"{digest}  legality/vault.json\n"
    (directory / "legality.sha256").write_text(pointer, encoding="utf-8")


def test_load_pinned_snapshot(tmp_path: Path) -> None:
    _pin(tmp_path, SAMPLE.read_bytes())
    assert load_pinned_snapshot(tmp_path) == load_snapshot(SAMPLE)


def test_pinned_snapshot_edited_by_hand_fails(tmp_path: Path) -> None:
    _pin(tmp_path, SAMPLE.read_bytes(), digest="0" * 64)
    with pytest.raises(LegalityError, match="SHA-256 mismatch"):
        load_pinned_snapshot(tmp_path)


def test_pinned_snapshot_missing_file_fails(tmp_path: Path) -> None:
    _pin(tmp_path, b"{}")
    (tmp_path / "legality" / "vault.json").unlink()
    with pytest.raises(LegalityError, match="not found"):
        load_pinned_snapshot(tmp_path)


@pytest.mark.parametrize("pointer", ["", "abc legality/vault.json", "a b c"])
def test_malformed_pointer_fails(tmp_path: Path, pointer: str) -> None:
    (tmp_path / "legality.sha256").write_text(pointer, encoding="utf-8")
    with pytest.raises(LegalityError, match="expected one line"):
        pinned_snapshot_path(tmp_path)


def test_pinned_snapshot_in_repo_is_intact() -> None:
    """The committed snapshot matches its pinned hash (it is never hand-edited)."""
    snapshot = load_pinned_snapshot(PINNED_DIR)
    by_name = {card.name: card for card in snapshot.cards if card.pitch == 0}
    for name in ("Chane", "Briar", "Oldhim", "Oscilio"):  # benched (owner-verified)
        assert by_name[name].sage == "banned"
    for name in ("Kano", "Kayo", "Ira, Crimson Haze"):  # back in SAGE
        assert by_name[name].sage == "legal"
    for name in NOT_LEGAL_HEROES:  # legal in neither format (owner-verified)
        card = by_name[name]
        assert (card.cc, card.sage) == ("not legal", "not legal")
        assert card.checked
        assert not card.living_legend
