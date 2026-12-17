"""Tests for the update script's pure helpers (uv is never run)."""

import importlib.util
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pytest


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


class _Run:
    """A stand-in for subprocess.run that answers the uv queries and records calls."""

    def __init__(self, managed: str, host: str = "C:/host/python.exe") -> None:
        self.managed = managed
        self.host = host
        self.calls: list[list[str]] = []

    def __call__(self, command: list[str], **_: object) -> object:
        self.calls.append(command)
        out = {"dir": self.managed, "find": self.host}.get(command[2], "")
        code = 1 if command[2] == "find" and not self.host else 0
        return subprocess.CompletedProcess(command, code, stdout=out)


def test_relaunch_when_running_inside_uv_python(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(update.RELAUNCHED, raising=False)
    monkeypatch.setattr(update.sys, "base_prefix", str(Path.cwd() / "uvpy" / "3.15"))
    run = _Run(str(Path.cwd() / "uvpy"))
    monkeypatch.setattr(update.subprocess, "run", run)
    assert update.relaunch_outside_uv_python(["--skip-self"]) == 0
    command = run.calls[-1]
    flags = ["uv", "run", "--no-project", "--no-sync", "--python", "C:/host/python.exe"]
    assert command[:6] == flags
    assert command[6] == str(SCRIPT.resolve())
    assert command[7:] == ["--skip-self"]


def test_no_relaunch_outside_uv_python_or_when_already_relaunched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(update.RELAUNCHED, raising=False)
    monkeypatch.setattr(update.sys, "base_prefix", str(Path.cwd() / "elsewhere"))
    monkeypatch.setattr(update.subprocess, "run", _Run(str(Path.cwd() / "uvpy")))
    assert update.relaunch_outside_uv_python([]) is None
    monkeypatch.setattr(update.sys, "base_prefix", str(Path.cwd() / "uvpy" / "3.15"))
    monkeypatch.setenv(update.RELAUNCHED, "1")
    assert update.relaunch_outside_uv_python([]) is None


def test_relaunch_fails_without_a_python_outside_uv(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(update.RELAUNCHED, raising=False)
    monkeypatch.setattr(update.sys, "base_prefix", str(Path.cwd() / "uvpy" / "3.15"))
    monkeypatch.setattr(update.subprocess, "run", _Run(str(Path.cwd() / "uvpy"), ""))
    assert update.relaunch_outside_uv_python([]) == 1


def test_recipe_starts_the_script_outside_the_venv() -> None:
    # A parent in .venv stays alive during the re-run and blocks recreating it.
    justfile = (SCRIPT.parents[1] / "justfile").read_text(encoding="utf-8")
    recipe = justfile.split("\nupdate *args:", 1)[1].split("\n\n", 1)[0]
    assert "uv run --no-project --no-managed-python " in recipe


def test_no_update_deps_recipe_left() -> None:
    root = SCRIPT.parents[1]
    for name in ["justfile", "docs/README.md", "scripts/update.py"]:
        assert "update-deps" not in (root / name).read_text(encoding="utf-8"), name


def test_requires_python_floor() -> None:
    assert update.requires_python_floor('requires-python = ">=3.15.2"\n') == "3.15.2"
    assert update.requires_python_floor('name = "p"\n') is None


def test_set_workflow_python_rewrites_every_job() -> None:
    text = 'UV_PYTHON: "3.15.2"\n  UV_PYTHON: 3.15.2\nUV_PYTHON_PREFERENCE: x\n'
    assert update.set_workflow_python(text, "3.15.3") == (
        'UV_PYTHON: "3.15.3"\n  UV_PYTHON: 3.15.3\nUV_PYTHON_PREFERENCE: x\n'
    )


def test_workflow_python_matches_requires_python() -> None:
    root = SCRIPT.parents[1]
    floor = update.requires_python_floor(
        (root / "pyproject.toml").read_text(encoding="utf-8")
    )
    found = []
    for path in (root / ".github" / "workflows").glob("*.yml"):
        text = path.read_text(encoding="utf-8")
        assert update.set_workflow_python(text, floor) == text, path.name
        found += update.UV_PYTHON.findall(text)
    assert found


def test_sync_workflow_python_keeps_line_endings(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text('requires-python = ">=3.15.3"\n')
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_bytes(b'UV_PYTHON: "3.15.2"\n')
    assert update.sync_workflow_python(tmp_path) == ["ci.yml"]
    assert (workflows / "ci.yml").read_bytes() == b'UV_PYTHON: "3.15.3"\n'
    assert update.sync_workflow_python(tmp_path) == []
