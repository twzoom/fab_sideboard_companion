"""Tests for the app's command-line options (``services/options.py``)."""

import pytest

from fab_sideboard_companion.services.options import (
    REVIEW_DB_FLAG,
    TEST_DB_FLAG,
    AppOptions,
    UsageError,
    parse_args,
)


def test_no_arguments() -> None:
    assert parse_args([]) == AppOptions(test_db=False)


def test_test_db() -> None:
    assert parse_args([TEST_DB_FLAG]) == AppOptions(test_db=True)
    assert parse_args([TEST_DB_FLAG, TEST_DB_FLAG]).test_db


def test_review_db() -> None:
    assert parse_args([REVIEW_DB_FLAG]) == AppOptions(review_db=True)


def test_both_flags_are_refused() -> None:
    with pytest.raises(UsageError, match="can't be used together"):
        parse_args([TEST_DB_FLAG, REVIEW_DB_FLAG])


@pytest.mark.parametrize(
    "args", [["--tset-db"], ["--test-db", "x"], ["--test-db=1"], ["-t"]]
)
def test_unknown_arguments_fail_clearly(args: list[str]) -> None:
    with pytest.raises(UsageError) as caught:
        parse_args(args)
    message = str(caught.value)
    unknown = next(arg for arg in args if arg != TEST_DB_FLAG)
    assert repr(unknown) in message
    assert f"-- {TEST_DB_FLAG}" in message
