"""Tests for the web app script: npm and the API are never started (both faked)."""

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "web.py"
_spec = importlib.util.spec_from_file_location("web_script", SCRIPT)
assert _spec is not None
assert _spec.loader is not None
web_script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(web_script)

INSTALL = ["npm", "ci", "--no-audit", "--no-fund"]


class FakeRun:
    """Stands in for ``subprocess.run``; records the commands."""

    def __init__(self) -> None:
        """Succeed until ``fail`` names a word of the command."""
        self.calls: list[list[str]] = []
        self.fail = ""

    def __call__(
        self, command: list[str], *, check: bool, cwd: Path | None = None
    ) -> SimpleNamespace:
        """Record the command; fail if it holds ``fail``."""
        self.calls.append(command)
        return SimpleNamespace(returncode=3 if self.fail in command else 0)


@pytest.fixture
def runs(monkeypatch: pytest.MonkeyPatch) -> FakeRun:
    fake = FakeRun()
    monkeypatch.setattr(web_script.subprocess, "run", fake)
    monkeypatch.setattr(web_script.shutil, "which", lambda name: name)
    return fake


@pytest.fixture
def web(tmp_path: Path) -> Path:
    (tmp_path / "package-lock.json").write_bytes(b"{\n}\n")
    return tmp_path


def test_packages_are_installed_once_per_lockfile(runs: FakeRun, web: Path) -> None:
    assert web_script.main(["install"], web) == 0
    assert web_script.main(["install"], web) == 0
    # A Windows checkout's line endings are no change.
    (web / "package-lock.json").write_bytes(b"{\r\n}\r\n")
    assert web_script.main(["install"], web) == 0
    assert runs.calls == [INSTALL]
    (web / "package-lock.json").write_bytes(b'{"a": 1}\n')
    assert web_script.main(["install"], web) == 0
    assert runs.calls == [INSTALL, INSTALL]


def test_a_failed_install_is_tried_again(
    runs: FakeRun, web: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runs.fail = "ci"
    assert web_script.main(["install"], web) == 1
    assert "npm ci" in capsys.readouterr().err
    runs.fail = ""
    assert web_script.main(["install"], web) == 0
    assert runs.calls == [INSTALL, INSTALL]


@pytest.mark.parametrize("command", ["build", "check", "format"])
def test_npm_scripts(runs: FakeRun, web: Path, command: str) -> None:
    assert web_script.main([command], web) == 0
    assert runs.calls[1:] == [["npm", "run", command]]


def test_run_builds_then_serves(runs: FakeRun, web: Path) -> None:
    assert web_script.main(["run", "--port", "8123", "--test-db"], web) == 0
    api = [sys.executable, "-m", "fab_sideboard_companion.api"]
    assert runs.calls[1:] == [
        ["npm", "run", "build"],
        [*api, "--port", "8123", "--test-db"],
    ]


def test_a_failed_build_serves_nothing(runs: FakeRun, web: Path) -> None:
    runs.fail = "build"
    assert web_script.main(["run"], web) == 1
    assert runs.calls[-1] == ["npm", "run", "build"]


def test_run_returns_the_exit_code_of_the_api(runs: FakeRun, web: Path) -> None:
    runs.fail = "--nope"
    assert web_script.main(["run", "--nope"], web) == 3


def test_client_writes_the_document_first(runs: FakeRun, web: Path) -> None:
    assert web_script.main(["client"], web) == 0
    _install, document, generate = runs.calls
    assert document[-1] == str(web / "openapi.json")
    assert generate == ["npm", "run", "client"]


def test_dev_stops_the_api(
    runs: FakeRun, web: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[object] = []

    def popen(command: list[str]) -> SimpleNamespace:
        events.append(command[2:])
        return SimpleNamespace(
            terminate=lambda: events.append("terminate"),
            wait=lambda: events.append("wait"),
        )

    monkeypatch.setattr(web_script.subprocess, "Popen", popen)
    runs.fail = "dev"
    assert web_script.main(["dev", "--test-db"], web) == 1
    assert events == [["fab_sideboard_companion.api", "--test-db"], "terminate", "wait"]


def test_missing_npm_is_one_line(
    runs: FakeRun,
    web: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(web_script.shutil, "which", lambda _name: None)
    assert web_script.main(["build"], web) == 1
    assert capsys.readouterr().err.startswith("web: npm is not installed")


def test_other_commands_take_no_arguments(runs: FakeRun, web: Path) -> None:
    with pytest.raises(SystemExit):
        web_script.main(["build", "--test-db"], web)
    assert runs.calls == []


def test_wheel_builds_the_app_then_a_wheel_with_a_temporary_copy(
    runs: FakeRun, web: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (web / "dist").mkdir()
    (web / "dist" / "index.html").write_text("<title>App</title>", encoding="utf-8")
    bundle = tmp_path / "bundle"
    seen: list[bool] = []

    def build(command: list[str], **kwargs: object) -> SimpleNamespace:
        seen.append((bundle / "index.html").is_file())
        return runs(command, check=False)

    monkeypatch.setattr(web_script.subprocess, "run", build)
    web_script.wheel(web, bundle)
    assert seen[-1] is True
    assert not bundle.exists()
    assert runs.calls[-1] == ["uv", "build", "--wheel"]


def test_a_failed_wheel_build_is_an_error_and_leaves_no_copy(
    runs: FakeRun, web: Path, tmp_path: Path
) -> None:
    (web / "dist").mkdir()
    (web / "dist" / "index.html").write_text("x", encoding="utf-8")
    bundle = tmp_path / "bundle"
    runs.fail = "--wheel"
    with pytest.raises(web_script.WebError, match="uv build failed"):
        web_script.wheel(web, bundle)
    assert not bundle.exists()
