"""Smoke test: the installed package and every subpackage import cleanly."""

import importlib

import pytest

SUBPACKAGES = [
    "cards",
    "changes",
    "domain",
    "engine",
    "formats",
    "importers",
    "pdf",
    "store",
    "store.migrations",
    "ui",
]


@pytest.mark.parametrize("name", ["", *SUBPACKAGES])
def test_imports(name: str) -> None:
    module = f"fab_sideboard_companion.{name}" if name else "fab_sideboard_companion"
    importlib.import_module(module)
