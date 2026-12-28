"""Tests for the review app's database choice (``services/review_db.py``).

The owner's database here is always a temp file made by ``open_library``;
git runs in temp repositories whose ``origin/main`` is a local ref.
"""

import hashlib
import importlib
import os
import shutil
import sqlite3
import subprocess
import time
from contextlib import closing
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.services import review_db
from fab_sideboard_companion.store import throwaway_db
from fab_sideboard_companion.store.db import open_library

if TYPE_CHECKING:
    from pathlib import Path

STORE = "src/fab_sideboard_companion/store"


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        [
            shutil.which("git") or "git",
            "-C",
            str(root),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            *args,
        ],
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Return a git repository whose ``origin/main`` is its first commit."""
    root = tmp_path / "repo"
    (root / STORE).mkdir(parents=True)
    (root / STORE / "db.py").write_text("x = 1\n")
    (root / STORE / "store_x.py").write_text("y = 1\n")
    (root / "other.py").write_text("z = 1\n")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "first")
    _git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    return root


@pytest.fixture
def owner_db(tmp_path: Path) -> Path:
    path = tmp_path / "owner folder" / "library.db"
    path.parent.mkdir()
    open_library(path)
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("CREATE TABLE marker (name TEXT)")
        connection.execute("INSERT INTO marker VALUES ('owner')")
        connection.commit()
    return path


def _digest(path: Path) -> tuple[str, float]:
    return hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime


def _markers(path: Path) -> list[str]:
    with closing(sqlite3.connect(path)) as connection:
        rows = connection.execute("SELECT name FROM marker").fetchall()
    return [name for (name,) in rows]


# --- changed_database_code ------------------------------------------------------


def test_nothing_changed(repo: Path) -> None:
    assert review_db.changed_database_code(repo) == []


def test_other_folders_and_similar_names_do_not_count(repo: Path) -> None:
    (repo / "other.py").write_text("z = 2\n")
    (repo / "src/fab_sideboard_companion/store_extra.py").write_text("")
    assert review_db.changed_database_code(repo) == []


def test_uncommitted_change_counts(repo: Path) -> None:
    (repo / STORE / "db.py").write_text("x = 2\n")
    assert review_db.changed_database_code(repo) == [f"{STORE}/db.py"]


def test_untracked_file_counts(repo: Path) -> None:
    (repo / STORE / "new.py").write_text("")
    assert review_db.changed_database_code(repo) == [f"{STORE}/new.py"]


def test_committed_staged_and_deleted_count(repo: Path) -> None:
    (repo / STORE / "db.py").write_text("x = 3\n")
    _git(repo, "commit", "-q", "-am", "change")
    (repo / STORE / "store_x.py").unlink()
    _git(repo, "add", "-A")
    assert review_db.changed_database_code(repo) == [
        f"{STORE}/db.py",
        f"{STORE}/store_x.py",
    ]


def test_a_file_moved_out_of_the_folder_counts(repo: Path) -> None:
    _git(repo, "mv", f"{STORE}/db.py", "moved.py")
    assert f"{STORE}/db.py" in review_db.changed_database_code(repo)


def test_works_from_a_subfolder(repo: Path) -> None:
    (repo / STORE / "db.py").write_text("x = 2\n")
    assert review_db.changed_database_code(repo / STORE) == [f"{STORE}/db.py"]


def test_no_base_ref_fails(repo: Path) -> None:
    _git(repo, "update-ref", "-d", "refs/remotes/origin/main")
    with pytest.raises(OSError, match="git diff failed"):
        review_db.changed_database_code(repo)


# --- copy_database --------------------------------------------------------------


def test_copy_has_the_source_content_and_leaves_it_alone(
    owner_db: Path, tmp_path: Path
) -> None:
    before = _digest(owner_db)
    target = tmp_path / "copy.db"
    review_db.copy_database(owner_db, target)  # the path holds a space
    assert _markers(target) == ["owner"]
    assert _digest(owner_db) == before
    assert not list(tmp_path.glob("*-journal"))


def test_failed_copy_leaves_no_file(tmp_path: Path) -> None:
    broken = tmp_path / "broken.db"
    broken.write_bytes(b"not a database" * 100)
    with pytest.raises(sqlite3.Error):
        review_db.copy_database(broken, tmp_path / "copy.db")
    assert not (tmp_path / "copy.db").exists()
    assert not (tmp_path / "copy.db-journal").exists()


# --- review_choice --------------------------------------------------------------


def test_copy_when_no_database_code_changed(repo: Path, owner_db: Path) -> None:
    before = _digest(owner_db)
    choice = review_db.review_choice(repo, owner_db)
    assert choice.kind == review_db.COPY
    assert choice.note is None
    assert choice.path != owner_db
    assert choice.path.parent.name.startswith(throwaway_db.PREFIX)
    assert _markers(choice.path) == ["owner"]
    assert _digest(owner_db) == before


def test_the_copy_of_an_old_library_is_updated_alone(
    repo: Path, owner_db: Path
) -> None:
    with closing(sqlite3.connect(owner_db)) as connection:
        connection.execute("DROP TABLE combinedtagrow")
        connection.commit()
    before = _digest(owner_db)
    choice = review_db.review_choice(repo, owner_db)
    assert choice.kind == review_db.COPY
    with closing(sqlite3.connect(choice.path)) as connection:
        assert connection.execute("SELECT * FROM combinedtagrow").fetchall() == []
    assert _digest(owner_db) == before


def test_choice_is_made_once(repo: Path, owner_db: Path) -> None:
    first = review_db.review_choice(repo, owner_db)
    (repo / STORE / "db.py").write_text("x = 2\n")  # no second git run
    owner_db.unlink()
    assert review_db.review_choice(repo, owner_db) == first
    assert _markers(first.path) == ["owner"]


def test_choice_survives_a_reimport(repo: Path, owner_db: Path) -> None:
    """A module imported again: no second copy, no second git run."""
    first = review_db.review_choice(repo, owner_db)
    (repo / STORE / "db.py").write_text("x = 2\n")
    owner_db.unlink()
    again = importlib.reload(review_db)
    second = again.review_choice(repo, owner_db)  # a new class: compare fields
    assert (second.kind, second.path, second.note) == (
        first.kind,
        first.path,
        first.note,
    )


def test_a_folder_killed_during_the_copy_is_cleaned_up(tmp_path: Path) -> None:
    folder = tmp_path / f"{throwaway_db.PREFIX}x"
    folder.mkdir()
    (folder / throwaway_db.LOCK_NAME).write_bytes(b"")
    (folder / f"{throwaway_db.DB_NAME}-journal").write_bytes(b"partial")
    old = time.time() - 2 * throwaway_db.GRACE_SECONDS
    os.utime(folder, (old, old))
    assert throwaway_db.remove_leftovers(tmp_path) == [folder]


@pytest.mark.parametrize("case", ["code", "missing", "git", "broken"])
def test_falls_back_to_an_empty_test_database(
    repo: Path, owner_db: Path, tmp_path: Path, case: str
) -> None:
    source = owner_db
    if case == "code":
        (repo / STORE / "db.py").write_text("x = 2\n")
    elif case == "missing":
        source = tmp_path / "none.db"
    elif case == "git":
        _git(repo, "update-ref", "-d", "refs/remotes/origin/main")
    else:
        source = tmp_path / "broken.db"
        source.write_bytes(b"not a database" * 100)
    choice = review_db.review_choice(repo, source)
    assert choice.kind == review_db.TEST
    assert choice.note is not None
    assert choice.note.startswith("Your database was not used:")
    assert choice.path.parent.name.startswith(throwaway_db.PREFIX)
    assert not choice.path.exists()  # no partial copy; the app creates it empty


def test_a_copy_the_branch_cant_open_falls_back(
    repo: Path, owner_db: Path, tmp_path: Path
) -> None:
    source = tmp_path / "older.db"
    shutil.copy(owner_db, source)
    with closing(sqlite3.connect(source)) as connection:
        connection.execute("ALTER TABLE deck DROP COLUMN fabrary_name")
        connection.commit()
    choice = review_db.review_choice(repo, source)
    assert choice.kind == review_db.TEST
    assert "could not be copied (it lacks deck.fabrary_name)" in (choice.note or "")
    assert not choice.path.exists()
