"""Tests for the card data copy that `pr-flow start` runs in a new worktree."""

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.fetch.hero_art import ART_DIR

if TYPE_CHECKING:
    from collections.abc import Callable

SCRIPT = Path(__file__).parents[2] / "scripts" / "copy_card_data.py"
_spec = importlib.util.spec_from_file_location("copy_card_data", SCRIPT)
assert _spec is not None
assert _spec.loader is not None
copy_card_data = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(copy_card_data)

VERSION = "vault-2026-01-01-0123abcd"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    cards = tmp_path / "main" / "data" / "cards"
    (cards / VERSION).mkdir(parents=True)
    (cards / VERSION / "card.csv").write_text("cards", encoding="utf-8")
    (cards / "old-version").mkdir()
    (cards / "products.json").write_text("{}", encoding="utf-8")
    (cards / "VERSION").write_text(f"{VERSION}\n", encoding="utf-8")
    return tmp_path / "main"


@pytest.fixture
def run(
    capsys: pytest.CaptureFixture[str],
) -> Callable[[Path, Path], tuple[int, str, str]]:
    def _run(root: Path, wt: Path) -> tuple[int, str, str]:
        code = copy_card_data.main([str(root), str(wt)])
        captured = capsys.readouterr()
        return code, captured.out.strip(), captured.err.strip()

    return _run


def test_copies_the_version_and_its_folder_only(
    root: Path, tmp_path: Path, run: Callable[[Path, Path], tuple[int, str, str]]
) -> None:
    wt = tmp_path / "wt"
    assert run(root, wt) == (0, f"card data {VERSION}", "")
    cards = wt / "data" / "cards"
    assert (cards / "VERSION").read_text(encoding="utf-8").strip() == VERSION
    assert (cards / VERSION / "card.csv").read_text(encoding="utf-8") == "cards"
    assert sorted(path.name for path in cards.iterdir()) == ["VERSION", VERSION]


@pytest.mark.parametrize(
    ("missing", "error"),
    [
        ("VERSION", "VERSION does not exist: run scripts/fetch_cards.py"),
        (VERSION, f"{VERSION} named by VERSION is not a card data folder"),
    ],
)
def test_missing_data_fails_with_one_line(
    root: Path,
    tmp_path: Path,
    run: Callable[[Path, Path], tuple[int, str, str]],
    missing: str,
    error: str,
) -> None:
    path = root / "data" / "cards" / missing
    path.rename(path.with_name("moved"))
    code, out, err = run(root, tmp_path / "wt")
    assert (code, out) == (1, "")
    assert err.startswith("card data: ")
    assert err.endswith(error)
    assert "\n" not in err
    assert not (tmp_path / "wt").exists()


def test_copy_failure_fails_with_one_line(
    root: Path,
    tmp_path: Path,
    run: Callable[[Path, Path], tuple[int, str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def copytree(*_args: object) -> None:
        message = "disk\nfull"
        raise OSError(message)

    monkeypatch.setattr(copy_card_data.shutil, "copytree", copytree)
    assert run(root, tmp_path / "wt") == (1, "", "card data: copying failed: disk full")


def test_copies_the_hero_art_when_there_is_some(
    root: Path, tmp_path: Path, run: Callable[[Path, Path], tuple[int, str, str]]
) -> None:
    art = root / "data" / "cards" / copy_card_data.HERO_ART
    art.mkdir()
    (art / "kano-1234abcd.webp").write_bytes(b"art")
    wt = tmp_path / "wt"
    assert run(root, wt)[0] == 0
    copied = wt / "data" / "cards" / copy_card_data.HERO_ART / "kano-1234abcd.webp"
    assert copied.read_bytes() == b"art"


def test_the_art_folder_is_the_fetch_scripts() -> None:
    assert copy_card_data.HERO_ART == ART_DIR
