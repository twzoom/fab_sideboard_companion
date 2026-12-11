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
    "services": LIBRARY | {"store", "changes", "pdf"},
    # The two front ends: neither imports the other.
    "ui": LIBRARY | {"store", "changes", "pdf", "services"},
    "api": LIBRARY | {"store", "changes", "pdf", "services"},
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
            "pdf/y.py": "def f():\n    from ..ui import app\n",
            "store/z.py": "import fab_sideboard_companion.changes\n",
            "cards/a.py": "from fab_sideboard_companion import ui\n",
            "formats/b.py": "import fab_sideboard_companion.ui.app\n",
            "domain/c.py": "from .. import ui\n",
            "ui/app.py": "from fab_sideboard_companion.store import repo\n",
            "changes/w.py": "from ..store import repo\n",
        },
    )

    assert sorted(forbidden_imports(tmp_path)) == [
        "cards/a.py:1: cards imports ui",
        "domain/c.py:1: domain imports ui",
        "engine/__init__.py:2: engine imports store",
        "engine/x.py:4: engine imports store",
        "formats/b.py:1: formats imports ui",
        "pdf/y.py:2: pdf imports ui",
        "store/z.py:1: store imports changes",
    ]


def test_unknown_subpackage_fails(tmp_path: Path) -> None:
    write_modules(tmp_path, {"extra/__init__.py": ""})

    assert forbidden_imports(tmp_path) == ["extra: subpackage not in the layer table"]


def streamlit_imports(root: Path) -> list[str]:
    """List every module outside ``ui`` of the package in `root` that imports Streamlit."""
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        parts = path.relative_to(root).parts
        if parts[0] == "ui":
            continue
        tree = ast.parse(path.read_bytes(), filename=str(path))
        found.extend(
            f"{'/'.join(parts)}:{line}"
            for line, name in imported_names(tree, [PACKAGE, *parts[:-1]])
            if name.partition(".")[0] == "streamlit"
        )
    return found


def test_only_ui_imports_streamlit() -> None:
    assert streamlit_imports(SOURCE) == []


def test_streamlit_guard_catches_an_import(tmp_path: Path) -> None:
    write_modules(
        tmp_path,
        {
            "services/core.py": "import streamlit as st\n",
            "services/views/v.py": "def f():\n    from streamlit import cache_resource\n",
            "ui/app.py": "import streamlit as st\n",
        },
    )

    assert streamlit_imports(tmp_path) == [
        "services/core.py:1",
        "services/views/v.py:2",
    ]
