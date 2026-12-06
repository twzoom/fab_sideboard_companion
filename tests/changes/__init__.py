"""Tests for sync and change handling (``fab_sideboard_companion.changes``)."""

import pytest

# Helper modules are not test files: keep pytest's detailed assert messages.
pytest.register_assert_rewrite(
    "tests.changes.causes_helpers",
    "tests.changes.deck_edit_helpers",
    "tests.changes.matchup_inbox_helpers",
    "tests.changes.preserve_helpers",
    "tests.changes.review_helpers",
    "tests.changes.sync_helpers",
)
