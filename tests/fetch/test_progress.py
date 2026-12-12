"""Tests for the in-process runs: progress, failure and the one job state."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.fetch import cards_fetch, pango
from fab_sideboard_companion.services import fetch_runner
from fab_sideboard_companion.services.fetch_runner import JobProgress

if TYPE_CHECKING:
    import subprocess
    from pathlib import Path


def test_a_fetch_reports_its_progress_and_leaves_none_behind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[JobProgress | None] = []

    def run(command: list[str], output: cards_fetch.Output) -> int:
        output.progress("Reading", 2, 9)
        seen.append(fetch_runner.current_progress())
        output.out("done\n")
        output.err("fetch_cards: notice: x\n")
        return 0

    monkeypatch.setattr(cards_fetch, "run", run)
    done = fetch_runner.run_fetch(["--db", "x"])
    assert seen == [JobProgress("card_data", "Reading", 2, 9)]
    assert fetch_runner.current_progress() is None
    assert (done.returncode, done.stdout, done.stderr) == (
        0,
        "done\n",
        "fetch_cards: notice: x\n",
    )


def test_an_unexpected_error_is_exit_code_1_and_clears_the_progress(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def run(command: list[str], output: cards_fetch.Output) -> int:
        raise RuntimeError

    monkeypatch.setattr(cards_fetch, "run", run)
    done: subprocess.CompletedProcess[str] = fetch_runner.run_fetch([])
    assert done.returncode == 1
    assert done.stderr.startswith("fetch_cards: ")
    assert fetch_runner.current_progress() is None


def test_the_pango_install_reports_progress_and_clears_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[JobProgress | None] = []

    def setup(directory: object, **kwargs: object) -> None:
        progress = kwargs["progress"]
        progress("Unpacking", None, None)  # type: ignore[operator]
        seen.append(fetch_runner.current_progress())

    monkeypatch.setattr(pango, "setup", setup)
    monkeypatch.setattr(fetch_runner, "data_dir", lambda: tmp_path)
    fetch_runner.run_pango_setup()
    assert seen == [JobProgress("pdf_support", "Unpacking")]
    assert fetch_runner.current_progress() is None


def test_the_pango_install_clears_the_progress_when_it_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def setup(*_args: object, **_kwargs: object) -> None:
        msg = "step failed"
        raise pango.SetupError(msg)

    monkeypatch.setattr(pango, "setup", setup)
    monkeypatch.setattr(fetch_runner, "data_dir", lambda: tmp_path)
    with pytest.raises(pango.SetupError):
        fetch_runner.run_pango_setup()
    assert fetch_runner.current_progress() is None
