"""The skills and agents are project-independent; this project's rules are in `.claude/workflow.md`."""

import re
from pathlib import Path

import pytest

CLAUDE = Path(__file__).parents[2] / ".claude"
TEXTS = sorted(
    path.relative_to(CLAUDE).as_posix()
    for folder in ("skills", "agents")
    for path in (CLAUDE / folder).rglob("*.md")
)
ISSUE_WORK = "skills/issue_work/SKILL.md"
ISSUE_CREATION = "skills/issue_creation/SKILL.md"
PR_CREATION = "skills/pr_creation/SKILL.md"
REVIEWER = "agents/reviewer.md"
PROJECT_WORDS = (
    "fab_",
    "fabrary",
    "flesh and blood",
    "sideboard",
    "matchup",
    "deck",
    "loadout",
    "pitch",
    "counting rules",
    "deterministic resolution",
    "card data",
    "card-data",
    "card_data",
    "data/cards",
    "spec.md",
    "docs/",
    "src/",
    "domain/",
    "fixture",
    "icon",
    "streamlit",
    "weasyprint",
    "pdf",
    "ui_screenshots",
    "all-extras",
    "twzoom",
)
# Which sections of `workflow.md` each file sends its reader to.
REFERENCES = {
    ISSUE_WORK: {"Spec", "Plan review", "Worktree", "Privacy"},
    ISSUE_CREATION: {"Issues", "Privacy"},
    "skills/issue_creation/bug.md": {"Issues"},
    "skills/issue_creation/feature.md": {"Spec"},
    PR_CREATION: {"Agent check", "Stacked PR", "Privacy"},
    REVIEWER: {"Spec", "Review checks", "Privacy"},
}
# What this project's rules must keep saying, by section.
RULES = {
    "Spec": ("docs/spec.md", "docs/README.md"),
    "Plan review": (
        "domain rules",
        "DB schema",
        "public APIs",
        "importers",
        "card data",
        "more than",
    ),
    "Privacy": ("deck links", "PDF exports", "redacted fixtures", "database"),
    "Issues": (
        "format",
        "deck (redacted)",
        "small printed-layout changes",
        "real PDF exports",
    ),
    "Worktree": ("card data", "--all-extras"),
    "Agent check": (
        "domain/icon_art/",
        "import_fixture",
        "matchups, rules or tags",
        "fresh test database",
        "render_sample_pdfs.py",
        "default settings only",
        "ui_screenshots.py install",
        "don't download it yourself",
    ),
    "Stacked PR": ("data/cards/VERSION", "sync --all-extras"),
    "Review checks": ("pitch 0", "counting rules", "deterministic", "subsystem"),
}
SCRIPTS = {"pr_flow": "scripts/pr_flow.py", "py_check": "scripts/check.py"}
REFERENCE = re.compile(r'workflow\.md`\s+"([^"]+)"')


def _read(name: str) -> str:
    return (CLAUDE / name).read_text(encoding="utf-8")


def _flat(text: str) -> str:
    return " ".join(text.split())


def _sections() -> dict[str, str]:
    parts = re.split(r"^## (.+)$", _read("workflow.md"), flags=re.MULTILINE)
    return {
        title.strip(): _flat(body)
        for title, body in zip(parts[1::2], parts[2::2], strict=True)
    }


def test_the_texts_are_found() -> None:
    assert {*REFERENCES, "agents/researcher.md"} <= set(TEXTS)


@pytest.mark.parametrize("name", TEXTS)
def test_no_project_words(name: str) -> None:
    text = _flat(_read(name)).lower()

    assert [word for word in PROJECT_WORDS if word in text] == []


@pytest.mark.parametrize(
    "name", [*(text for text in TEXTS if text.endswith("/SKILL.md")), REVIEWER]
)
def test_reads_workflow_md(name: str) -> None:
    assert "`.claude/workflow.md`, the project's own rules" in _flat(_read(name))


@pytest.mark.parametrize("name", TEXTS)
def test_referenced_sections(name: str) -> None:
    assert set(REFERENCE.findall(_read(name))) == REFERENCES.get(name, set())


@pytest.mark.parametrize("section", sorted(RULES))
def test_workflow_md_holds_the_project_rules(section: str) -> None:
    text = _sections()[section]

    assert [phrase for phrase in RULES[section] if phrase not in text] == []


def test_workflow_md_is_short_and_has_every_referenced_section() -> None:
    assert len(_read("workflow.md").splitlines()) < 75
    assert set().union(*REFERENCES.values()) <= set(_sections())


@pytest.mark.parametrize("name", TEXTS)
@pytest.mark.parametrize("alias", sorted(SCRIPTS))
def test_script_invocation_stated_once(name: str, alias: str) -> None:
    text = _read(name)
    script = SCRIPTS[alias]
    top = re.split(r"^(?:## |1\. )", text, maxsplit=1, flags=re.MULTILINE)[0]
    uses = re.search(rf"`{alias}\b", text)

    assert text.count(script) == (1 if uses else 0)
    assert top.count(script) == text.count(script)


@pytest.mark.parametrize("name", [ISSUE_WORK, PR_CREATION, REVIEWER])
def test_check_alias_runs_in_the_worktree(name: str) -> None:
    # Without `--directory` the check would look at the clean main checkout and pass.
    definition = r"`py_check` is `uv --directory <\w+> run python"

    assert re.search(definition, _flat(_read(name)))


def test_issue_assignee_is_the_current_user() -> None:
    # Quoted: PowerShell reads a bare @me as splatting.
    assert '--assignee "@me"' in _read(ISSUE_CREATION)


@pytest.mark.parametrize("name", [ISSUE_WORK, ISSUE_CREATION, PR_CREATION])
def test_both_status_modes_described(name: str) -> None:
    text = _flat(_read(name))

    assert "repository has issue statuses" in text.lower()
    assert "only open or closed" in text
    assert "Never set a status any other way." in text
