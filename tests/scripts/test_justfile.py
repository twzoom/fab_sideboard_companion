"""Tests for the justfile: no `just` binary needed, the text is checked."""

import re
from pathlib import Path

ROOT = Path(__file__).parents[2]
JUSTFILE = (ROOT / "justfile").read_text(encoding="utf-8")


def test_recipes_name_existing_scripts() -> None:
    scripts = re.findall(r"scripts/\w+\.py", JUSTFILE)
    assert scripts
    for script in scripts:
        assert (ROOT / script).is_file(), script


def test_recipes_use_uv_and_never_set_pythonpath() -> None:
    commands = [
        line.strip()
        for line in JUSTFILE.splitlines()
        if line.startswith("    ") and not line.strip().startswith("@")
    ]
    assert commands
    assert all(command.startswith("uv ") for command in commands)
    assert "PYTHONPATH" not in "\n".join(commands)


def test_full_suite_requires_card_data() -> None:
    assert '[env("FAB_REQUIRE_CARD_DATA", "1")]\ntest-full' in JUSTFILE


def test_browser_test_recipe_opts_in() -> None:
    assert '[env("FAB_BROWSER_TEST", "1")]\ntest-browser' in JUSTFILE


def test_web_recipes_run_commands_of_the_web_script() -> None:
    script = (ROOT / "scripts" / "web.py").read_text(encoding="utf-8")
    commands = re.findall(r"scripts/web\.py (\w+)", JUSTFILE)
    assert len(commands) == 8
    for command in commands:
        assert f'"{command}"' in script, command


def test_no_run_configurations_left() -> None:
    assert not (ROOT / ".idea" / "runConfigurations").exists()
