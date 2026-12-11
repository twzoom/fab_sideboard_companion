"""Create a deck from redacted fixtures in a running test database.

The screenshot script's `import_fixture` step for the web app, which has no
import screen yet: it writes to the database file of the `--test-db` app that
is running. Only a database in a throwaway folder is accepted.
"""

import argparse
import os
import sys
import tempfile
from pathlib import Path

from fab_sideboard_companion import services
from fab_sideboard_companion.changes.sync_target import NEW_DECK
from fab_sideboard_companion.domain.enums import Format
from fab_sideboard_companion.importers import InputKind
from fab_sideboard_companion.services.import_box import ImportItem
from fab_sideboard_companion.services.options import AppOptions
from fab_sideboard_companion.store.db import DB_ENV_VAR
from fab_sideboard_companion.store.throwaway_db import DB_NAME, PREFIX


def is_test_database(path: Path) -> bool:
    """Return whether ``path`` is the database of a ``--test-db`` run."""
    resolved = path.resolve()
    folder = resolved.parent
    return (
        resolved.name == DB_NAME
        and folder.name.startswith(PREFIX)
        and folder.parent == Path(tempfile.gettempdir()).resolve()
        and resolved.is_file()
    )


def import_deck(text: Path | None, pdf: Path | None, fmt: Format | None) -> str:
    """Import the exports as a new deck of this process's database; return its name."""
    items: list[ImportItem] = []
    for kind, path in ((InputKind.TEXT, text), (InputKind.PDF, pdf)):
        if path is not None:
            data = path.read_bytes()
            items.append(ImportItem(kind, path.name, len(data), data))
    parsed = services.parse_items(items)
    staged = services.stage_sync(parsed, NEW_DECK, fmt=fmt)
    return services.confirm_sync(staged, parsed=parsed).deck_name


def main(argv: list[str] | None = None) -> int:
    """Import the fixtures; return a process exit code."""
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--db", type=Path, required=True, help="the test database")
    parser.add_argument("--text", type=Path, help="a card list txt")
    parser.add_argument("--pdf", type=Path, help="a decklist registration pdf")
    parser.add_argument("--format", type=Format, help="where the exports state none")
    args = parser.parse_args(argv)
    if not is_test_database(args.db):
        sys.stderr.write(f"import_fixture: not a test database: {args.db}\n")
        return 2
    os.environ[DB_ENV_VAR] = str(args.db)
    services.use_options(AppOptions())
    try:
        name = import_deck(args.text, args.pdf, args.format)
    except Exception as error:  # the caller shows the one line
        sys.stderr.write(f"import_fixture: {type(error).__name__}: {error}\n")
        return 1
    sys.stdout.write(f"imported {name}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
