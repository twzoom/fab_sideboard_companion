"""Helpers of the browser test: the opt-in, and where the browser is."""

import importlib.util
import os
from pathlib import Path
from typing import NoReturn

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "ui_screenshots.py"
ENABLE_VARIABLE = "FAB_BROWSER_TEST"
REQUIRE_VARIABLE = "FAB_REQUIRE_BROWSER"


def enabled() -> bool:
    """Say whether this run opted in to the browser test."""
    return os.environ.get(ENABLE_VARIABLE) == "1"


def require_enabled() -> None:
    """Skip the test unless the run opted in (``FAB_BROWSER_TEST=1``)."""
    if not enabled():
        pytest.skip(f"browser test: set {ENABLE_VARIABLE}=1 to run it")


def skip_or_fail(reason: str) -> NoReturn:
    """Skip the test, or fail it when ``FAB_REQUIRE_BROWSER=1`` (CI)."""
    if os.environ.get(REQUIRE_VARIABLE) == "1":
        pytest.fail(f"{reason}; {REQUIRE_VARIABLE}=1 requires it")
    pytest.skip(reason)


def shared_browser_folder() -> Path | None:
    """Return the screenshot browser's folder when it is installed.

    ``scripts/ui_screenshots.py`` keeps it in the main checkout, which issue
    worktrees share (or in ``PLAYWRIGHT_BROWSERS_PATH``). ``None``: use
    Playwright's own default folder, where CI installs it.
    """
    spec = importlib.util.spec_from_file_location("ui_screenshots", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    try:
        folder = script.browsers_path(Path(__file__).resolve(), os.environ)
    except script.CheckoutError:
        return None
    return folder if script.browser_installed(folder) else None
