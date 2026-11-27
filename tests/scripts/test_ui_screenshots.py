"""Tests for the UI screenshot script (no download: the runner is faked)."""

import importlib.util
import os
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "ui_screenshots.py"
_spec = importlib.util.spec_from_file_location("ui_screenshots", SCRIPT)
assert _spec is not None
assert _spec.loader is not None
ui_screenshots = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ui_screenshots)

VARIABLE = "PLAYWRIGHT_BROWSERS_PATH"


class FakeRun:
    """Stands in for ``run_command``; records the calls."""

    def __init__(self, code: int = 0) -> None:
        """Return ``code`` for every call."""
        self.code = code
        self.calls: list[tuple[list[str], dict[str, str]]] = []

    def __call__(self, args: list[str], env: dict[str, str]) -> int:
        """Record the call and return the exit code."""
        self.calls.append((args, env))
        return self.code


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Make a main checkout with a worktree the script runs from."""
    (tmp_path / ".git").mkdir()
    scripts = tmp_path / ".claude" / "worktrees" / "1" / "scripts"
    scripts.mkdir(parents=True)
    (scripts.parent / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
    monkeypatch.setattr(ui_screenshots, "SCRIPT_DIR", scripts)
    monkeypatch.delenv(VARIABLE, raising=False)
    return tmp_path


def test_checkout_root_skips_worktree_git_file(checkout: Path) -> None:
    assert ui_screenshots.checkout_root(ui_screenshots.SCRIPT_DIR) == checkout
    assert ui_screenshots.checkout_root(checkout) == checkout


def test_checkout_root_none_outside_a_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The temp folder may itself sit below a checkout: see only tmp_path.
    is_dir = Path.is_dir
    monkeypatch.setattr(
        Path, "is_dir", lambda path: path.is_relative_to(tmp_path) and is_dir(path)
    )
    folder = tmp_path / "a" / "b"
    folder.mkdir(parents=True)
    (tmp_path / "a" / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
    assert ui_screenshots.checkout_root(folder) is None


def test_browsers_path_prefers_environment(checkout: Path) -> None:
    chosen = checkout / "elsewhere"
    environ = {VARIABLE: str(chosen)}
    assert ui_screenshots.browsers_path(checkout, environ) == chosen


def test_browsers_path_in_main_checkout(checkout: Path) -> None:
    path = ui_screenshots.browsers_path(ui_screenshots.SCRIPT_DIR, {})
    assert path == checkout / ".tools" / "ms-playwright"


def test_outside_a_checkout_exits_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(VARIABLE, raising=False)
    monkeypatch.setattr(ui_screenshots, "checkout_root", lambda _start: None)
    run = FakeRun()
    assert ui_screenshots.main(["install"], run=run) == 2
    assert VARIABLE in capsys.readouterr().err
    assert run.calls == []


def test_install_runs_playwright_with_browsers_path(
    checkout: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = FakeRun()
    assert ui_screenshots.main(["install"], run=run) == 0
    [(args, env)] = run.calls
    assert args == [
        sys.executable,
        "-m",
        "playwright",
        "install",
        "chromium-headless-shell",
    ]
    browsers = str(checkout / ".tools" / "ms-playwright")
    assert env[VARIABLE] == browsers
    assert VARIABLE not in os.environ  # only the copy is changed
    assert browsers in capsys.readouterr().out


def test_install_force(checkout: Path) -> None:
    run = FakeRun()
    assert ui_screenshots.main(["install", "--force"], run=run) == 0
    [(args, _env)] = run.calls
    assert args[-2:] == ["chromium-headless-shell", "--force"]


def test_install_failure_reported(
    checkout: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert ui_screenshots.main(["install"], run=FakeRun(code=3)) == 3
    output = capsys.readouterr()
    assert output.err.count("\n") == 1
    assert "exit code 3" in output.err
    assert output.out == ""


def test_install_marks_a_new_tools_folder(checkout: Path) -> None:
    assert ui_screenshots.main(["install"], run=FakeRun()) == 0
    marker = checkout / ".tools" / ".gitignore"
    assert marker.read_text(encoding="utf-8") == "*\n"  # setup_pango accepts it


def test_install_leaves_a_used_tools_folder_alone(checkout: Path) -> None:
    (checkout / ".tools" / "theirs").mkdir(parents=True)
    assert ui_screenshots.main(["install"], run=FakeRun()) == 0
    assert not (checkout / ".tools" / ".gitignore").exists()


def test_install_elsewhere_writes_no_marker(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(VARIABLE, str(checkout / "other" / "browsers"))
    assert ui_screenshots.main(["install"], run=FakeRun()) == 0
    assert not (checkout / "other").exists()


def test_browser_installed(tmp_path: Path) -> None:
    assert not ui_screenshots.browser_installed(tmp_path / "missing")
    (tmp_path / "winldd-1").mkdir()
    assert not ui_screenshots.browser_installed(tmp_path)
    (tmp_path / "chromium_headless_shell-1234").mkdir()
    assert ui_screenshots.browser_installed(tmp_path)


def test_missing_browser_message_names_command(tmp_path: Path) -> None:
    message = ui_screenshots.missing_browser_message(tmp_path)
    assert str(tmp_path) in message
    assert "uv run python scripts/ui_screenshots.py install" in message


def test_install_empty_browsers_path_counts_as_unset(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(VARIABLE, "")
    run = FakeRun()
    assert ui_screenshots.main(["install"], run=run) == 0
    [(_args, env)] = run.calls
    assert env[VARIABLE] == str(checkout / ".tools" / "ms-playwright")
    assert (checkout / ".tools" / ".gitignore").is_file()
