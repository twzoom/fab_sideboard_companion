"""Tests for the card database loader."""

import hashlib
from pathlib import Path

import pytest

from fab_sideboard_companion.cards.database import (
    CardDatabase,
    CardDataMissingError,
    UnknownCardError,
)
from fab_sideboard_companion.cards.legality import LegalityError
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format, LegalitySource, Pitch


def test_lookup(card_db: CardDatabase) -> None:
    kano = card_db.get(CardKey("Kano", Pitch.WHITE))
    assert kano.is_hero
    assert [c.key for c in card_db.by_name("kano")] == [kano.key]
    assert kano.key in card_db
    assert len(card_db) == len(list(card_db))
    pitched = next(c for c in card_db if c.key.pitch != Pitch.WHITE)
    siblings = card_db.by_name(pitched.key.name)
    assert pitched in siblings
    assert [c.key for c in siblings] == sorted(c.key for c in siblings)


def test_back_face_is_gettable(card_db: CardDatabase) -> None:
    teklo = card_db.get(CardKey("Teklovossen, the Mechropotent", Pitch.WHITE))
    assert teklo.is_back_face
    assert teklo.is_demi_hero


def test_unknown_card_suggests(card_db: CardDatabase) -> None:
    with pytest.raises(UnknownCardError) as info:
        card_db.get(CardKey("Dorinthea Ironsog", Pitch.WHITE))
    assert info.value.suggestions[0] == "Dorinthea Ironsong"
    assert "Dorinthea Ironsong" in str(info.value)
    with pytest.raises(UnknownCardError):
        card_db.by_name("zzzzzz")


def test_unknown_pitch_suggests_existing_pitches(card_db: CardDatabase) -> None:
    pitched = next(c for c in card_db if c.key.pitch == Pitch.RED)
    missing = CardKey(pitched.key.name, Pitch.PURPLE)
    with pytest.raises(UnknownCardError) as info:
        card_db.get(missing)
    assert str(pitched.key) in info.value.suggestions


def test_legal_heroes_cc(card_db: CardDatabase) -> None:
    names = {h.key.name for h in card_db.heroes(Format.CC)}
    assert "Dorinthea Ironsong" in names
    assert "Kano" not in names  # young hero: not CC legal
    assert "Aurora, Shooting Star" not in names  # Living Legend
    assert "Teklovossen, the Mechropotent" not in names  # Demi-Hero back face
    assert "Kayo, Armed and Dangerous" not in names  # Living Legend per the vault


def test_legal_heroes_sage(card_db: CardDatabase) -> None:
    """Vault legality: Kano is back, Chane/Briar/Oldhim/Oscilio are benched."""
    assert [h.key.name for h in card_db.heroes(Format.SAGE)] == ["Kano"]
    for name in ("Chane", "Briar", "Oldhim", "Oscilio"):
        hero = card_db.get(CardKey(name))
        assert hero.legality[Format.SAGE]
        assert hero.banned[Format.SAGE]


def test_load_uses_pinned_legality(tmp_path: Path) -> None:
    sample = Path(__file__).parents[1] / "fixtures"
    (tmp_path / "v0").mkdir()
    (tmp_path / "v0" / "card.json").write_bytes(
        (sample / "cards_sample.json").read_bytes()
    )
    (tmp_path / "legality").mkdir()
    content = (sample / "legality_sample.json").read_bytes()
    (tmp_path / "legality" / "vault.json").write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    (tmp_path / "legality.sha256").write_text(f"{digest}  legality/vault.json\n")
    db = CardDatabase.load("v0", base_dir=tmp_path)
    kano = db.get(CardKey("Kano"))
    assert kano.legality_source is LegalitySource.VAULT
    assert not kano.banned[Format.SAGE]


def test_load_without_legality_pointer_fails(tmp_path: Path) -> None:
    (tmp_path / "v0").mkdir()
    (tmp_path / "v0" / "card.json").write_text("[]")
    with pytest.raises(LegalityError, match=r"scripts/fetch_legality\.py"):
        CardDatabase.load("v0", base_dir=tmp_path)


def test_from_path_without_legality_uses_community(card_db: CardDatabase) -> None:
    sample = Path(__file__).parents[1] / "fixtures" / "cards_sample.json"
    community = CardDatabase.from_path(sample)
    kano = community.get(CardKey("Kano"))
    assert kano.legality_source is LegalitySource.COMMUNITY
    assert kano.banned[Format.SAGE]  # community v8.2.0 still has Kano banned
    assert card_db.get(CardKey("Kano")).legality_source is LegalitySource.VAULT


def test_missing_file_error(tmp_path: Path) -> None:
    with pytest.raises(CardDataMissingError, match=r"scripts/fetch_cards\.py"):
        CardDatabase.load("v0", base_dir=tmp_path)
