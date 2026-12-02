"""Tests for the layout of the sync modules."""

import ast
from importlib.util import resolve_name
from pathlib import Path

from fab_sideboard_companion import changes

_PACKAGE = changes.__name__
_ORDER = (
    "sync_target",
    "sync_stage",
    "sync_confirm",
    "change_log",
    "review",
    "review_apply",
)
"""Each module may import only the ones before it."""


def _imported_modules(path: Path) -> set[str]:
    """Return every imported name in ``path``, ``TYPE_CHECKING`` ones included."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            relative = "." * node.level + (node.module or "")
            module = resolve_name(relative, _PACKAGE)
            names.update(f"{module}.{alias.name}" for alias in node.names)
    return names


def test_sync_modules_import_one_way() -> None:
    """``sync_confirm`` -> ``sync_stage`` -> ``sync_target``, never back."""
    folder = Path(changes.__path__[0])
    for position, module in enumerate(_ORDER):
        imported = _imported_modules(folder / f"{module}.py")
        later = tuple(f"{_PACKAGE}.{other}" for other in _ORDER[position + 1 :])
        backwards = {
            name
            for name in imported
            if any(name == other or name.startswith(f"{other}.") for other in later)
        }
        assert not backwards, f"{module} imports {sorted(backwards)}"
