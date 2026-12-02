"""Tests for the update script's pure helpers (uv is never run)."""

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).parents[2] / "scripts" / "update.py"
_spec = importlib.util.spec_from_file_location("update", SCRIPT)
assert _spec is not None
assert _spec.loader is not None
update = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(update)

LISTING = """\
cpython-3.15.2-windows-x86_64-none
cpython-3.16.0a1-windows-x86_64-none
cpython-3.15.12+freethreaded-windows-x86_64-none
cpython-3.14.7-windows-x86_64-none
"""


def test_newest_cpython_skips_prereleases_and_free_threaded() -> None:
    assert update.newest_cpython(LISTING) == (3, 15, 2)


def test_newest_cpython_compares_numbers_not_text() -> None:
    assert update.newest_cpython("cpython-3.9.9-x\ncpython-3.15.12-x\n") == (3, 15, 12)


def test_newest_cpython_none_without_stable_versions() -> None:
    assert update.newest_cpython("cpython-3.16.0a1-x\n") is None


def test_bump_requires_python_keeps_patch_precision() -> None:
    text = 'requires-python = ">=3.15.2"\ntarget = "py315"\n'
    assert update.bump_requires_python(text, "3.15.3") == (
        'requires-python = ">=3.15.3"\ntarget = "py315"\n'
    )


LOCKED = {"httpx": "0.30.0", "ruff": "0.18.0", "idna": "3.11"}


def test_raised_sets_floor_and_keeps_extras_and_marker() -> None:
    assert update.raised("httpx>=0.29", LOCKED) == "httpx>=0.30.0"
    assert update.raised("ruff[x] >= 0.1 ; os_name=='nt'", LOCKED) == (
        "ruff[x]>=0.18.0 ; os_name=='nt'"
    )


def test_raised_leaves_pins_ranges_and_unlocked_names() -> None:
    for spec in ["httpx==0.29.0", "idna>=3,<4", "fab-sideboard-companion[pdf]", "z>=1"]:
        assert update.raised(spec, LOCKED) == spec


def test_locked_versions_normalizes_and_drops_ambiguous_names() -> None:
    lock = {
        "package": [
            {"name": "Typing_Extensions", "version": "4.0"},
            {"name": "numpy", "version": "1"},
            {"name": "numpy", "version": "2"},
        ]
    }
    assert update.locked_versions(lock) == {"typing-extensions": "4.0"}


def test_raise_floors_edits_text_in_place(tmp_path: Path) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(
        '[project]\nname = "p"\ndependencies = [\n    "httpx>=0.20",  # keep\n'
        '    "idna==3.0",\n]\n[dependency-groups]\ndev = ["ruff>=0.1"]\n',
        encoding="utf-8",
    )
    lock = tmp_path / "uv.lock"
    lock.write_text(
        '[[package]]\nname = "httpx"\nversion = "0.30.0"\n'
        '[[package]]\nname = "ruff"\nversion = "0.18.0"\n',
        encoding="utf-8",
    )
    changes = update.raise_floors(pyproject, lock)
    assert changes == ["httpx>=0.20 -> httpx>=0.30.0", "ruff>=0.1 -> ruff>=0.18.0"]
    assert pyproject.read_text(encoding="utf-8") == (
        '[project]\nname = "p"\ndependencies = [\n    "httpx>=0.30.0",  # keep\n'
        '    "idna==3.0",\n]\n[dependency-groups]\ndev = ["ruff>=0.18.0"]\n'
    )
