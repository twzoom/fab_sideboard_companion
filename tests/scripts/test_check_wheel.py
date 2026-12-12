"""Tests for the wheel content check and, when the web app is built, a real wheel."""

import importlib.util
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
_spec = importlib.util.spec_from_file_location(
    "check_wheel", ROOT / "scripts" / "check_wheel.py"
)
assert _spec is not None
assert _spec.loader is not None
check_wheel = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_wheel)

BUNDLE = ROOT / "src" / "fab_sideboard_companion" / "api" / "webapp"


def _wheel(path: Path, leave_out: str = "") -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name in check_wheel.REQUIRED:
            if name != leave_out:
                archive.writestr(check_wheel.PACKAGE + name, "x")
        archive.writestr(check_wheel.PACKAGE + "api/webapp/assets/app.js", "x")
        archive.writestr("x.dist-info/entry_points.txt", check_wheel.ENTRY)
    return path


def test_a_complete_wheel_passes(tmp_path: Path) -> None:
    assert check_wheel.missing(_wheel(tmp_path / "a.whl")) == []
    assert check_wheel.main([str(tmp_path / "a.whl")]) == 0


@pytest.mark.parametrize("name", check_wheel.REQUIRED)
def test_a_missing_file_is_named(tmp_path: Path, name: str) -> None:
    assert check_wheel.missing(_wheel(tmp_path / "a.whl", name)) == [name]


def test_a_wheel_without_the_command_fails(tmp_path: Path) -> None:
    path = tmp_path / "a.whl"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("x.dist-info/entry_points.txt", "")
    assert any("entry point" in line for line in check_wheel.missing(path))
    assert check_wheel.main([str(path)]) == 1


def test_the_arguments_are_one_wheel() -> None:
    assert check_wheel.main([]) == 2


@pytest.mark.slow
def test_the_built_wheel_is_complete(tmp_path: Path) -> None:
    """Build a real wheel around the built web app; skip when it isn't built."""
    dist = ROOT / "web" / "dist"
    if not (dist / "index.html").is_file():
        pytest.skip("the web app is not built (just build-web)")
    uv = shutil.which("uv")
    assert uv is not None
    shutil.rmtree(BUNDLE, ignore_errors=True)
    shutil.copytree(dist, BUNDLE)
    try:
        subprocess.run(
            [uv, "build", "--wheel", "--out-dir", str(tmp_path)], cwd=ROOT, check=True
        )
    finally:
        shutil.rmtree(BUNDLE, ignore_errors=True)
    (wheel,) = tmp_path.glob("*.whl")
    assert check_wheel.missing(wheel) == []
