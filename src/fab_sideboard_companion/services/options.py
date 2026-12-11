"""The app's own command-line options (no Streamlit).

Streamlit hands the arguments after ``--`` to the script as ``sys.argv[1:]``
(``streamlit run .../ui/app.py -- --test-db``; checked with Streamlit 1.67,
whose ``bootstrap`` sets ``sys.argv = [script, *args]``). The only option is
``--test-db``: run on a new, empty database in a temp folder (owner decision).
Anything else is refused with a ``UsageError`` naming it, never ignored.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

TEST_DB_FLAG = "--test-db"
REVIEW_DB_FLAG = "--review-db"
RUN_COMMAND = "uv run --extra ui streamlit run src/fab_sideboard_companion/ui/app.py"


class UsageError(ValueError):
    """The app was started with an argument it doesn't know."""


@dataclass(frozen=True)
class AppOptions:
    """The parsed options.

    ``test_db`` runs on a fresh temp database; ``review_db`` on a temp copy of
    the owner's database (``services/review_db.py``).
    """

    test_db: bool = False
    review_db: bool = False


def parse_args(args: Sequence[str]) -> AppOptions:
    """Return the options of ``args`` (``sys.argv[1:]``).

    Raises:
        UsageError: an argument other than ``--test-db``; the message names
            it and shows the usage.

    """
    unknown = [arg for arg in args if arg not in (TEST_DB_FLAG, REVIEW_DB_FLAG)]
    if unknown:
        listed = ", ".join(repr(arg) for arg in unknown)
        msg = (
            f"Unknown argument(s): {listed}. The app takes only {TEST_DB_FLAG} "
            f"or {REVIEW_DB_FLAG}, after a --: {RUN_COMMAND} -- {TEST_DB_FLAG}"
        )
        raise UsageError(msg)
    if TEST_DB_FLAG in args and REVIEW_DB_FLAG in args:
        msg = f"{TEST_DB_FLAG} and {REVIEW_DB_FLAG} can't be used together."
        raise UsageError(msg)
    return AppOptions(test_db=TEST_DB_FLAG in args, review_db=REVIEW_DB_FLAG in args)
