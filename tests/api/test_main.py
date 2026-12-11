"""Tests of the API's command line (``api/__main__.py``); uvicorn is never started."""

import pytest
from fastapi import FastAPI

from fab_sideboard_companion import services
from fab_sideboard_companion.api import __main__ as entry
from fab_sideboard_companion.services.options import AppOptions


@pytest.fixture
def runs(monkeypatch: pytest.MonkeyPatch) -> list[tuple[object, dict[str, object]]]:
    """Record the calls of ``uvicorn.run`` instead of serving."""
    calls: list[tuple[object, dict[str, object]]] = []
    monkeypatch.setattr(
        entry.uvicorn, "run", lambda app, **kwargs: calls.append((app, kwargs))
    )
    return calls


def test_listens_on_this_machine_only(
    runs: list[tuple[object, dict[str, object]]],
) -> None:
    entry.main([])
    ((app, kwargs),) = runs
    assert isinstance(app, FastAPI)
    assert kwargs == {"host": "127.0.0.1", "port": 8000}
    assert services.app_options() == AppOptions()


@pytest.mark.parametrize(
    ("flag", "options"),
    [
        ("--test-db", AppOptions(test_db=True)),
        ("--review-db", AppOptions(review_db=True)),
    ],
)
def test_flags_set_the_options(
    runs: list[tuple[object, dict[str, object]]], flag: str, options: AppOptions
) -> None:
    entry.main([flag])
    assert services.app_options() == options


def test_port_option(runs: list[tuple[object, dict[str, object]]]) -> None:
    entry.main(["--port", "8123"])
    assert runs[0][1]["port"] == 8123


def _refuses(
    args: list[str],
    runs: list[tuple[object, dict[str, object]]],
    capsys: pytest.CaptureFixture[str],
) -> str:
    with pytest.raises(SystemExit) as stopped:
        entry.main(args)
    assert stopped.value.code == 2
    assert runs == []
    return capsys.readouterr().err


def test_both_flags_are_refused(
    runs: list[tuple[object, dict[str, object]]], capsys: pytest.CaptureFixture[str]
) -> None:
    err = _refuses(["--test-db", "--review-db"], runs, capsys)
    assert "not allowed with argument" in err


def test_unknown_argument_is_refused(
    runs: list[tuple[object, dict[str, object]]], capsys: pytest.CaptureFixture[str]
) -> None:
    err = _refuses(["--nope"], runs, capsys)
    assert "--nope" in err
