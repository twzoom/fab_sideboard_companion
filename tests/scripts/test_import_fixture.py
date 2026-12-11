"""Tests for the fixture import behind the web app."""

import importlib.util
from pathlib import Path

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.store.throwaway_db import DB_NAME, PREFIX

SCRIPT = Path(__file__).parents[2] / "scripts" / "import_fixture.py"
_spec = importlib.util.spec_from_file_location("import_fixture", SCRIPT)
assert _spec is not None
assert _spec.loader is not None
import_fixture = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(import_fixture)


@pytest.fixture
def temp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(import_fixture.tempfile, "gettempdir", lambda: str(tmp_path))
    return tmp_path


def database(folder: Path, name: str = DB_NAME) -> Path:
    folder.mkdir(parents=True)
    path = folder / name
    path.touch()
    return path


def test_only_a_throwaway_database_is_accepted(temp: Path) -> None:
    accepts = import_fixture.is_test_database
    assert accepts(database(temp / f"{PREFIX}abc"))
    assert not accepts(database(temp / "library"))
    assert not accepts(database(temp / "deeper" / f"{PREFIX}abc"))
    assert not accepts(database(temp / f"{PREFIX}other", "other.sqlite"))
    assert not accepts(temp / f"{PREFIX}missing" / DB_NAME)
    assert not accepts(temp / f"{PREFIX}abc" / ".." / "library" / DB_NAME)


def test_another_database_is_refused(
    temp: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[object] = []
    monkeypatch.setattr(import_fixture, "import_deck", calls.append)
    path = database(temp / "library")
    assert import_fixture.main(["--db", str(path), "--text", "deck1.txt"]) == 2
    assert "not a test database" in capsys.readouterr().err
    assert calls == []


def test_a_failed_import_is_one_line(
    temp: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fails(*_args: object) -> str:
        msg = "no hero"
        raise ValueError(msg)

    monkeypatch.setenv(import_fixture.DB_ENV_VAR, "undone after the test")
    monkeypatch.setattr(services.core._chosen, "options", None)
    monkeypatch.setattr(import_fixture, "import_deck", fails)
    path = database(temp / f"{PREFIX}abc")
    assert import_fixture.main(["--db", str(path)]) == 1
    assert capsys.readouterr().err == "import_fixture: ValueError: no hero\n"
