"""Layout of the tests: no test module imports another; shared code is in helpers."""

import ast
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"


def imported_modules(tree: ast.Module, package: list[str]) -> list[tuple[int, str]]:
    """List `(line, dotted name)` of every import, relative ones resolved against `package`.

    For `from x import y` the name is `x.y`: `y` may be a module.
    """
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


def imports_of_test_modules(tests: Path) -> list[str]:
    """List every import of a `test_*` module by a file below the folder `tests`."""
    found: set[str] = set()
    for path in tests.rglob("*.py"):
        parts = path.relative_to(tests).parts
        tree = ast.parse(path.read_bytes(), filename=str(path))
        for line, name in imported_modules(tree, [tests.name, *parts[:-1]]):
            top, *rest = name.split(".")
            if top == tests.name and any(part.startswith("test_") for part in rest):
                found.add(f"{'/'.join(parts)}:{line}")
    return sorted(found)


def test_no_test_module_imports_another() -> None:
    assert (TESTS / "__init__.py").is_file()
    found = imports_of_test_modules(TESTS)
    assert not found, "\n".join(found)


def test_scanner_reports_every_import_form(tmp_path: Path) -> None:
    sources = {
        "a.py": "import tests.sub.test_x\n",
        "b.py": "from tests.sub import test_x\n",
        "c.py": "from tests.sub.test_x import y\n",
        "sub/d.py": "from . import test_x\n",
        "sub/e.py": "from .test_x import y\n",
        "sub/f.py": "from ..sub.test_x import y\n",
        "g.py": (
            "from typing import TYPE_CHECKING\n\n"
            "if TYPE_CHECKING:\n"
            "    from tests.sub.test_x import Y\n"
        ),
        "fine.py": "from tests.factories import y\nfrom tests.sub import x_helpers\n",
    }
    tests = tmp_path / "tests"
    for name, source in sources.items():
        path = tests / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")

    assert imports_of_test_modules(tests) == [
        "a.py:1",
        "b.py:1",
        "c.py:1",
        "g.py:4",
        "sub/d.py:1",
        "sub/e.py:1",
        "sub/f.py:1",
    ]


def test_helper_modules_are_assert_rewritten() -> None:
    """Without the registration a failed assert in a helper shows no values."""
    helpers = sorted(TESTS.rglob("*_helpers.py"))
    assert helpers
    for helper in helpers:
        init = (helper.parent / "__init__.py").read_text(encoding="utf-8")
        name = ".".join(helper.relative_to(ROOT).with_suffix("").parts)
        assert "pytest.register_assert_rewrite(" in init, name
        assert f'"{name}"' in init, name


def test_app_selects_every_screen_test() -> None:
    """`py-check` names only `test_app*.py` after `ui/app.py`: the rest is listed."""
    config = tomllib.loads(
        (ROOT / ".claude" / "workflow.toml").read_text(encoding="utf-8")
    )
    listed = config["check"]["tests"]["src/fab_sideboard_companion/ui/app.py"]

    screens = (TESTS / "ui").glob("test_screens_*.py")
    assert listed == sorted(path.relative_to(ROOT).as_posix() for path in screens)
