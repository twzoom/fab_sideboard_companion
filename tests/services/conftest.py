"""Fixtures of the services tests (the library ones: ``library_helpers.py``)."""

import pytest


@pytest.fixture(autouse=True)
def _app_argv(app_argv: None) -> None:
    """Every services test runs with ``app_argv``."""
