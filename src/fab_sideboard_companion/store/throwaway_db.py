"""The throwaway database of the app's ``--test-db`` mode.

Owner decisions (T27): with ``--test-db`` the app runs on a new, empty
database file in its own temp folder, made ONCE per process (every rerun and
browser tab shares it), deleted when the process exits; leftover folders of
killed runs are cleaned up safely when the next one starts.

**Once per process, whatever gets re-imported.** Streamlit's source watcher
evicts changed app modules from ``sys.modules`` (every watched module, and all
``fab_sideboard_companion.*`` children when the package is on ``PYTHONPATH``),
so module state would be reset by a re-import, and ``st.cache_resource`` is
reset by the app's "Clear cache". The state therefore lives in a plain
``SimpleNamespace`` stored on the ``sys`` module (``STATE_NAME``): ``sys`` is
never re-imported, and only stdlib types are kept there, so a re-imported copy
of this module finds and uses the same state.

**In use = locked.** The running process holds an exclusive OS lock on
``LOCK_NAME`` in its folder until it exits (``msvcrt`` on Windows, ``fcntl``
elsewhere). The leftover cleanup removes a folder only when it can take that
lock itself, the folder holds nothing but the database's own files and the
lock file, and is a real directory (no symlink or junction). Files are deleted
database first: if that fails (in use on Windows), nothing else is touched.
"""

import atexit
import logging
import re
import sys
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import IO, TYPE_CHECKING

from fab_sideboard_companion.store.db import DB_FILE_NAME, dispose_engines

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

if TYPE_CHECKING:
    from collections.abc import Callable

PREFIX = "fab-sideboard-test-db-"
"""Name prefix of every throwaway folder (a direct child of the temp folder)."""
DB_NAME = DB_FILE_NAME
LOCK_NAME = "in-use.lock"
STATE_NAME = "_fab_sideboard_companion_throwaway_db"
"""Attribute of ``sys`` holding the process-wide state (see the module doc)."""

_DB_FILES = re.compile(re.escape(DB_NAME) + r"(-journal|-wal|-shm)?")
_LOG = logging.getLogger(__name__)


def new_state(
    base: Path | None = None,
    register: Callable[..., object] = atexit.register,
) -> SimpleNamespace:
    """Return fresh state: ``base`` folder (``None``: the system temp folder).

    ``register`` registers the exit cleanup (tests pass a fake).
    """
    return SimpleNamespace(
        guard=threading.Lock(),
        base=base,
        register=register,
        folder=None,
        handle=None,
    )


def _state() -> SimpleNamespace:
    found = vars(sys).setdefault(STATE_NAME, new_state())
    if not isinstance(found, SimpleNamespace):
        msg = f"sys.{STATE_NAME} is not the throwaway database state"
        raise TypeError(msg)
    return found


def _try_lock(path: Path) -> IO[bytes] | None:
    """Open ``path`` and take an exclusive, non-blocking lock; ``None`` if held."""
    handle = path.open("a+b")
    try:
        if sys.platform == "win32":
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def database_file() -> Path:
    """Return this process's throwaway database file, making it the first time.

    The first call cleans up leftover folders of killed runs in the same
    temp folder (``remove_leftovers``), makes a new folder there, locks it
    and registers its removal at exit. The file itself is created by the
    caller (``upgrade_database``).

    Raises:
        OSError: the temp folder can't be written.

    """
    state = _state()
    with state.guard:
        if state.folder is None:
            base = Path(state.base or tempfile.gettempdir())
            folder = Path(tempfile.mkdtemp(prefix=PREFIX, dir=base))
            handle = _try_lock(folder / LOCK_NAME)
            if handle is None:  # a brand-new folder: nobody else can hold it
                msg = f"Could not lock the new test database folder {folder}"
                raise OSError(msg)
            state.folder, state.handle = folder, handle
            state.register(remove_own_folder)
            remove_leftovers(base, keep=folder)
        return Path(state.folder) / DB_NAME


def _contents_are_ours(folder: Path) -> bool:
    for child in folder.iterdir():
        if child.is_symlink() or not child.is_file():
            return False
        if child.name != LOCK_NAME and not _DB_FILES.fullmatch(child.name):
            return False
    return True


def _delete_files(folder: Path, handle: IO[bytes]) -> None:
    """Delete the database files (database first), the lock file, the folder.

    Raises ``OSError`` on the first failure; the database file goes first, so
    a database still in use (Windows refuses to delete it) leaves the folder
    whole.
    """
    names = sorted(
        (child.name for child in folder.iterdir() if child.name != LOCK_NAME),
        key=lambda name: (name != DB_NAME, name),
    )
    for name in names:
        (folder / name).unlink()
    handle.close()
    (folder / LOCK_NAME).unlink(missing_ok=True)
    folder.rmdir()


def _is_candidate(child: Path, keep: Path | None) -> bool:
    return (
        child.name.startswith(PREFIX)
        and not child.is_symlink()
        and not child.is_junction()
        and child.is_dir()
        and (keep is None or child != keep)
    )


def remove_leftovers(base: Path, keep: Path | None = None) -> list[Path]:
    """Remove throwaway folders of dead runs from ``base``; return those removed.

    Only direct children of ``base`` named ``PREFIX...`` that are real
    directories (not symlinks or junctions), are not ``keep`` (this
    process's own folder), hold only the database's files and the lock file,
    and whose lock can be taken (no running ``--test-db`` app holds it). A
    folder that fails any check, or whose deletion fails, is logged and kept;
    nothing here raises.
    """
    removed: list[Path] = []
    try:
        children = sorted(base.iterdir())
    except OSError as error:
        _LOG.warning("Could not list %s for old test databases: %s", base, error)
        return removed
    for child in children:
        try:
            if not _is_candidate(child, keep) or not _contents_are_ours(child):
                continue
            handle = _try_lock(child / LOCK_NAME)
            if handle is None:
                _LOG.info("Test database %s is in use; kept", child)
                continue
            try:
                _delete_files(child, handle)
            finally:
                handle.close()
        except OSError as error:
            _LOG.warning("Could not remove the old test database %s: %s", child, error)
            continue
        removed.append(child)
    return removed


def remove_own_folder() -> None:
    """Delete this process's throwaway folder (at exit; best effort, logged).

    The database engines are disposed first: Windows can't delete an open
    SQLite file.
    """
    dispose_engines()
    state = _state()
    with state.guard:
        folder, handle = state.folder, state.handle
        if folder is None or handle is None:
            return
        try:
            _delete_files(Path(folder), handle)
        except OSError as error:
            _LOG.warning("Could not remove the test database %s: %s", folder, error)
        finally:
            handle.close()
