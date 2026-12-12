"""The shape of the ``services`` façade, read from the source."""

import ast
from pathlib import Path
from typing import TYPE_CHECKING

from fab_sideboard_companion import api, services

if TYPE_CHECKING:
    from collections.abc import Iterator

    import pytest

PACKAGE = "fab_sideboard_companion.services"
SERVICES = Path(services.__file__).parent
API = Path(api.__file__).parent
SCRIPTS = Path(__file__).parents[2] / "scripts"
# Modules the API imports directly, not service calls: the startup modules the app's
# entry point reads, the import box's data, the view models (a subpackage) and
# the types of the startup problems and the drafts.
DIRECT = {"options", "review_db", "import_box", "views", "startup", "drafts"}
SUBMODULES = {p.stem for p in SERVICES.glob("*.py")} - {"__init__", *DIRECT}

# Names of ``services.core`` that tests patch there: a submodule that imported
# one by name would keep the real one.
PATCHED_IN_CORE = {
    "_card_database",
    "installed_version",
    "library",
    "load_old_card_data",
    "run_fetch",
    "run_pango_setup",
    "today",
    "upgrade_database",
}


# Re-exports no API route or script calls: card data actions kept for a later screen and
# the fat-deck marking the web app lacks (owner decision). A new re-export needs a caller.
NO_CALLER_YET = {
    "CARD_DATA_ERRORS",
    "MAX_UPLOAD_BYTES",
    "apply_card_data",
    "card_data_version",
    "decks_need_card_data",
    "load_card_data",
    "set_fat_deck",
}


def parsed(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def callers() -> Iterator[tuple[Path, ast.Module]]:
    """Yield the API's modules and the scripts (the callers of the services)."""
    for path in (*API.rglob("*.py"), *SCRIPTS.rglob("*.py")):
        if not path.is_relative_to(SERVICES):
            yield path, parsed(path)


def reads(tree: ast.Module) -> set[str]:
    """Return every ``name`` read as ``services.name``."""
    return {
        node.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "services"
    }


def imports(tree: ast.Module) -> Iterator[tuple[str, str]]:
    """Yield ``(module, name)`` of every import."""
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module is not None:
            for alias in node.names:
                yield node.module, alias.name
        elif isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, ""


def test_every_reexport_has_a_caller() -> None:
    exported = {
        alias.asname or alias.name
        for node in parsed(SERVICES / "__init__.py").body
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }
    used: set[str] = set()
    for _path, tree in callers():
        used |= reads(tree)
        used |= {name for module, name in imports(tree) if module == PACKAGE}
    assert exported - used == NO_CALLER_YET


def test_nothing_reaches_past_the_facade() -> None:
    # ``services.suggestions`` is the function of that name, not the submodule.
    hidden = SUBMODULES - {"suggestions"}
    found: list[str] = []
    for path, tree in callers():
        found += [f"{path.name}: services.{name}" for name in reads(tree) & hidden]
        found += [
            f"{path.name}: {module} {name}"
            for module, name in imports(tree)
            if (module.startswith(f"{PACKAGE}.") and module.split(".")[2] not in DIRECT)
            or (module == PACKAGE and name in hidden)
        ]
    assert found == []


def test_patchable_core_names_are_not_imported_by_name() -> None:
    found = [
        f"{path.name}: {name}"
        for path in SERVICES.glob("*.py")
        if path.stem not in {"__init__", "core"}
        for module, name in imports(parsed(path))
        if module == f"{PACKAGE}.core" and name in PATCHED_IN_CORE
    ]
    assert found == []


def test_setting_a_name_stays_on_the_facade(monkeypatch: pytest.MonkeyPatch) -> None:
    original = services.review_flow.confirm_sync
    monkeypatch.setattr(services, "confirm_sync", None)
    assert services.review_flow.confirm_sync is original
