"""Runs the card data fetch in this process for the "Update card data" button.

The fetch itself (``fetch.cards_fetch``) is the same code as ``scripts/
fetch_cards.py``; here it runs with its messages collected, and its progress
kept for ``current_progress``. Tests replace ``services.core.run_fetch`` so
that they never fetch.

One job at a time (``services.core`` holds the lock): the progress is one
state, shared by the card data fetch and the PDF support install.
"""

import functools
import logging
import subprocess
import threading
from dataclasses import dataclass

from fab_sideboard_companion.fetch import cards_fetch, pango
from fab_sideboard_companion.paths import data_dir, tools_dir

_LOGGER = logging.getLogger(__name__)
_FAILED = 1


@dataclass(frozen=True, slots=True)
class JobProgress:
    """What the running job reports: its name, the stage and, if known, the step."""

    job: str
    stage: str
    step: int | None = None
    total: int | None = None


class _State:
    """The one job state of the process, guarded by its lock."""

    lock = threading.Lock()
    current: JobProgress | None = None


def current_progress() -> JobProgress | None:
    """Return the progress of the running job, or ``None`` when none runs."""
    with _State.lock:
        return _State.current


def begin(job: str) -> None:
    """Start reporting the progress of ``job``."""
    set_progress(JobProgress(job, "Starting"))


def set_progress(progress: JobProgress | None) -> None:
    """Replace the progress (``None``: the job is over)."""
    with _State.lock:
        _State.current = progress


PANGO_LOG = "pdf-support.log"
"""The install's own output, in the data folder."""


def run_pango_setup() -> None:
    """Install the Pango libraries into the tools folder, reporting progress.

    Raises:
        pango.SetupError: a step failed (the details are in ``PANGO_LOG``).

    """
    log = data_dir() / PANGO_LOG
    log.parent.mkdir(parents=True, exist_ok=True)
    begin("pdf_support")
    try:
        pango.setup(
            tools_dir(),
            force=False,
            get=pango.download,
            run=functools.partial(pango.run_command, log=log),
            progress=lambda stage, step, total: set_progress(
                JobProgress("pdf_support", stage, step, total)
            ),
        )
    finally:
        set_progress(None)


def run_fetch(command: list[str]) -> subprocess.CompletedProcess[str]:
    """Run the fetch with the command line ``command``; return its result.

    The result has the exit code and the collected output, as a run of the
    script would. An unexpected error is logged and is exit code 1.
    """
    out: list[str] = []
    err: list[str] = []
    output = cards_fetch.Output(
        out=out.append,
        err=err.append,
        progress=lambda stage, step, total: set_progress(
            JobProgress("card_data", stage, step, total)
        ),
    )
    begin("card_data")
    try:
        code = cards_fetch.run(command, output)
    except Exception:
        _LOGGER.exception("The card data fetch failed unexpectedly")
        code = _FAILED
        err.append("fetch_cards: the fetch stopped unexpectedly; see the log\n")
    finally:
        set_progress(None)
    return subprocess.CompletedProcess(command, code, "".join(out), "".join(err))
