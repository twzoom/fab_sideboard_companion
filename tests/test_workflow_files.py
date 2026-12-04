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


def test_workflow_md_has_the_sections_the_plugin_reads() -> None:
    text = (CLAUDE / "workflow.md").read_text(encoding="utf-8")

    assert set(re.findall(r"^## (.+?)\s*$", text, flags=re.MULTILINE)) >= SECTIONS
    assert len(text.splitlines()) < 75
