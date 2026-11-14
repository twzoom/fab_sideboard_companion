"""Tests for the card database loader."""

import hashlib
from pathlib import Path

import pytest

from fab_sideboard_companion.cards.database import (
    DEFAULT_DATA_DIR,
    CardDatabase,
    CardDataError,
    CardDataMissingError,
    UnknownCardError,
    check_card_data,
    pinned_card_sha256,
    pinned_version,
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
    names = [h.key.name for h in card_db.heroes(Format.SAGE)]
    assert names == ["Kano", "Puffin", "Scurv, Stowaway"]
    for name in ("Chane", "Briar", "Oldhim", "Oscilio"):
        hero = card_db.get(CardKey(name))
        assert hero.legality[Format.SAGE]
        assert hero.banned[Format.SAGE]


def _write_card_data(data_dir: Path, content: bytes, version: str = "v0") -> None:
    """Write ``<version>/card.json`` and pin its hash in ``card.sha256``."""
    (data_dir / version).mkdir()
    (data_dir / version / "card.json").write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    (data_dir / "card.sha256").write_text(f"{digest}  {version}/card.json\n")


FIXTURES = Path(__file__).parents[1] / "fixtures"
SAMPLE_VERSION = "v8.2.0"
"""``community_version`` of ``legality_sample.json``."""


def _write_sample_data(data_dir: Path, version: str = SAMPLE_VERSION) -> None:
    """Pin the sample cards as ``version`` and the sample legality snapshot."""
    _write_card_data(data_dir, (FIXTURES / "cards_sample.json").read_bytes(), version)
    (data_dir / "legality").mkdir()
    content = (FIXTURES / "legality_sample.json").read_bytes()
    (data_dir / "legality" / "vault.json").write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    (data_dir / "legality.sha256").write_text(f"{digest}  legality/vault.json\n")


def test_load_uses_pinned_legality(tmp_path: Path) -> None:
    _write_sample_data(tmp_path)
    db = CardDatabase.load(SAMPLE_VERSION, base_dir=tmp_path)
    kano = db.get(CardKey("Kano"))
    assert kano.legality_source is LegalitySource.VAULT
    assert not kano.banned[Format.SAGE]


def test_load_records_the_version(tmp_path: Path, card_db: CardDatabase) -> None:
    """``load`` names its card data version; fixture data has none (T26)."""
    _write_sample_data(tmp_path)
    assert CardDatabase.load(SAMPLE_VERSION, base_dir=tmp_path).version == (
        SAMPLE_VERSION
    )
    assert card_db.version is None
    assert CardDatabase({}, version="v0").version == "v0"


def test_load_rejects_snapshot_of_other_version(tmp_path: Path) -> None:
    """A card-data bump needs a new snapshot (owner decision 2026-11-12)."""
    _write_sample_data(tmp_path, version="v8.3.0")
    with pytest.raises(
        LegalityError, match=r"for card data v8\.2\.0, not v8\.3\.0.*fetch_legality"
    ):
        CardDatabase.load("v8.3.0", base_dir=tmp_path)


def test_load_without_legality_pointer_fails(tmp_path: Path) -> None:
    _write_card_data(tmp_path, b"[]")
    with pytest.raises(LegalityError, match=r"scripts/fetch_legality\.py"):
        CardDatabase.load("v0", base_dir=tmp_path)


def test_load_rejects_altered_card_json(tmp_path: Path) -> None:
    """A card.json that does not match its pin fails before it is parsed."""
    _write_card_data(tmp_path, b"[]")
    (tmp_path / "v0" / "card.json").write_bytes(b"[] ")
    with pytest.raises(CardDataError, match=r"SHA-256 mismatch.*fetch_cards\.py"):
        CardDatabase.load("v0", base_dir=tmp_path)


def test_load_without_card_pin_fails(tmp_path: Path) -> None:
    _write_card_data(tmp_path, b"[]")
    (tmp_path / "card.sha256").unlink()
    with pytest.raises(CardDataError, match="pin not found"):
        CardDatabase.load("v0", base_dir=tmp_path)


@pytest.mark.parametrize(
    ("pin", "message"),
    [
        (f"{'0' * 64}  v1/card.json\n", "no pinned SHA-256 for v0"),
        ("not-a-hash  v0/card.json\n", "expected lines"),
        (f"{'0' * 64}\n", "expected lines"),
    ],
)
def test_bad_card_pin_fails(tmp_path: Path, pin: str, message: str) -> None:
    _write_card_data(tmp_path, b"[]")
    (tmp_path / "card.sha256").write_text(pin)
    with pytest.raises(CardDataError, match=message):
        CardDatabase.load("v0", base_dir=tmp_path)


def test_pin_file_holds_several_versions(tmp_path: Path) -> None:
    other = f"{'0' * 64}  v1/card.json\n"
    (tmp_path / "card.sha256").write_text(f"{other}\n{'1' * 64}  v0/card.json\n")
    assert pinned_card_sha256(tmp_path, "v0") == "1" * 64
    assert pinned_card_sha256(tmp_path, "v1") == "0" * 64


@pytest.mark.slow
def test_pinned_card_json_matches_its_pin() -> None:
    """The tracked pin matches the pinned card.json (when downloaded)."""
    version = (DEFAULT_DATA_DIR / "VERSION").read_text(encoding="utf-8").strip()
    if not (DEFAULT_DATA_DIR / version / "card.json").is_file():
        pytest.skip("pinned card.json not downloaded (scripts/fetch_cards.py)")
    path = check_card_data(DEFAULT_DATA_DIR, version)
    assert path == DEFAULT_DATA_DIR / version / "card.json"


@pytest.mark.slow
def test_pinned_data_loads() -> None:
    """The pinned card.json and legality snapshot load together.

    Bumping ``VERSION`` without re-fetching the snapshot fails here.
    """
    version = (DEFAULT_DATA_DIR / "VERSION").read_text(encoding="utf-8").strip()
    if not (DEFAULT_DATA_DIR / version / "card.json").is_file():
        pytest.skip("pinned card.json not downloaded (scripts/fetch_cards.py)")
    db = CardDatabase.load(version)
    assert db.get(CardKey("Kano")).legality_source is LegalitySource.VAULT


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


def test_pinned_version_reads_the_version_file(tmp_path: Path) -> None:
    """The app loads the card data named in ``data/cards/VERSION`` (T27)."""
    (tmp_path / "VERSION").write_text("v8.2.0\n", encoding="utf-8")
    assert pinned_version(tmp_path) == "v8.2.0"


def test_pinned_version_without_the_file_fails(tmp_path: Path) -> None:
    with pytest.raises(CardDataMissingError, match="fetch_cards"):
        pinned_version(tmp_path)


def test_pinned_version_blank_file_fails(tmp_path: Path) -> None:
    (tmp_path / "VERSION").write_text("  \n", encoding="utf-8")
    with pytest.raises(CardDataError, match="empty"):
        pinned_version(tmp_path)


def test_pinned_version_default_is_the_checkout() -> None:
    expected = (DEFAULT_DATA_DIR / "VERSION").read_text(encoding="utf-8").strip()
    assert pinned_version() == expected
