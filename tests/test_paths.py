"""Tests for where the app keeps its files."""

from typing import TYPE_CHECKING

from fab_sideboard_companion import paths

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def _checkout(root: Path) -> Path:
    package = root / "src" / "fab_sideboard_companion"
    package.mkdir(parents=True)
    (root / "pyproject.toml").write_text("", encoding="utf-8")
    return package


def test_checkout_detection_finds_the_repository(tmp_path: Path) -> None:
    package = _checkout(tmp_path / "repo")
    assert paths.checkout_root(package) == tmp_path / "repo"


def test_checkout_detection_ignores_a_stray_pyproject_above_site_packages(
    tmp_path: Path,
) -> None:
    package = tmp_path / "venv" / "lib" / "site-packages" / "fab_sideboard_companion"
    package.mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text("", encoding="utf-8")
    assert paths.checkout_root(package) is None


def test_data_dir_in_a_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(paths.HOME_VARIABLE)
    package = _checkout(tmp_path / "repo")
    assert paths.data_dir(package) == tmp_path / "repo" / "data"
    assert paths.tools_dir(package) == tmp_path / "repo" / ".tools"


def test_data_dir_installed_is_the_user_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(paths.HOME_VARIABLE)
    monkeypatch.setattr(paths, "user_data_dir", lambda *_a, **_k: str(tmp_path / "u"))
    package = tmp_path / "site-packages" / "fab_sideboard_companion"
    package.mkdir(parents=True)
    assert paths.data_dir(package) == tmp_path / "u"
    assert paths.tools_dir(package) == tmp_path / "u" / ".tools"


def test_data_dir_home_variable_wins(tmp_path: Path) -> None:
    package = _checkout(tmp_path / "repo")
    home = tmp_path / "isolated-home"
    assert paths.data_dir(package) == home / "data"
    assert paths.tools_dir(package) == home / ".tools"
