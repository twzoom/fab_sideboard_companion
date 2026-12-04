"""Tests for the start, status and relabel commands of the scripted PR flow."""

from typing import TYPE_CHECKING

import pytest

from tests.hooks.test_pr_flow import HEAD, pr_flow
from tests.hooks.test_pr_flow_merge import Fake, pr_json

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

VERSION = "vault-2026-01-01-0123abcd"
BRANCH = "issue/7-a-thing"
SWAP = "--remove-label merge:auto --add-label merge:manual"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    cards = tmp_path / "data" / "cards"
    (cards / VERSION).mkdir(parents=True)
    (cards / VERSION / "card.csv").write_text("cards", encoding="utf-8")
    (cards / "VERSION").write_text(f"{VERSION}\n", encoding="utf-8")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def fake(root: Path, monkeypatch: pytest.MonkeyPatch) -> Fake:
    stub = Fake(root)
    stub.on("rev-parse HEAD", out=f"{HEAD}\n")
    monkeypatch.setattr(pr_flow.subprocess, "run", stub)
    return stub


@pytest.fixture
def run_cmd(capsys: pytest.CaptureFixture[str]) -> Callable[..., tuple[int, str]]:
    def _run(*argv: str) -> tuple[int, str]:
        code = pr_flow.main(list(argv))
        captured = capsys.readouterr()
        return code, (captured.out if code == 0 else captured.err).strip()

    return _run


def test_start_creates_worktree_copies_cards_and_syncs(
    root: Path, fake: Fake, run_cmd: Callable[..., tuple[int, str]]
) -> None:
    code, message = run_cmd("start", "7", "a-thing")
    assert code == 0
    assert message == (
        f"#7: worktree .claude/worktrees/7 on {BRANCH} at {HEAD[:8]}, "
        f"card data {VERSION}"
    )
    wt = root / ".claude" / "worktrees" / "7"
    steps = [call for call in fake.calls if "branch --list" not in call]
    assert steps[:3] == [
        f"git -C {root} fetch origin",
        f"git -C {root} worktree add {wt} -b {BRANCH} origin/main",
        f"uv --directory {wt} sync --all-extras",
    ]
    cards = wt / "data" / "cards"
    assert (cards / "VERSION").read_text(encoding="utf-8").strip() == VERSION
    assert (cards / VERSION / "card.csv").read_text(encoding="utf-8") == "cards"


def test_start_refuses_existing_worktree(
    root: Path, fake: Fake, run_cmd: Callable[..., tuple[int, str]]
) -> None:
    (root / ".claude" / "worktrees" / "7").mkdir(parents=True)
    code, message = run_cmd("start", "7", "a-thing")
    assert code == 1
    assert "already exists" in message
    assert fake.calls == []


def test_start_refuses_existing_branch(
    fake: Fake, run_cmd: Callable[..., tuple[int, str]]
) -> None:
    fake.on("branch --list issue/7-", out="issue/7-old\n")
    code, message = run_cmd("start", "7", "a-thing")
    assert code == 1
    assert "issue/7-old already exists" in message
    assert not fake.ran("fetch")
    assert not fake.ran("worktree add")


@pytest.mark.parametrize("missing", ["VERSION", VERSION])
def test_start_refuses_missing_card_data_before_creating_anything(
    root: Path,
    fake: Fake,
    run_cmd: Callable[..., tuple[int, str]],
    missing: str,
) -> None:
    path = root / "data" / "cards" / missing
    path.rename(path.with_name("moved"))
    code, message = run_cmd("start", "7", "a-thing")
    assert code == 1
    assert message.startswith("card data failed:")
    assert not fake.ran("fetch")
    assert not fake.ran("worktree add")
    assert not (root / ".claude" / "worktrees" / "7").exists()


@pytest.mark.parametrize("slug", ["A-thing", "a--thing", "-a", "a_b", "a/b", ""])
def test_start_rejects_bad_slug(
    fake: Fake, run_cmd: Callable[..., tuple[int, str]], slug: str
) -> None:
    code, message = run_cmd("start", "7", "--", slug)
    assert code == 1
    assert message.startswith("slug failed:")
    assert fake.calls == []


def test_start_sync_failure_names_step(
    root: Path, fake: Fake, run_cmd: Callable[..., tuple[int, str]]
) -> None:
    fake.on("sync --all-extras", rc=1, err="warning: x\nerror: no solution\n")
    code, message = run_cmd("start", "7", "a-thing")
    assert code == 1
    assert message == "uv sync failed: error: no solution"
    assert (root / ".claude" / "worktrees" / "7" / "data" / "cards").is_dir()
    assert not fake.ran("worktree remove")


def test_start_copy_failure_names_step(
    monkeypatch: pytest.MonkeyPatch,
    fake: Fake,
    run_cmd: Callable[..., tuple[int, str]],
) -> None:
    def copytree(*_args: object) -> None:
        message = "disk\nfull"
        raise OSError(message)

    monkeypatch.setattr(pr_flow.shutil, "copytree", copytree)
    code, message = run_cmd("start", "7", "a-thing")
    assert code == 1
    assert message == "copy card data failed: disk full"
    assert not fake.ran("sync")


IN_PROGRESS = (
    "gh issue edit 7 --remove-label status:backlog "
    "--add-label status:in-progress --remove-label status:in-review"
)


def test_start_sets_in_progress(
    fake: Fake, run_cmd: Callable[..., tuple[int, str]]
) -> None:
    assert run_cmd("start", "7", "a-thing")[0] == 0
    assert fake.calls.count(IN_PROGRESS) == 1


def test_start_only_warns_when_status_fails(
    fake: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.on("gh issue edit", rc=1, err="HTTP 502\n")
    assert pr_flow.main(["start", "7", "a-thing"]) == 0
    captured = capsys.readouterr()
    assert captured.out.startswith("#7: worktree")
    assert captured.err.strip() == (
        "#7: warning: status in-progress not set: gh issue edit failed: HTTP 502"
    )


def test_status_done_removes_every_status_label(
    fake: Fake, run_cmd: Callable[..., tuple[int, str]]
) -> None:
    assert run_cmd("status", "7", "done") == (0, "#7: status done")
    assert fake.calls == [
        (
            "gh issue edit 7 --remove-label status:backlog "
            "--remove-label status:in-progress --remove-label status:in-review"
        )
    ]


def test_status_failure_names_step(
    fake: Fake, run_cmd: Callable[..., tuple[int, str]]
) -> None:
    fake.on("gh issue edit", rc=1, err="HTTP 502\n")
    assert run_cmd("status", "7", "backlog") == (1, "gh issue edit failed: HTTP 502")


def test_relabel_issue_and_open_pr(
    fake: Fake, run_cmd: Callable[..., tuple[int, str]]
) -> None:
    fake.on("branch --list issue/7-", out=f"{BRANCH}\n")
    fake.on("gh pr list", out=pr_json("OPEN"))
    code, message = run_cmd("relabel", "7")
    assert code == 0
    assert message == "#7: issue and PR #12 relabeled merge:manual"
    assert f"gh issue edit 7 {SWAP}" in fake.calls
    assert f"gh pr edit 12 {SWAP}" in fake.calls


@pytest.mark.parametrize(
    ("branches", "prs"),
    [("", "[]"), (f"{BRANCH}\n", "[]"), (f"{BRANCH}\n", pr_json("CLOSED"))],
)
def test_relabel_without_pr(
    fake: Fake,
    run_cmd: Callable[..., tuple[int, str]],
    branches: str,
    prs: str,
) -> None:
    fake.on("branch --list issue/7-", out=branches)
    fake.on("gh pr list", out=prs)
    code, message = run_cmd("relabel", "7")
    assert code == 0
    assert message == "#7: issue relabeled merge:manual; no open PR"
    assert f"gh issue edit 7 {SWAP}" in fake.calls
    assert not fake.ran("gh pr edit")


@pytest.mark.parametrize("step", ["gh issue edit", "gh pr edit"])
def test_relabel_gh_failure_names_step(
    fake: Fake, run_cmd: Callable[..., tuple[int, str]], step: str
) -> None:
    fake.on("branch --list issue/7-", out=f"{BRANCH}\n")
    fake.on("gh pr list", out=pr_json("OPEN"))
    fake.on(step, rc=1, err="HTTP 502\n")
    code, message = run_cmd("relabel", "7")
    assert code == 1
    assert message == f"{step} failed: HTTP 502"
