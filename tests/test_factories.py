"""Tests for the shared test helpers."""

import warnings

import pytest

from fab_sideboard_companion.cards.review import UnreviewedTerms
from tests.factories import REQUIRE_CARD_DATA, no_card_data, warn_unreviewed


def test_missing_card_data_skips_locally_and_fails_in_ci(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(REQUIRE_CARD_DATA, raising=False)
    with pytest.raises(pytest.skip.Exception, match="card data not downloaded"):
        no_card_data()
    monkeypatch.setenv(REQUIRE_CARD_DATA, "1")
    with pytest.raises(pytest.fail.Exception, match="FAB_REQUIRE_CARD_DATA=1"):
        no_card_data()


def test_warn_unreviewed() -> None:
    with pytest.warns(UserWarning, match="frobnicate"):
        warn_unreviewed(UnreviewedTerms(keywords={"frobnicate": ("A Card",)}))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        warn_unreviewed(UnreviewedTerms())
