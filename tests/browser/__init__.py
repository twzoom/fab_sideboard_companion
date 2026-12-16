"""The browser tests: the built web app, driven by Playwright, on a mini card set.

Traps:

- It runs only with ``FAB_BROWSER_TEST=1`` (``just test-browser``, and CI's
  ``browser`` job). ``py-check`` and ``pr-flow test`` pass their own ``-m`` and
  would override a marker, so the opt-in is an environment variable.
  ``FAB_REQUIRE_BROWSER=1`` makes a missing ``web/dist`` or browser an error.
- ``web/dist`` is whatever was built last: run ``just build-web`` after a web change.
- The cards are ``tests/fixtures/browser_cards.csv`` and ``browser_legality.json``:
  the real vault rows (and the legality entries) of the cards of
  ``tests/fixtures/fabrary/sage.pdf`` and its hero, nothing else. When the
  fixture pdf changes, cut them again from the downloaded card data: keep the
  CSV rows whose ``face_1_name`` is one of the pdf's cards (or the hero), the
  legality entries naming those cards, and the release dates of their products.
- The test makes no request that reads ``data/cards``: ``services.core.library``
  is replaced, so CI needs no card download.
"""

import pytest

# Helper modules are not test files: keep pytest's detailed assert messages.
pytest.register_assert_rewrite("tests.browser.browser_helpers")
