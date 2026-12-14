"""Layering test: which subpackages of the app each subpackage may import."""

import ast
from pathlib import Path

PACKAGE = "fab_sideboard_companion"
SOURCE = Path(__file__).resolve().parents[1] / "src" / PACKAGE

LIBRARY = frozenset({"domain", "cards", "formats", "engine", "importers"})
TOP_LEVEL = "top level"

# Importer -> the subpackages it may import, besides itself.
ALLOWED: dict[str, frozenset[str]] = {
    TOP_LEVEL: LIBRARY,
    **dict.fromkeys(LIBRARY, LIBRARY),
    "store": LIBRARY,
    "changes": LIBRARY | {"store"},
    "pdf": LIBRARY,
    "fetch": LIBRARY | {"store", "changes", "pdf"},
    "services": LIBRARY | {"store", "changes", "pdf", "fetch"},
    "api": LIBRARY | {"store", "changes", "pdf", "services"},
    "cli": LIBRARY | {"store", "changes", "pdf", "fetch", "services", "api"},
}


def imported_names(tree: ast.Module, package: list[str]) -> list[tuple[int, str]]:
    """List `(line, dotted name)` of every import, relative ones resolved against `package`."""
    names: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend((node.lineno, alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = package[: len(package) - node.level + 1] if node.level else []
            module = [*base, node.module] if node.module else base
            names.extend(
                (node.lineno, ".".join([*module, alias.name])) for alias in node.names
            )
    return names


def forbidden_imports(root: Path) -> list[str]:
    """List every layering violation of the package in the folder `root`.

    Reads all imports in a module's syntax tree (dynamic imports are not seen).
    """
    modules = {
        path: path.relative_to(root).parts for path in sorted(root.rglob("*.py"))
    }
    subpackages = {parts[0] for parts in modules.values() if len(parts) > 1}
    violations = [
        f"{name}: subpackage not in the layer table"
        for name in sorted(subpackages - ALLOWED.keys())
    ]
    for path, parts in modules.items():
        layer = parts[0] if len(parts) > 1 else TOP_LEVEL
        if layer not in ALLOWED:
            continue
        tree = ast.parse(path.read_bytes(), filename=str(path))
        found: set[tuple[int, str]] = set()
        for line, name in imported_names(tree, [PACKAGE, *parts[:-1]]):
            top, _, rest = name.partition(".")
            target = rest.partition(".")[0]
            if (
                top == PACKAGE
                and target in subpackages
                and target not in {layer, *ALLOWED[layer]}
            ):
                found.add((line, target))
        violations.extend(
            f"{'/'.join(parts)}:{line}: {layer} imports {target}"
            for line, target in sorted(found)
        )
    return violations


def write_modules(root: Path, modules: dict[str, str]) -> None:
    for name, source in modules.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")


def test_package_layering() -> None:
    assert (SOURCE / "__init__.py").is_file()
    violations = forbidden_imports(SOURCE)
    assert not violations, "\n".join(violations)


def test_layering_catches_forbidden_import(tmp_path: Path) -> None:
    write_modules(
        tmp_path,
        {
            "engine/__init__.py": "from . import x\nfrom ..store import repo\n",
            "engine/x.py": (
                "from typing import TYPE_CHECKING\n\n"
                "if TYPE_CHECKING:\n"
                "    from fab_sideboard_companion.store import repo\n"
            ),
            "pdf/y.py": "def f():\n    from ..api import app\n",
            "store/z.py": "import fab_sideboard_companion.changes\n",
            "cards/a.py": "from fab_sideboard_companion import api\n",
            "formats/b.py": "import fab_sideboard_companion.api.app\n",
            "domain/c.py": "from .. import api\n",
            "api/app.py": "from fab_sideboard_companion.store import repo\n",
            "changes/w.py": "from ..store import repo\n",
        },
    )

    assert sorted(forbidden_imports(tmp_path)) == [
        "cards/a.py:1: cards imports api",
        "domain/c.py:1: domain imports api",
        "engine/__init__.py:2: engine imports store",
        "engine/x.py:4: engine imports store",
        "formats/b.py:1: formats imports api",
        "pdf/y.py:2: pdf imports api",
        "store/z.py:1: store imports changes",
    ]


def test_unknown_subpackage_fails(tmp_path: Path) -> None:
    write_modules(tmp_path, {"extra/__init__.py": ""})

    assert forbidden_imports(tmp_path) == ["extra: subpackage not in the layer table"]


STREAMLIT_PLACES = (
    "src",
    "tests",
    "scripts",
    "docs",
    "web/src",
    ".github",
    ".claude/workflow.md",
    ".claude/workflow.toml",
    "AGENTS.md",
    "CLAUDE.md",
    "pyproject.toml",
    "uv.lock",
    "justfile",
    ".gitignore",
)
"""Where the removed Streamlit app must not come back."""


def test_no_streamlit_left() -> None:
    root = SOURCE.parents[1]
    found: list[str] = []
    for place in STREAMLIT_PLACES:
        folder = root / place
        files = [folder] if folder.is_file() else sorted(folder.rglob("*"))
        found.extend(
            path.relative_to(root).as_posix()
            for path in files
            if path.is_file()
            and path != Path(__file__).resolve()
            and "__pycache__" not in path.parts
            and b"streamlit" in path.read_bytes().lower()
        )
    assert found == []
