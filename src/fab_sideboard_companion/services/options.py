"""The app's own options: the databases it can run on.

The API parses its command line (``api/__main__.py``) and sets them with
``core.use_options``. ``--test-db`` runs on a new, empty database in a temp
folder (owner decision); ``--review-db`` on a temp copy of the owner's.
"""

from dataclasses import dataclass

TEST_DB_FLAG = "--test-db"
REVIEW_DB_FLAG = "--review-db"


@dataclass(frozen=True)
class AppOptions:
    """The options.

    ``test_db`` runs on a fresh temp database; ``review_db`` on a temp copy of
    the owner's database (``services/review_db.py``).
    """

    test_db: bool = False
    review_db: bool = False
