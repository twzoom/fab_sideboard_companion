"""Tests of the services and their view models (no Streamlit).

Test modules are named after the module they test (``services/core.py``:
``test_core.py``), so ``py-check`` finds them. Fixtures of the library on the
sample cards are in ``library_helpers.py`` (a plugin ``tests/conftest.py``
registers, shared with the Streamlit UI tests); ``conftest.py`` makes
``app_argv`` autouse. Tests that load the downloaded card data are ``slow`` and
take ``pinned_card_db`` to skip without it.
"""

import pytest

# Helper modules are not test files: keep pytest's detailed assert messages.
pytest.register_assert_rewrite(
    "tests.services.library_helpers",
    "tests.services.services_helpers",
)
