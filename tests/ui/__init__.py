"""Tests for the Streamlit UI: services, views, markup, icons and app smoke tests."""

import pytest

# Helper modules are not test files: keep pytest's detailed assert messages.
pytest.register_assert_rewrite(
    "tests.ui.app_helpers",
    "tests.ui.services_helpers",
)
