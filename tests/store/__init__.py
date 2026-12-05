"""Tests for `fab_sideboard_companion.store`."""

import pytest

# Helper modules are not test files: keep pytest's detailed assert messages.
pytest.register_assert_rewrite(
    "tests.store.plans_helpers",
)
