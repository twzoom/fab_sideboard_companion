"""The database of the review app (``--review-db``), chosen once per process.

Owner decisions: the review app runs on a copy of the owner's database unless
the branch changes database code (``DATABASE_CODE_PATHS``, the one place that
says which paths count), then on an empty test database; any problem falls
back to the empty test database with a note, never to the owner's file.

Traps:

- The working tree is compared directly with ``origin/main`` (not the merge
  base): a branch behind ``main`` may lack a schema change that the
  owner's database already has, so a store change on either side must give the test
  database. A stale ``origin/main`` only makes this more conservative.
- ``--no-renames`` and ``-z``: a file moved out of the folder must show its
  old path, and quoted paths must not be parsed.
- The source is opened read-only through a quoted URI (a plain path with
  ``mode=ro`` does nothing); the copy goes to a temp name and is renamed, so a
  failure leaves no partial database in the process folder.
- The choice lives on ``sys`` as stdlib types only (like ``throwaway_db``), so
  a re-import of this module neither copies again nor re-runs git.
"""

import logging
import shutil
import sqlite3
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from fab_sideboard_companion.store import throwaway_db
from fab_sideboard_companion.store.db import (
    LibraryFileError,
    open_library,
    resolve_db_path,
)

DATABASE_CODE_PATHS = ("src/fab_sideboard_companion/store/",)
"""Folders (trailing ``/``) of the storage layer."""
BASE_REF = "origin/main"
GIT_TIMEOUT = 30
STATE_NAME = "_fab_sideboard_companion_review_db"
COPY = "copy"
TEST = "test"
_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Choice:
    """The review database: ``kind`` is ``COPY`` or ``TEST``; ``note`` says why TEST."""

    kind: str
    path: Path
    note: str | None = None


def _git(root: Path, *args: str) -> str:
    """Return the output of ``git -C root args``.

    Raises:
        OSError: git is missing or fails.
        subprocess.SubprocessError: git timed out.

    """
    git = shutil.which("git")
    if git is None:
        msg = "git is not installed"
        raise OSError(msg)
    done = subprocess.run(
        [git, "-C", str(root), *args],
        capture_output=True,
        check=False,
        timeout=GIT_TIMEOUT,
    )
    if done.returncode != 0:
        msg = f"git {args[0]} failed: {done.stderr.decode(errors='replace').strip()}"
        raise OSError(msg)
    return done.stdout.decode()


def changed_database_code(app_dir: Path) -> list[str]:
    """Return the changed paths under ``DATABASE_CODE_PATHS``.

    Compared with ``BASE_REF``: committed, uncommitted and untracked.

    Raises:
        OSError: git is missing, ``BASE_REF`` is unknown or git fails.
        subprocess.SubprocessError: git timed out.

    """
    top = Path(_git(app_dir, "rev-parse", "--show-toplevel").strip())
    listed = _git(top, "diff", "--name-only", "--no-renames", "-z", BASE_REF)
    listed += _git(top, "ls-files", "--others", "--exclude-standard", "-z")
    names = {name for name in listed.split("\0") if name}
    return sorted(name for name in names if name.startswith(DATABASE_CODE_PATHS))


def copy_database(source: Path, target: Path) -> None:
    """Copy ``source`` to ``target`` (consistent, ``source`` is never written).

    Raises:
        sqlite3.Error: the source can't be opened or read.
        OSError: the target can't be written.

    """
    # A name the throwaway cleanup knows (``throwaway_db``), so a run killed during
    # the copy leaves a folder it can remove.
    temp = target.with_name(target.name + "-journal")
    temp.unlink(missing_ok=True)
    try:
        origin = sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)
        try:
            copy = sqlite3.connect(temp)
            try:
                origin.backup(copy)
            finally:
                copy.close()
        finally:
            origin.close()
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)


def _why_not_copied(source: Path, app_dir: Path, folder_db: Path) -> str | None:
    """Copy ``source`` to ``folder_db``; return why it wasn't, or ``None``."""
    if not source.is_file():
        return "your database does not exist"
    try:
        changed = changed_database_code(app_dir)
    except (OSError, subprocess.SubprocessError) as error:
        return f"the branch could not be compared with {BASE_REF} ({error})"
    if changed:
        return f"the branch changes database code ({changed[0]})"
    try:
        copy_database(source, folder_db)
        open_library(folder_db)  # a copy this branch can't open is no copy
    except LibraryFileError as error:
        folder_db.unlink(missing_ok=True)
        return f"your database could not be copied ({error.reason})"
    except (OSError, sqlite3.Error) as error:
        folder_db.unlink(missing_ok=True)
        return f"your database could not be copied ({error})"
    return None


def _choose(source: Path, app_dir: Path, folder_db: Path) -> Choice:
    """Return the choice, the folder's database file being ``folder_db``."""
    reason = _why_not_copied(source, app_dir, folder_db)
    if reason is None:
        return Choice(COPY, folder_db)
    _LOG.info("Review app on the test database: %s", reason)
    return Choice(TEST, folder_db, f"Your database was not used: {reason}.")


def review_choice(app_dir: Path, source: Path | None = None) -> Choice:
    """Return this process's review database, deciding it the first time.

    ``source`` is the owner's database (``None``: ``resolve_db_path``).

    Raises:
        OSError: the temp folder can't be written.

    """
    state = vars(sys).setdefault(
        STATE_NAME, SimpleNamespace(guard=threading.Lock(), choice=None)
    )
    with state.guard:
        if state.choice is None:
            folder_db = throwaway_db.database_file()
            found = _choose(source or resolve_db_path(), app_dir, folder_db)
            state.choice = (found.kind, str(found.path), found.note)
        kind, path, note = state.choice
        return Choice(kind, Path(path), note)
