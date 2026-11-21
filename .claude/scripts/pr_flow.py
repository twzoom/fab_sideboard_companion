"""Scripted PR flow for issue branches: `test` (local full suite) and `open` (push and create the PR).

Run from the main checkout: `uv run --no-project .claude/scripts/pr_flow.py <cmd> <issue number> ...`.
The worktree is `.claude/worktrees/<n>`; the branch is the single local `issue/<n>-*` branch.
Success prints one line and exits 0; failure prints one line naming the step and the tool's error, exit 1.

`test` (and `merge`, added later) can run past the Bash tool's 10-minute limit, so the orchestrator
runs them in the background.
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path
from typing import NoReturn, TextIO

RECORD = "fab-full-suite-ok"
MERGE_LABELS = ("merge:auto", "merge:manual")


class FlowError(Exception):
    """A step failed; the message names the step and the tool's error."""


def fail(step: str, detail: str) -> NoReturn:
    """Raise FlowError with the one-line message `<step> failed: <detail>`."""
    message = f"{step} failed: {detail}"
    raise FlowError(message)


def run(
    step: str,
    args: list[str],
    env: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> str:
    """Run `args` and return its stdout; raise FlowError naming `step` when it exits non-zero."""
    result = subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=None if env is None else {**os.environ, **env},
        cwd=cwd,
        check=False,
    )
    if result.returncode != 0:
        lines = (result.stdout or result.stderr or "").strip().splitlines()
        fail(step, lines[-1] if lines else f"exit {result.returncode}")
    return result.stdout


def project_root() -> Path:
    """Return the main checkout: `CLAUDE_PROJECT_DIR`, else the parent of the git common dir (works inside a worktree)."""
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env:
        return Path(env)
    common = run(
        "git rev-parse",
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
    ).strip()
    return Path(common).parent


def find_branch(root: Path, number: int) -> str:
    """Return the single local `issue/<number>-*` branch."""
    out = run(
        "find branch",
        [
            "git",
            "-C",
            str(root),
            "branch",
            "--list",
            f"issue/{number}-*",
            "--format=%(refname:short)",
        ],
    )
    branches = out.split()
    if len(branches) != 1:
        fail(
            "find branch",
            f"expected one issue/{number}-* branch, found {len(branches)}",
        )
    return branches[0]


def worktree(root: Path, number: int) -> Path:
    """Return the issue's worktree path."""
    path = root / ".claude" / "worktrees" / str(number)
    if not path.is_dir():
        fail("find worktree", f"{path} does not exist")
    return path


def require_clean(wt: Path) -> None:
    """Refuse a worktree with uncommitted changes."""
    if run("git status", ["git", "-C", str(wt), "status", "--porcelain"]).strip():
        fail("git status", f"worktree {wt} is dirty")


def record_path(wt: Path) -> Path:
    """Return the full-suite record file, inside the worktree's own git dir (never committed)."""
    git_dir = run(
        "git dir", ["git", "-C", str(wt), "rev-parse", "--absolute-git-dir"]
    ).strip()
    return Path(git_dir) / RECORD


def cmd_test(root: Path, number: int) -> str:
    """Run the full suite in the worktree and record the head SHA on success."""
    wt = worktree(root, number)
    require_clean(wt)
    record = record_path(wt)
    record.unlink(missing_ok=True)
    head = run(
        "git rev-parse HEAD", ["git", "-C", str(wt), "rev-parse", "HEAD"]
    ).strip()
    run(
        "full suite",
        ["uv", "run", "--directory", str(wt), "pytest", "-m", "slow or not slow", "-q"],
        env={"FAB_REQUIRE_CARD_DATA": "1"},
    )
    record.write_text(head, encoding="utf-8")
    return f"#{number}: full suite passed at {head[:8]}"


def issue_info(root: Path, number: int) -> tuple[str, list[str]]:
    """Return the issue's title and its merge labels."""
    out = run(
        "gh issue view",
        [
            "gh",
            "issue",
            "view",
            str(number),
            "--json",
            "title,labels",
            "--jq",
            '.title, (.labels[].name | select(startswith("merge:")))',
        ],
        cwd=root,
    )
    if not out.strip():
        fail("gh issue view", f"no title returned for issue #{number}")
    title, *labels = out.splitlines()
    return title, labels


def cmd_open(root: Path, number: int, body: str) -> str:
    """Push the branch, create the PR against main and copy the merge label to it."""
    wt = worktree(root, number)
    branch = find_branch(root, number)
    require_clean(wt)
    title, labels = issue_info(root, number)
    found = [label for label in labels if label in MERGE_LABELS]
    if len(found) != 1:
        fail(
            "merge label",
            f"issue #{number} needs exactly one of {', '.join(MERGE_LABELS)}",
        )
    run("git push", ["git", "-C", str(root), "push", "-u", "origin", branch])
    url = run(
        "gh pr list",
        [
            "gh",
            "pr",
            "list",
            "--head",
            branch,
            "--state",
            "open",
            "--json",
            "url",
            "--jq",
            ".[0].url // empty",
        ],
        cwd=root,
    ).strip()
    if not url:
        created = run(
            "gh pr create",
            [
                "gh",
                "pr",
                "create",
                "--base",
                "main",
                "--head",
                branch,
                "--title",
                f"#{number}: {title}",
                "--body-file",
                str(Path(body).resolve()),
            ],
            cwd=root,
        )
        url = created.strip().splitlines()[-1]
    run("gh pr edit", ["gh", "pr", "edit", url, "--add-label", found[0]], cwd=root)
    return url


def emit(stream: TextIO, text: str) -> None:
    """Write `text` and a newline as UTF-8 bytes (the Windows locale is cp1252)."""
    stream.buffer.write((text + "\n").encode("utf-8"))
    stream.buffer.flush()


def build_parser() -> argparse.ArgumentParser:
    """Build the command line parser."""
    parser = argparse.ArgumentParser(description="Scripted PR flow for issue branches.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    test = sub.add_parser(
        "test", help="run the full suite in the worktree and record the head SHA"
    )
    test.add_argument("number", type=int)
    open_ = sub.add_parser("open", help="push the branch, open the PR and label it")
    open_.add_argument("number", type=int)
    open_.add_argument("--body", required=True, help="file with the PR description")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the command; print one line and return the exit code."""
    args = build_parser().parse_args(argv)
    try:
        root = project_root()
        if args.cmd == "test":
            line = cmd_test(root, args.number)
        else:
            line = cmd_open(root, args.number, args.body)
    except FlowError as error:
        sys.stderr.write(f"{error}\n")
        return 1
    sys.stdout.write(f"{line}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
