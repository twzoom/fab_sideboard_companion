"""Start the API on this machine: ``python -m fab_sideboard_companion.api``.

One worker, no reload: the drafts and the throwaway database live in the
process. It listens on ``127.0.0.1`` only; there is no option for the host.
"""

import argparse
from typing import TYPE_CHECKING

import uvicorn

from fab_sideboard_companion import services
from fab_sideboard_companion.api.app import create_app
from fab_sideboard_companion.services.options import (
    REVIEW_DB_FLAG,
    TEST_DB_FLAG,
    AppOptions,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

HOST = "127.0.0.1"
PORT = 8000


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m fab_sideboard_companion.api",
        description="Run the API of FaB Sideboard Companion on this machine.",
    )
    databases = parser.add_mutually_exclusive_group()
    databases.add_argument(
        TEST_DB_FLAG,
        action="store_true",
        help="run on a new, empty database in a temp folder",
    )
    databases.add_argument(
        REVIEW_DB_FLAG,
        action="store_true",
        help="run on a temp copy of your database (the review app)",
    )
    parser.add_argument("--port", type=int, default=PORT, help="default: %(default)s")
    return parser


def main(args: Sequence[str] | None = None) -> None:
    """Parse the command line, set the options and serve the API."""
    parsed = _parser().parse_args(args)
    services.use_options(AppOptions(test_db=parsed.test_db, review_db=parsed.review_db))
    uvicorn.run(create_app(), host=HOST, port=parsed.port)


if __name__ == "__main__":
    main()
