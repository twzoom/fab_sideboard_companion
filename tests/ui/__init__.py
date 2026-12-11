"""Tests of the Streamlit UI: screens, markup, icons and app smoke tests.

The services and view models are tested in ``tests/services``; their fixtures
(``library``, ``text_export``, ``card_versions``, ...) come from
``tests/services/library_helpers.py`` and work here too.

``AppTest`` runs the script in this process, so ``monkeypatch`` on module
attributes works (``deck.settings_dropped``: it can't drive
``st.file_uploader``). Dialog buttons are found in ``app.button``, not
``app.main.button``. The delete guard reads ``state.DELETE_OPENED_AT``: set it
in the past to click "Delete permanently", in the future to test the guard.
Tests that load the downloaded card data are ``slow`` and take
``pinned_card_db`` to skip without it; ``sample_app`` runs the app fast on the
sample cards. A new ``test_screens_*.py`` also goes in the ``ui/app.py`` list
of ``.claude/workflow.toml``; a new flow key goes in ``state._FLOW_KEYS``.
"""

import pytest

# Helper modules are not test files: keep pytest's detailed assert messages.
pytest.register_assert_rewrite("tests.ui.app_helpers")
