"""The project's side of the issue workflow; the workflow itself is the `py-flow` plugin."""

import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).parents[1]
CLAUDE = ROOT / ".claude"
PACKAGE = "src/fab_sideboard_companion"
# The sections of `workflow.md` the plugin's skills and reviewer read by name.
SECTIONS = {
    "Spec",
    "Plan review",
    "Worktree",
    "Privacy",
    "Issues",
    "Agent check",
    "Stacked PR",
    "Review checks",
}


def test_settings_use_the_plugin() -> None:
    settings = json.loads((CLAUDE / "settings.json").read_text(encoding="utf-8"))

    source = settings["extraKnownMarketplaces"]["claude-mods"]["source"]
    assert source == {"source": "github", "repo": "twzoom/claude-mods"}
    assert settings["enabledPlugins"]["py-flow@claude-mods"] is True
    # The plugin ships the hooks, and the status line is the user's.
    assert not {"hooks", "statusLine"} & settings.keys()
    assert {"Bash(pr-flow *)", "Bash(py-check *)"} <= set(
        settings["permissions"]["allow"]
    )


def test_workflow_toml_names_paths_that_exist() -> None:
    """A renamed folder or script must be renamed in the settings too."""
    config = tomllib.loads((CLAUDE / "workflow.toml").read_text(encoding="utf-8"))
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
    config = tomllib.loads((CLAUDE / "workflow.toml").read_text(encoding="utf-8"))

    # Review apps never open the user's database.
    assert config["visible"]["app"][-2:] == ["--", "--test-db"]
    # The full suite, which gates `merge:auto`, must not skip the real-data tests.
    assert config["test"]["env"] == {"FAB_REQUIRE_CARD_DATA": "1"}
    assert config["default_merge"] == "auto"
    assert config["check"]["tests"][f"{PACKAGE}/domain/icon_art/"] == [
        "tests/ui/test_icons.py"
    ]
    assert any(
        "scripts/copy_card_data.py" in command
        for command in config["worktree"]["setup"]
    )


def test_workflow_md_has_the_sections_the_plugin_reads() -> None:
    text = (CLAUDE / "workflow.md").read_text(encoding="utf-8")

    assert set(re.findall(r"^## (.+?)\s*$", text, flags=re.MULTILINE)) >= SECTIONS
    assert len(text.splitlines()) < 75


def test_docstrings_follow_the_google_convention() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    lint = config["tool"]["ruff"]["lint"]

    assert lint["pydocstyle"]["convention"] == "google"
    assert {"D400", "D401", "D404"} <= set(lint["extend-select"])
    # An `Args` section is complete or absent.
    assert "D417" not in lint["ignore"]
