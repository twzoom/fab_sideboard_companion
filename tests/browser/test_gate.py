"""Tests of the opt-in: the browser test never runs by accident."""

import pytest

from tests.browser.browser_helpers import ENABLE_VARIABLE, require_enabled


def test_skips_without_the_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ENABLE_VARIABLE, raising=False)
    with pytest.raises(pytest.skip.Exception, match=ENABLE_VARIABLE):
        require_enabled()


def test_runs_with_the_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENABLE_VARIABLE, "1")
    require_enabled()
