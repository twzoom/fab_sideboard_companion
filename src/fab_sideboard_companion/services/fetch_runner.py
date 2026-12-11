"""Runs ``scripts/fetch_cards.py`` for the "Update card data" button.

HTTP stays in ``scripts/``: the app only starts the checkout's script, through
``services.core.run_fetch``, which tests replace so that they never fetch.
"""

import subprocess

from fab_sideboard_companion.cards.database import DEFAULT_DATA_DIR

FETCH_SCRIPT = DEFAULT_DATA_DIR.parents[1] / "scripts" / "fetch_cards.py"
FETCH_TIMEOUT = 15 * 60
"""Seconds before a fetch is given up."""


def run_fetch(command: list[str]) -> subprocess.CompletedProcess[str]:
    """Run ``command`` and return its exit code and output.

    Raises:
        subprocess.TimeoutExpired: it ran longer than ``FETCH_TIMEOUT``.
        OSError: it could not be started.

    """
    return subprocess.run(
        command,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=FETCH_TIMEOUT,
        check=False,
    )
