"""What keeps the app from starting, as data.

The steps of the app's start (test database, database, card data,
moving the decks to it) for a front end that reports a problem instead of
stopping.

Traps:

- The database and card data steps run until they succeed (the database is
  then not checked again; the card data steps are no-ops when nothing differs),
  so fixing the file or fetching the card data clears their problem without a
  restart.
- The public names of ``core`` are called as ``core.name(...)``: tests patch them
  there (``_opened`` itself calls ``open_library`` that way).
"""

import logging
import threading
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import CardDataMissingError
from fab_sideboard_companion.cards.legality import OverrideError
from fab_sideboard_companion.services import core, review_db
from fab_sideboard_companion.services.core import _opened
from fab_sideboard_companion.store.db import LibraryFileError

if TYPE_CHECKING:
    from pathlib import Path

LIBRARY = "library"
"""``AppStatus.database`` of the owner's own deck library."""

_APPLY_LOCK = threading.Lock()
_LOGGER = logging.getLogger(__name__)


class ProblemCode(StrEnum):
    """What kind of problem keeps the app from starting."""

    TEST_DATABASE = "test_database"
    DATABASE = "database"
    CARD_DATA = "card_data"
    CARD_UPDATE = "card_update"


@dataclass(frozen=True)
class StartupProblem:
    """Why the decks can't be used: a title, the error and what to do."""

    code: ProblemCode
    title: str
    message: str
    hint: str
    missing: bool = False
    """The card data has never been downloaded (the first start fetches it)."""


@dataclass(frozen=True)
class AppStatus:
    """Which database the app runs on, its card data and any startup problem."""

    database: str
    """``LIBRARY``, ``review_db.TEST`` or ``review_db.COPY``."""
    path: Path | None
    """``None``: the test database can't be made."""
    note: str | None
    """Why a review app has an empty test database (``review_db.Choice.note``)."""
    card_data: str | None
    """The card data version; ``None``: not loaded."""
    problem: StartupProblem | None


def _database_problem(error: LibraryFileError) -> StartupProblem:
    return StartupProblem(
        code=ProblemCode.DATABASE,
        title="The deck library can't be opened.",
        message=str(error),
        hint=(
            "Nothing can write to the library until it opens. Fix the problem, then "
            "reload this page."
        ),
    )


def _test_database_problem(error: OSError) -> StartupProblem:
    return StartupProblem(
        code=ProblemCode.TEST_DATABASE,
        title="The test database can't be created.",
        message=str(error),
        hint=(
            "Check that the temp folder exists and can be written (the TEMP or "
            "TMPDIR environment variable), then start the app again."
        ),
    )


def _card_data_problem(error: Exception) -> StartupProblem:
    fix = (
        "Fix or remove the override file named above"
        if isinstance(error, OverrideError)
        else "Run the command named above"
    )
    return StartupProblem(
        code=ProblemCode.CARD_DATA,
        title="The card data can't be loaded.",
        message=str(error),
        hint=f"Decks can't be read or imported without it. {fix}, then reload this page.",
        missing=isinstance(error, CardDataMissingError),
    )


def _card_update_problem(error: Exception) -> StartupProblem:
    return StartupProblem(
        code=ProblemCode.CARD_UPDATE,
        title="Your decks can't be updated to the new card data.",
        message=str(error),
        hint=(
            "Your decks keep their last card data. Fix the problem, then reload "
            "this page."
        ),
    )


def _update_decks() -> StartupProblem | None:
    """Move every deck to the card data and release waiting matchups, one call at a time."""
    try:
        with _APPLY_LOCK:
            core.apply_card_data()
            core.release_waiting()
    except Exception as error:
        # Whatever fails, the decks keep their data and the app has to say so.
        _LOGGER.exception("Applying the card data failed")
        return _card_update_problem(error)
    return None


def startup_problem() -> StartupProblem | None:
    """Open the library, load and apply the card data; return the first problem.

    ``None``: the decks can be used.
    """
    try:
        core.test_db_choice()
    except OSError as error:
        return _test_database_problem(error)
    try:
        _opened(str(core.db_path()))
    except LibraryFileError as error:
        return _database_problem(error)
    try:
        core.load_card_data()
    except core.CARD_DATA_ERRORS as error:
        return _card_data_problem(error)
    return _update_decks()


def app_status() -> AppStatus:
    """Return the app's database, card data and startup problem; never raises for them."""
    problem = startup_problem()
    if problem is not None and problem.code is ProblemCode.TEST_DATABASE:
        kind = review_db.COPY if core.app_options().review_db else review_db.TEST
        return AppStatus(kind, None, None, None, problem)
    choice = core.test_db_choice()
    path = core.db_path()
    card_data: str | None = None
    if problem is None or problem.code is ProblemCode.CARD_UPDATE:
        card_data = core.card_data_version()
    return AppStatus(
        database=LIBRARY if choice is None else choice.kind,
        path=path,
        note=None if choice is None else choice.note,
        card_data=card_data,
        problem=problem,
    )
