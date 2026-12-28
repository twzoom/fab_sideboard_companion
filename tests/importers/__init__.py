"""Tests for the importers package.

Every test that loads the downloaded card data (``pinned_card_db``) is marked
slow. OCR readings vary a little by render: compare normalized names, never raw
OCR text.
"""

import pytest

pytest.register_assert_rewrite("tests.importers.scoring_helpers")
