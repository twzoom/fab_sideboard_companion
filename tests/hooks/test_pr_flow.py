"""Tests for the scripted PR flow (git, gh and uv are stubbed)."""

import importlib.util
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable

SCRIPT = Path(__file__).parents[2] / ".claude" / "scripts" / "pr_flow.py"
_spec = importlib.util.spec_from_file_location("pr_flow", SCRIPT)
assert _spec is not None
assert _spec.loader is not None
pr_flow = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pr_flow)

HEAD = "abc12345" * 5
PR_URL = "https://github.com/example/repo/pull/7"


class Stub:
    """Fake subprocess.run: records calls, answers by command."""

    def __init__(
        self,
        root: Path,
        *,
        dirty: bool = False,
        labels: str = "merge:auto",
        suite_rc: int = 0,
    ) -> None:
        """Set what the stubbed tools report."""
        self.root = root
        self.dirty = dirty
        self.labels = labels
        self.suite_rc = suite_rc
        self.calls: list[list[str]] = []
        self.envs: list[dict[str, str] | None] = []

    def __call__(
        self, args: list[str], env: dict[str, str] | None = None, **_: object
    ) -> subprocess.CompletedProcess[str]:
        """Record the call and answer it."""
        self.calls.append(args)
        self.envs.append(env)
        out, rc, err = "", 0, ""
        if args[0] == "git" and "status" in args:
            out = " M file.py\n" if self.dirty else ""
        elif args[0] == "git" and "--absolute-git-dir" in args:
            out = f"{self.root / 'gitdir'}\n"
        elif args[0] == "git" and args[-1] == "HEAD":
            out = f"{HEAD}\n"
        elif args[0] == "git" and "branch" in args:
            out = "issue/7-thing\n"
        elif args[:3] == ["gh", "issue", "view"]:
            out = "FEATURE: A thing\n" + self.labels
        elif args[:3] == ["gh", "pr", "create"]:
            out = PR_URL + "\n"
        elif "pytest" in args:
            rc, err = self.suite_rc, "1 failed" if self.suite_rc else ""
        return subprocess.CompletedProcess(args, rc, out, err)


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / ".claude" / "worktrees" / "7").mkdir(parents=True)
    (tmp_path / "gitdir").mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def install(monkeypatch: pytest.MonkeyPatch, root: Path) -> Callable[..., Stub]:
    def _install(
        *, dirty: bool = False, labels: str = "merge:auto", suite_rc: int = 0
    ) -> Stub:
        """Patch subprocess.run with a stub."""
        stub = Stub(root, dirty=dirty, labels=labels, suite_rc=suite_rc)
        monkeypatch.setattr(pr_flow.subprocess, "run", stub)
        return stub

    return _install


def test_test_records_head_on_pass(root: Path, install: Callable[..., Stub]) -> None:
    stub = install()
    assert pr_flow.main(["test", "7"]) == 0
    assert (root / "gitdir" / "fab-full-suite-ok").read_text(encoding="utf-8") == HEAD
    suite = next(i for i, c in enumerate(stub.calls) if "pytest" in c)
    env = stub.envs[suite]
    assert env is not None
    assert env["FAB_REQUIRE_CARD_DATA"] == "1"


def test_test_no_record_on_fail(
    root: Path, install: Callable[..., Stub], capsys: pytest.CaptureFixture[str]
) -> None:
    record = root / "gitdir" / "fab-full-suite-ok"
    record.write_text("old", encoding="utf-8")
    install(suite_rc=1)
    assert pr_flow.main(["test", "7"]) == 1
    assert not record.exists()
    assert "full suite failed: 1 failed" in capsys.readouterr().err


def test_test_refuses_dirty_worktree(root: Path, install: Callable[..., Stub]) -> None:
    stub = install(dirty=True)
    assert pr_flow.main(["test", "7"]) == 1
    assert not any("pytest" in c for c in stub.calls)
    assert not (root / "gitdir" / "fab-full-suite-ok").exists()


def test_open_pushes_and_labels(
    install: Callable[..., Stub], capsys: pytest.CaptureFixture[str]
) -> None:
    stub = install()
    assert pr_flow.main(["open", "7", "--body", "body.md"]) == 0
    assert capsys.readouterr().out.strip() == PR_URL
    push = next(c for c in stub.calls if "push" in c)
    assert push[-3:] == ["-u", "origin", "issue/7-thing"]
    create = next(c for c in stub.calls if c[:3] == ["gh", "pr", "create"])
    assert create[create.index("--title") + 1] == "#7: FEATURE: A thing"
    assert create[create.index("--base") + 1] == "main"
    assert create[create.index("--body-file") + 1] == "body.md"
    assert stub.calls[-1] == ["gh", "pr", "edit", PR_URL, "--add-label", "merge:auto"]


@pytest.mark.parametrize("labels", ["", "merge:auto\nmerge:manual"])
def test_open_requires_one_merge_label(
    install: Callable[..., Stub], labels: str
) -> None:
    stub = install(labels=labels)
    assert pr_flow.main(["open", "7", "--body", "body.md"]) == 1
    assert not any("push" in c for c in stub.calls)


def test_open_refuses_dirty_worktree(install: Callable[..., Stub]) -> None:
    stub = install(dirty=True)
    assert pr_flow.main(["open", "7", "--body", "body.md"]) == 1
    assert not any("push" in c for c in stub.calls)
