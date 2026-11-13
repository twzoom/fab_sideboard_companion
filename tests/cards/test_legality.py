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
    normalize_name,
    parse_snapshot,
    pinned_snapshot_path,
    vault_key,
)
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format, Pitch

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


@pytest.mark.parametrize(
    ("vault", "community"),
    [
        ("Comet Storm||Shock", "Comet Storm // Shock"),
        ("Bolt'n Shot", "Bolt'n' Shot"),
        ("Cut 'n Carve", "Cut n' Carve"),
        ("Tremor of i'Arathael", "Tremor of íArathael"),
        ("Knife through Butter", "Knife Through Butter"),
        ("Longdraw Half-Glove", "Longdraw Half-glove"),
        ("One-two-punch", "One-Two Punch"),
        ("Visit the Winner Takes All", "Visit the 'Winner Takes All'"),
        ("Ezy Sqeez Bookie Syndicate", "Ez Sqeez Bookie Syndicate"),
        ("Olé", "Ole"),
        ("10,000 Year Reunion", "10,000  Year Reunion"),
    ],
)
def test_names_match_after_normalization(vault: str, community: str) -> None:
    assert normalize_name(vault) == normalize_name(community)


def test_different_names_stay_apart() -> None:
    assert normalize_name("Knife Through") != normalize_name("Knife through Butter")
    assert normalize_name("Arakni, Redback") == "arakni, redback"  # commas kept


def test_vault_key_includes_pitch() -> None:
    assert vault_key("Ball Lightning", 1) != vault_key("Ball Lightning", 2)
    assert vault_key("Kano", Pitch.WHITE) == ("kano", 0)


def test_index_looks_up_community_keys() -> None:
    index = LegalityIndex([_vault("Comet Storm||Shock", 1, sage="banned")])
    card = index.get(CardKey("Comet Storm // Shock", Pitch.RED))
    assert card is not None
    assert card.status(Format.SAGE) == "banned"
    assert card.status(Format.CC) == "legal"
    assert index.get(CardKey("Comet Storm // Shock", Pitch.YELLOW)) is None
    assert len(index) == 1


def test_index_merges_agreeing_duplicates() -> None:
    # The vault lists "Olé" (blue) twice: ol-3 and ole-3.
    index = LegalityIndex([_vault("Olé", 3), _vault("Olé", 3, card_id="x")])
    assert len(index) == 1


@pytest.mark.parametrize(
    "fields",
    [
        {"cc": "banned"},
        {"sage": "not legal"},
        {"cc": "not legal", "checked": True, "living_legend": True},
        {"checked": True},
    ],
)
def test_index_rejects_conflicting_duplicates(fields: dict[str, object]) -> None:
    """Duplicates differing in any merged field fail, whatever their order."""
    first, second = _vault("Olé", 3), _vault("Ole", 3, **fields)
    for cards in ([first, second], [second, first]):
        with pytest.raises(LegalityError, match="differ in legality"):
            LegalityIndex(cards)


def test_index_rejects_duplicates_differing_in_living_legend() -> None:
    hero = _vault("Kayo", cc="not legal", checked=True)
    legend = hero.model_copy(update={"living_legend": True})
    with pytest.raises(LegalityError, match="Living Legend"):
        LegalityIndex([hero, legend])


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
    chane = index.get(CardKey("Chane"))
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
    index = LegalityIndex(snapshot.cards)
    for name in ("Chane", "Briar", "Oldhim", "Oscilio"):  # benched (owner-verified)
        card = index.get(CardKey(name))
        assert card is not None
        assert card.sage == "banned"
    for name in ("Kano", "Kayo", "Ira, Crimson Haze"):  # back in SAGE
        card = index.get(CardKey(name))
        assert card is not None
        assert card.sage == "legal"
    for name in NOT_LEGAL_HEROES:  # legal in neither format (owner-verified)
        card = index.get(CardKey(name))
        assert card is not None
        assert (card.cc, card.sage) == ("not legal", "not legal")
        assert card.checked
        assert not card.living_legend
