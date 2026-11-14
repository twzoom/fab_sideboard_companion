"""Tests for the ``--test-db`` throwaway database (``store/throwaway_db.py``)."""

import os
import sqlite3
import sys
import time
from contextlib import closing
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.store import throwaway_db
from fab_sideboard_companion.store.throwaway_db import (
    DB_NAME,
    LOCK_NAME,
    PREFIX,
    database_file,
    remove_leftovers,
    remove_own_folder,
)

if TYPE_CHECKING:
    from pathlib import Path
    from types import SimpleNamespace


def age(folder: Path) -> Path:
    """Make ``folder`` older than the cleanup's grace period."""
    old = time.time() - throwaway_db.GRACE_SECONDS - 60
    os.utime(folder, (old, old))
    return folder


def leftover(base: Path, name: str = "dead", *files: str) -> Path:
    """Make a throwaway folder as a killed run leaves it (old enough to clean)."""
    folder = base / f"{PREFIX}{name}"
    folder.mkdir()
    for file in files or (DB_NAME, f"{DB_NAME}-journal", LOCK_NAME):
        (folder / file).write_bytes(b"x")
    return age(folder)


def test_database_file_is_made_once(
    throwaway_state: SimpleNamespace, tmp_path: Path
) -> None:
    path = database_file()
    assert path.name == DB_NAME
    assert path.parent.parent == tmp_path
    assert path.parent.name.startswith(PREFIX)
    assert (path.parent / LOCK_NAME).exists()
    assert database_file() == path
    assert throwaway_state.calls == [remove_own_folder]


def test_state_lives_on_sys(throwaway_state: SimpleNamespace) -> None:
    """Module re-imports find it: ``sys`` is never re-imported."""
    assert getattr(sys, throwaway_db.STATE_NAME) is throwaway_state


def test_own_folder_is_locked_and_kept(
    throwaway_state: SimpleNamespace, tmp_path: Path
) -> None:
    own = database_file().parent
    assert remove_leftovers(tmp_path) == []  # its lock is held
    assert own.exists()
    assert remove_leftovers(tmp_path, keep=own) == []


def test_start_removes_leftovers_of_dead_runs(
    throwaway_state: SimpleNamespace, tmp_path: Path
) -> None:
    dead = leftover(tmp_path)
    no_lock = leftover(tmp_path, "old", DB_NAME, f"{DB_NAME}-wal", f"{DB_NAME}-shm")
    empty = leftover(tmp_path, "empty", LOCK_NAME)
    own = database_file().parent
    assert not dead.exists()
    assert not no_lock.exists()
    assert not empty.exists()
    assert own.exists()


def test_folders_that_are_not_ours_are_kept(tmp_path: Path) -> None:
    foreign = leftover(tmp_path, "foreign", DB_NAME, "notes.txt")
    nested = leftover(tmp_path, "nested", DB_NAME)
    (nested / "sub").mkdir()
    other_name = tmp_path / "fab-sideboard-other"
    other_name.mkdir()
    (other_name / DB_NAME).write_bytes(b"x")
    a_file = tmp_path / f"{PREFIX}file"
    a_file.write_bytes(b"x")
    assert remove_leftovers(tmp_path) == []
    for kept in (foreign / "notes.txt", nested / "sub", other_name, a_file):
        assert kept.exists()


def test_folder_in_use_is_kept(tmp_path: Path) -> None:
    """Another running --test-db app holds the lock."""
    busy = leftover(tmp_path, "busy")
    handle = throwaway_db._try_lock(busy / LOCK_NAME)
    assert handle is not None
    try:
        assert remove_leftovers(tmp_path) == []
        assert sorted(p.name for p in busy.iterdir()) == sorted(
            [DB_NAME, f"{DB_NAME}-journal", LOCK_NAME]
        )
    finally:
        handle.close()
    age(busy)
    assert remove_leftovers(tmp_path) == [busy]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows locks open files")
def test_open_database_is_kept_whole(tmp_path: Path) -> None:
    """A DB another process has open can't be deleted: nothing is touched."""
    folder = leftover(tmp_path, "open", LOCK_NAME)
    with closing(sqlite3.connect(folder / DB_NAME)) as connection:
        connection.execute("CREATE TABLE t (x)")
        connection.commit()
        (folder / f"{DB_NAME}-wal").write_bytes(b"x")  # after SQLite's own files
        assert remove_leftovers(tmp_path) == []
        assert (folder / DB_NAME).exists()
        assert (folder / f"{DB_NAME}-wal").exists()
        assert (folder / LOCK_NAME).exists()


def test_symlink_is_kept(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.mkdir()
    (target / DB_NAME).write_bytes(b"x")
    link = tmp_path / f"{PREFIX}link"
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("this system can't create a symlink here")
    assert remove_leftovers(tmp_path) == []
    assert (target / DB_NAME).exists()
    assert link.is_symlink()


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are Windows-only")
def test_junction_is_kept(tmp_path: Path) -> None:
    winapi = pytest.importorskip("_winapi")  # Windows-only: makes a junction
    target = tmp_path / "target"
    target.mkdir()
    (target / DB_NAME).write_bytes(b"x")
    junction = tmp_path / f"{PREFIX}junction"
    winapi.CreateJunction(str(target), str(junction))
    assert junction.is_junction()
    assert remove_leftovers(tmp_path) == []
    assert (target / DB_NAME).exists()


def test_unreadable_base_is_logged(tmp_path: Path) -> None:
    assert remove_leftovers(tmp_path / "missing") == []


def test_remove_own_folder(throwaway_state: SimpleNamespace) -> None:
    folder = database_file().parent
    (folder / DB_NAME).write_bytes(b"x")
    remove_own_folder()
    assert not folder.exists()
    remove_own_folder()  # again: nothing left to do


def test_no_folder_no_cleanup(throwaway_state: SimpleNamespace) -> None:
    remove_own_folder()
    assert throwaway_state.calls == []


# --- Post-approval nits: start race, re-check, backups ----------------------------


def test_young_folder_is_kept(tmp_path: Path) -> None:
    """A starting run's new folder may not be locked yet (two starts at once)."""
    young = tmp_path / f"{PREFIX}starting"
    young.mkdir()
    assert remove_leftovers(tmp_path) == []
    assert young.exists()
    assert remove_leftovers(tmp_path) == []
    assert remove_leftovers(tmp_path, keep=None) == []
    age(young)
    assert remove_leftovers(tmp_path) == [young]


def test_new_folder_is_made_again_when_it_vanished(
    throwaway_state: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_lock = throwaway_db._try_lock
    tries: list[Path] = []

    def flaky(path: Path) -> object:
        tries.append(path)
        if len(tries) == 1:
            path.parent.rmdir()  # another start's cleanup got there first
            raise FileNotFoundError(path)
        if len(tries) == 2:
            return None  # or locked it
        return real_lock(path)

    monkeypatch.setattr(throwaway_db, "_try_lock", flaky)
    path = database_file()
    assert len(tries) == 3
    assert path.parent == tries[-1].parent
    assert (path.parent / LOCK_NAME).exists()


def test_no_folder_after_all_attempts_is_an_error(
    throwaway_state: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(throwaway_db, "_try_lock", lambda _path: None)
    with pytest.raises(OSError, match="Could not make a test database folder"):
        database_file()
    assert throwaway_state.folder is None
    assert throwaway_state.calls == []


def test_contents_are_checked_again_once_locked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = leftover(tmp_path, "changing")
    real_lock = throwaway_db._try_lock

    def lock_then_add(path: Path) -> object:
        handle = real_lock(path)
        (folder / "notes.txt").write_text("arrived late", encoding="utf-8")
        return handle

    monkeypatch.setattr(throwaway_db, "_try_lock", lock_then_add)
    assert remove_leftovers(tmp_path) == []
    assert (folder / DB_NAME).exists()
    assert (folder / "notes.txt").exists()


def test_backups_count_as_the_databases_files(tmp_path: Path) -> None:
    """An upgrade (after "Clear cache") can leave a backup next to the DB."""
    backup = f"{DB_NAME}.20261114T010203123456Z.bak"
    numbered = f"{DB_NAME}.20261114T010203123456Z-2.bak"
    dead = leftover(tmp_path, "upgraded", DB_NAME, backup, numbered, LOCK_NAME)
    odd = leftover(tmp_path, "odd", DB_NAME, f"{DB_NAME}.old.bak", LOCK_NAME)
    assert remove_leftovers(tmp_path) == [dead]
    assert (odd / f"{DB_NAME}.old.bak").exists()
