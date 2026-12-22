"""The project's side of the issue workflow; the workflow itself is the `py-flow` plugin."""

import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).parents[1]
WORKFLOW = ROOT / ".agents"
CLAUDE = ROOT / ".claude"
PACKAGE = "src/fab_sideboard_companion"
# A Markdown file as a text names it, brace and path forms included.
MARKDOWN_NAME = re.compile(r"[\w./{},-]*[\w}]\.md\b")
# Gitignored folders: what they hold exists on one machine only.
LOCAL_ONLY = (
    ".agents/plans/",
    ".agents/mockups/",
    ".claude/plans/",
    ".claude/mockups/",
)
# The sections of `workflow.md` the plugin's skills and reviewer read by name.
SECTIONS = {
    "Spec",
    "Plan review",
    "Code review",
    "Reviewer",
    "Worktree",
    "Privacy",
    "Issues",
    "Agent check",
    "Stacked PR",
    "Review checks",
}


def test_settings_use_the_plugin() -> None:
    settings = json.loads((CLAUDE / "settings.json").read_text(encoding="utf-8"))

    # The plugin ships the hooks; its registration and the status line are the user's.
    forbidden = {"hooks", "statusLine", "enabledPlugins", "extraKnownMarketplaces"}
    assert not forbidden & settings.keys()
    assert {"Bash(pr-flow *)", "Bash(py-check *)"} <= set(
        settings["permissions"]["allow"]
    )


def test_workflow_toml_names_paths_that_exist() -> None:
    """A renamed folder or script must be renamed in the settings too."""
    config = tomllib.loads((WORKFLOW / "workflow.toml").read_text(encoding="utf-8"))
    visible = config["visible"]
    check_tests = config["check"]["tests"]
    app = [
        word.removeprefix("{worktree}/")
        for word in visible["app"]
        if "{worktree}" in word
    ]
    setup = [
        word
        for command in config["worktree"]["setup"]
        for word in command
        if "/" in word
    ]
    named = [
        *visible["paths"],
        visible["screenshots"],
        *app,
        *setup,
        *check_tests,
        *(test for tests in check_tests.values() for test in tests),
    ]

    assert [path for path in named if not (ROOT / path).exists()] == []
    assert f"{PACKAGE}/domain/icons.py" in visible["paths"]


def test_workflow_toml_keeps_the_values_the_project_relies_on() -> None:
    config = tomllib.loads((WORKFLOW / "workflow.toml").read_text(encoding="utf-8"))

    assert (
        (WORKFLOW / "workflow.toml")
        .read_text(encoding="utf-8")
        .startswith("# py-flow version: 0.31.0\n")
    )
    # The app of the agent checks never opens the user's database or a copy.
    app = config["visible"]["app"]
    assert app[-1] == "--test-db"
    assert "--review-db" not in app
    # The review app (the owner's) differs from it only in that flag.
    assert config["visible"]["review_app"] == [*app[:-1], "--review-db"]
    # Shipping runs downloaded-data tests locally because CI has no card data.
    assert config["test"]["local_only"] == ["-m", "local_only"]
    assert config["test"]["env"] == {"FAB_REQUIRE_CARD_DATA": "1"}
    assert config["default_merge"] == "auto"
    assert config["check"]["tests"][f"{PACKAGE}/domain/icon_art/"] == [
        "tests/domain/test_icons.py"
    ]
    # `pr-flow test` and `py-check` run the web app's checks too.
    (web,) = config["check"]["commands"]
    assert web == {
        "name": "web",
        "paths": ["web/"],
        "command": ["npm", "--prefix", "web", "run", "check"],
    }
    setup = config["worktree"]["setup"]
    assert ["uv", "run", "--no-project", "scripts/web.py", "install"] in setup
    assert any("scripts/copy_card_data.py" in command for command in setup)


def test_agent_instructions_never_use_the_review_app() -> None:
    """The review app may show the owner's data: agents start a test database."""
    workflow = (WORKFLOW / "workflow.md").read_text(encoding="utf-8")
    agent_check = workflow.split("## Agent check")[1].split("\n## ")[0]
    ui_check = (ROOT / "docs" / "ui_check.md").read_text(encoding="utf-8")
    lines = [*agent_check.splitlines(), *ui_check.splitlines()]
    mentions = [line for line in lines if "pr-flow review" in line]
    assert mentions
    assert all("never" in line or "owner's" in line for line in mentions)


def test_workflow_md_has_the_sections_the_plugin_reads() -> None:
    text = (WORKFLOW / "workflow.md").read_text(encoding="utf-8")

    assert set(re.findall(r"^## (.+?)\s*$", text, flags=re.MULTILINE)) >= SECTIONS
    assert len(text.splitlines()) < 75


def test_docstrings_follow_the_google_convention() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    lint = config["tool"]["ruff"]["lint"]

    assert lint["pydocstyle"]["convention"] == "google"
    assert {"D400", "D401", "D404"} <= set(lint["extend-select"])
    # An `Args` section is complete or absent.
    assert "D417" not in lint["ignore"]


def project_files() -> list[Path]:
    """Return the project's own files, found without git (no plans or worktrees)."""
    folders = ("docs", "src", "tests", "scripts", ".github")
    found = [p for name in folders for p in (ROOT / name).rglob("*")]
    found += [p for p in ROOT.iterdir() if p.is_file()]
    found += [WORKFLOW / "workflow.md", WORKFLOW / "workflow.toml"]
    return [p for p in found if p.is_file() and "__pycache__" not in p.parts]


def test_markdown_stays_short() -> None:
    # The two format references may be long; the spec, README and license text are
    # out of scope.
    excepted = {
        "docs/card_data.md",
        "docs/fabrary.md",
        "docs/spec.md",
        "docs/README.md",
    }
    long_files, long_lines, agent_files = [], [], []
    for path in project_files():
        name = path.relative_to(ROOT).as_posix()
        if path.suffix != ".md" or path.name == "ATTRIBUTION.md":
            continue
        if path.name in {"AGENTS.md", "CLAUDE.md"}:
            agent_files.append(name)
        if name in excepted:
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        if len(lines) > 75:
            long_files.append(name)
        fenced = False
        for number, line in enumerate(lines, 1):
            fenced ^= line.lstrip().startswith("```")
            free = fenced or line.startswith("|") or "://" in line
            if len(line) > 120 and not free:
                long_lines.append(f"{name}:{number}")

    assert (long_files, long_lines) == ([], [])
    # No subsystem instruction files; CLAUDE.md imports AGENTS.md exactly once.
    assert sorted(agent_files) == ["AGENTS.md", "CLAUDE.md"]
    claude = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert claude.splitlines().count("@AGENTS.md") == 1


def test_named_markdown_files_exist() -> None:
    files = project_files()
    basenames = {p.name for p in files if p.suffix == ".md"}
    kinds = {".md", ".py", ".toml", ".yml", ".mako"}
    missing = []
    for path in files:
        if path.suffix not in kinds and path.name != ".gitignore":
            continue
        for name in MARKDOWN_NAME.findall(path.read_text(encoding="utf-8")):
            if name.startswith(LOCAL_ONLY):
                continue
            if "/" in name:
                bases = (ROOT, ROOT / PACKAGE, path.parent)
                exists = any((base / name).is_file() for base in bases)
            else:
                exists = name in basenames
            if not exists or "{" in name:
                missing.append(f"{path.relative_to(ROOT).as_posix()}: {name}")

    assert missing == []


def test_ci_and_hooks_cover_project_checks() -> None:
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    hooks = tomllib.loads((ROOT / "prek.toml").read_text(encoding="utf-8"))
    ids = {hook["id"] for repo in hooks["repos"] for hook in repo["hooks"]}
    assert {"pyrefly", "unref"}.isdisjoint(ids)
    for command in ("prek run --all-files", "pyrefly check", "unref"):
        assert f"run: uv run {command}" in ci
    assert 'FAB_REQUIRE_CARD_DATA: "1"' in ci
    run = 'pytest -n auto --cov --cov-report= --cov-fail-under=0 -m "not local_only"'
    assert run in ci
    assert "uv run coverage report" in ci


def test_ci_shards_cover_the_whole_suite() -> None:
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    matrix = ci.split("\n  tests:\n")[1].split("\n    steps:\n")[0]
    *named, rest = re.findall(r"^ +paths: (.+)$", matrix, flags=re.MULTILINE)
    paths = [path for shard in named for path in shard.split()]

    assert rest.split() == [f"--ignore={path}" for path in paths]
    assert len(set(paths)) == len(paths)
    assert all((ROOT / path).is_dir() for path in paths)


def test_workflows_are_safe_for_fork_pull_requests() -> None:
    """A fork's pull request never runs with write access or secrets, or auto-merges.

    The owner also sets "Approval for running fork pull request workflows" to "Require
    approval for all external contributors" in the repository settings (`docs/README.md`).
    """
    workflows = sorted((ROOT / ".github/workflows").glob("*.yml"))
    assert workflows
    for path in workflows:
        text = path.read_text(encoding="utf-8")
        assert "pull_request_target" not in text, path.name
    merge = (ROOT / ".github/workflows/merge.yml").read_text(encoding="utf-8")
    assert "github.event.workflow_run.event == 'pull_request'" in merge
    same_repository = (
        "github.event.workflow_run.head_repository.full_name == github.repository"
    )
    assert same_repository in merge
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "\npermissions:\n  contents: read\n" in ci
