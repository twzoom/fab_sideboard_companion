"""Tests for the card database loader and lookups."""

import datetime as dt
import hashlib
from pathlib import Path

import pytest

from fab_sideboard_companion import paths
from fab_sideboard_companion.cards.database import (
    CARD_FILE,
    DATA_FILES,
    DEFAULT_DATA_DIR,
    HASH_FILE,
    LEGALITY_FILE,
    VERSION_FILE,
    CardDatabase,
    CardDataError,
    CardDataMissingError,
    UnknownCardError,
    card_data_version,
    check_card_data,
    hash_file_content,
    installed_version,
    loose_name,
    read_hash_file,
)
from fab_sideboard_companion.cards.legality import LegalityError
from fab_sideboard_companion.cards.overrides import (
    LegalityOverride,
    LegalityOverrides,
)
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format, Pitch
from tests.factories import make_card, write_pre_living_legend_data

FIXTURES = Path(__file__).parents[1] / "fixtures"
SAMPLE_CSV = (FIXTURES / "cards_sample.csv").read_bytes()
SAMPLE_LEGALITY = (FIXTURES / "legality_sample.json").read_bytes()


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


@pytest.mark.parametrize(
    ("name", "loose"),
    [
        ("Olé", "ole"),
        ("Bolt'n' Shot", "boltn shot"),
        ("Bolt\N{RIGHT SINGLE QUOTATION MARK}n Shot", "boltn shot"),
        ("One-two-punch", "one two punch"),
        ("One\N{NON-BREAKING HYPHEN}Two  Punch", "one two punch"),
        (
            "Tremor of \N{LATIN SMALL LETTER I WITH ACUTE}Arathael",
            "tremor of iarathael",
        ),
        ("Arakni, Redback", "arakni, redback"),  # commas kept
        ("Comet Storm // Shock", "comet storm // shock"),
    ],
)
def test_loose_name(name: str, loose: str) -> None:
    assert loose_name(name) == loose


def test_name_lookup_loose_unique(card_db: CardDatabase) -> None:
    """Exact name first, then a loose match when exactly one card matches."""
    ole = CardKey("Olé", Pitch.BLUE)
    assert [card.key for card in card_db.by_name("Olé")] == [ole]
    assert [card.key for card in card_db.by_name("OLE")] == [ole]
    assert [card.key for card in card_db.by_name("dorinthea-ironsong")] == [
        CardKey("Dorinthea Ironsong")
    ]
    assert card_db.real_name("glistening steelblade") == "Glistening Steelblade"
    assert card_db.find(CardKey("ole", Pitch.BLUE)).key == ole
    with pytest.raises(UnknownCardError) as info:
        card_db.find(CardKey("ole", Pitch.RED))
    assert info.value.suggestions == [str(ole)]
    with pytest.raises(UnknownCardError):
        card_db.find(CardKey("Olé Olé", Pitch.BLUE))


def test_name_lookup_loose_ambiguous() -> None:
    """Two names matching loosely: neither is picked; both are suggested."""
    db = CardDatabase(
        {
            card.key: card
            for card in (make_card("Cut 'n Carve"), make_card("Cut n' Carve"))
        }
    )
    assert db.real_name("Cut 'n Carve") == "Cut 'n Carve"  # exact still wins
    assert db.real_name("cut n carve") is None
    with pytest.raises(UnknownCardError) as info:
        db.by_name("cut n carve")
    assert info.value.suggestions == ["Cut 'n Carve", "Cut n' Carve"]


def test_legal_heroes_cc(card_db: CardDatabase) -> None:
    names = {h.key.name for h in card_db.heroes(Format.CC)}
    assert "Dorinthea Ironsong" in names
    assert "Kano" not in names  # young hero: not CC legal
    assert "Aurora, Shooting Star" not in names  # Living Legend
    assert "Teklovossen, the Mechropotent" not in names  # Demi-Hero back face
    assert "Kayo, Armed and Dangerous" not in names  # Living Legend (policy table)


def test_legal_heroes_sage(card_db: CardDatabase) -> None:
    """Kano is legal, Chane/Briar/Oldhim/Oscilio are benched (legal + banned)."""
    names = [h.key.name for h in card_db.heroes(Format.SAGE)]
    assert names == ["Kano", "Puffin", "Scurv, Stowaway"]
    for name in ("Chane", "Briar", "Oldhim", "Oscilio"):
        hero = card_db.get(CardKey(name))
        assert hero.legality[Format.SAGE]
        assert hero.banned[Format.SAGE]


def test_pit_fighter_is_no_legal_hero(card_db: CardDatabase) -> None:
    """A Pit-Fighter hero is legal in no format."""
    bolfar = card_db.get(CardKey("Bolfar, Bear Hands"))
    for fmt in Format:
        assert not bolfar.legality[fmt], fmt
        assert bolfar not in card_db.heroes(fmt), fmt


FILES = {CARD_FILE: SAMPLE_CSV, LEGALITY_FILE: SAMPLE_LEGALITY}
SUMS = hash_file_content(FILES)
DIGEST = hashlib.sha256(SUMS).hexdigest()
VERSION = card_data_version(dt.date(2026, 11, 15), DIGEST)


def test_card_data_version() -> None:
    assert f"vault-2026-11-15-{DIGEST[:8]}" == VERSION


def test_hash_file_content_covers_both_files_in_order() -> None:
    lines = SUMS.decode().splitlines()
    assert [line.split("  ")[1] for line in lines] == list(DATA_FILES)
    assert lines[0] == f"{hashlib.sha256(SAMPLE_CSV).hexdigest()}  {CARD_FILE}"


def test_default_data_dir_follows_the_app_data_folder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Fixed at import: the folder of a run without FAB_SIDEBOARD_HOME.
    monkeypatch.delenv(paths.HOME_VARIABLE)
    assert paths.data_dir() / "cards" == DEFAULT_DATA_DIR


def _write_card_data(data_dir: Path) -> Path:
    """Write ``<VERSION>/``: the CSV, ``legality.json`` and their hash file."""
    folder = data_dir / VERSION
    folder.mkdir(parents=True)
    for name, content in FILES.items():
        (folder / name).write_bytes(content)
    (folder / HASH_FILE).write_bytes(SUMS)
    return folder


def test_load_checks_and_records_the_version(
    tmp_path: Path, card_db: CardDatabase
) -> None:
    _write_card_data(tmp_path)
    db = CardDatabase.load(VERSION, base_dir=tmp_path)
    assert db.version == VERSION
    assert len(db) == len(card_db)
    assert card_db.version is None
    assert not db.get(CardKey("Kano")).banned[Format.SAGE]


@pytest.mark.parametrize("name", DATA_FILES)
def test_load_rejects_edited_files(tmp_path: Path, name: str) -> None:
    """A truncated or edited file fails before it is parsed."""
    folder = _write_card_data(tmp_path)
    (folder / name).write_bytes(FILES[name][:-10])
    with pytest.raises(CardDataError, match=rf"{name}: SHA-256 .*fetch-cards"):
        CardDatabase.load(VERSION, base_dir=tmp_path)


def test_load_applies_overrides(tmp_path: Path) -> None:
    _write_card_data(tmp_path)
    key = CardKey("Sink Below", Pitch.RED)
    entry = LegalityOverride(name=key.name, cc="banned")
    overrides = LegalityOverrides("my.toml", (entry,))
    db = CardDatabase.load(VERSION, base_dir=tmp_path, overrides=overrides)
    assert db.get(key).banned[Format.CC]
    assert not CardDatabase.load(VERSION, base_dir=tmp_path).get(key).banned[Format.CC]


def test_load_rejects_an_edited_hash_file(tmp_path: Path) -> None:
    """Hashes that match the files but not the version: edited by hand."""
    folder = _write_card_data(tmp_path)
    (folder / HASH_FILE).write_bytes(SUMS + b"\n")
    with pytest.raises(CardDataError, match=r"SHA256SUMS: SHA-256 .* the version"):
        CardDatabase.load(VERSION, base_dir=tmp_path)


def test_load_rejects_a_version_naming_another_hash(tmp_path: Path) -> None:
    folder = _write_card_data(tmp_path)
    other = "vault-2026-11-15-00000000"
    folder.rename(tmp_path / other)
    with pytest.raises(CardDataError, match="does not match"):
        CardDatabase.load(other, base_dir=tmp_path)


@pytest.mark.parametrize("version", ["v8.2.0", "vault-2026-11-15", "vault-x-12345678"])
def test_load_rejects_malformed_versions(tmp_path: Path, version: str) -> None:
    with pytest.raises(CardDataError, match="vault-YYYY-MM-DD"):
        CardDatabase.load(version, base_dir=tmp_path)


@pytest.mark.parametrize(
    ("name", "message"),
    [
        pytest.param(HASH_FILE, "hash file not found", id="hash-file"),
        pytest.param(
            LEGALITY_FILE,
            r"legality\.json is missing .*fetch-cards",
            id="legality-lists-fetched-before-their-build",
        ),
    ],
)
def test_load_with_a_missing_file_fails(
    tmp_path: Path, name: str, message: str
) -> None:
    folder = _write_card_data(tmp_path)
    (folder / name).unlink()
    with pytest.raises(CardDataError, match=message):
        CardDatabase.load(VERSION, base_dir=tmp_path)


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (f"{'0' * 64}  other.csv\n", "public_card_data.csv is missing or not in"),
        ("not-a-hash  public_card_data.csv\n", "expected lines"),
        (f"{'0' * 64}\n", "expected lines"),
    ],
)
def test_bad_hash_file_fails(tmp_path: Path, content: str, message: str) -> None:
    folder = _write_card_data(tmp_path)
    (folder / HASH_FILE).write_text(content, encoding="utf-8")
    with pytest.raises(CardDataError, match=message):
        CardDatabase.load(VERSION, base_dir=tmp_path)


def test_hash_file_holds_several_files(tmp_path: Path) -> None:
    path = tmp_path / HASH_FILE
    path.write_text(f"{'0' * 64}  a.json\n\n{'1' * 64} *b.csv\n", encoding="utf-8")
    assert read_hash_file(path) == {"a.json": "0" * 64, "b.csv": "1" * 64}


def test_from_path_reads_the_legality_file(card_db: CardDatabase) -> None:
    sample = FIXTURES / "legality_sample.json"
    db = CardDatabase.from_path(FIXTURES / "cards_sample.csv", sample)
    assert [card.key for card in db] == [card.key for card in card_db]


def test_malformed_legality_file_fails(tmp_path: Path) -> None:
    path = tmp_path / LEGALITY_FILE
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(LegalityError, match="not in the expected format"):
        CardDatabase.from_path(FIXTURES / "cards_sample.csv", path)


def test_load_of_data_from_before_living_legend_fails(tmp_path: Path) -> None:
    version = write_pre_living_legend_data(tmp_path)
    with pytest.raises(
        LegalityError, match=r"made before Living Legend support.*fetch-cards"
    ):
        CardDatabase.load(version, base_dir=tmp_path)


def test_missing_file_error(tmp_path: Path) -> None:
    with pytest.raises(CardDataMissingError, match=r"fab-sideboard fetch-cards"):
        CardDatabase.load(VERSION, base_dir=tmp_path)
    with pytest.raises(CardDataMissingError, match="not found"):
        CardDatabase.from_path(tmp_path / CARD_FILE, FIXTURES / "legality_sample.json")


def test_check_card_data_returns_the_folder(tmp_path: Path) -> None:
    folder = _write_card_data(tmp_path)
    assert check_card_data(tmp_path, VERSION) == folder


def test_installed_version_reads_the_version_file(tmp_path: Path) -> None:
    """The app loads the card data named in ``data/cards/VERSION``."""
    (tmp_path / VERSION_FILE).write_text(f"{VERSION}\n", encoding="utf-8")
    assert installed_version(tmp_path) == VERSION


@pytest.mark.parametrize(
    ("content", "error", "message"),
    [
        pytest.param(None, CardDataMissingError, "fetch-cards", id="no-file"),
        pytest.param("  \n", CardDataError, "empty", id="blank-file"),
    ],
)
def test_installed_version_without_a_usable_file_fails(
    tmp_path: Path, content: str | None, error: type[Exception], message: str
) -> None:
    if content is not None:
        (tmp_path / VERSION_FILE).write_text(content, encoding="utf-8")
    with pytest.raises(error, match=message):
        installed_version(tmp_path)


@pytest.mark.slow
def test_downloaded_data_loads(pinned_card_db: CardDatabase) -> None:
    """The downloaded data matches its hash file and loads with its legality."""
    version = installed_version()
    assert pinned_card_db.version == version
    assert check_card_data(DEFAULT_DATA_DIR, version).name == version
    assert pinned_card_db.get(CardKey("Kano")).is_hero
