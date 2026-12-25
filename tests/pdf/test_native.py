"""Tests for finding the project-local Pango and handing it to WeasyPrint."""

import os
import sys
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.pdf import native

if TYPE_CHECKING:
    from pathlib import Path


def _found(
    monkeypatch: pytest.MonkeyPatch, directory: Path | None, platform: str
) -> None:
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(native, "find_dll_directory", lambda _start: directory)
    # Set first, so monkeypatch also undoes what the code under test sets.
    monkeypatch.setenv(native.DLL_VARIABLE, "")
    monkeypatch.delenv(native.DLL_VARIABLE)
    monkeypatch.setenv("PATH", "other")


def test_finds_dll_directory_in_an_ancestor(tmp_path: Path) -> None:
    dlls = tmp_path / "root" / native.DLL_SUBDIR
    dlls.mkdir(parents=True)
    (dlls / native.PANGO_DLL).write_bytes(b"stub")
    start = tmp_path / "root" / "a" / "b" / "c"
    start.mkdir(parents=True)
    assert native.find_dll_directory(start) == dlls


def test_incomplete_install_does_not_shadow_an_ancestor(tmp_path: Path) -> None:
    dlls = tmp_path / native.DLL_SUBDIR
    dlls.mkdir(parents=True)
    (dlls / native.PANGO_DLL).write_bytes(b"stub")
    worktree = tmp_path / "worktree"
    (worktree / native.DLL_SUBDIR).mkdir(parents=True)  # what a failed setup leaves
    assert native.find_dll_directory(worktree) == dlls


def test_no_dll_directory_gives_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The real folder name may exist above tmp_path: look for another one.
    monkeypatch.setattr(native, "DLL_SUBDIR", native.DLL_SUBDIR / "no-such-folder")
    assert native.find_dll_directory(tmp_path) is None


def test_finds_the_installed_apps_tools_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tools = tmp_path / "user" / ".tools"
    dlls = tools / native.DLL_SUBDIR.relative_to(native.DLL_SUBDIR.parts[0])
    dlls.mkdir(parents=True)
    monkeypatch.setattr(native, "tools_dir", lambda: tools)
    # Looked up from a folder with no `.tools` above it: only the fallback can find it.
    monkeypatch.setattr(native, "DLL_SUBDIR", native.DLL_SUBDIR)
    assert native.find_dll_directory(tmp_path / "site-packages") is None
    (dlls / native.PANGO_DLL).write_bytes(b"stub")
    assert native.find_dll_directory(tmp_path / "site-packages") == dlls


def test_configure_sets_variable_on_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _found(monkeypatch, tmp_path, "win32")
    native.configure_weasyprint()
    native.configure_weasyprint()
    assert os.environ[native.DLL_VARIABLE] == str(tmp_path)
    # First on PATH, once: ahead of any other program's harfbuzz.dll.
    assert os.environ["PATH"] == f"{tmp_path}{os.pathsep}other"


def test_configure_changes_nothing_without_a_dll_folder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _found(monkeypatch, None, "win32")
    native.configure_weasyprint()
    assert native.DLL_VARIABLE not in os.environ
    assert os.environ["PATH"] == "other"


def test_configure_keeps_existing_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _found(monkeypatch, tmp_path, "win32")
    monkeypatch.setenv(native.DLL_VARIABLE, "elsewhere")
    native.configure_weasyprint()
    assert os.environ[native.DLL_VARIABLE] == "elsewhere"
    assert os.environ["PATH"] == "other"


def test_configure_puts_existing_folders_on_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _found(monkeypatch, None, "win32")
    folders = [str(tmp_path / "one"), str(tmp_path / "two")]
    preset = os.pathsep.join([*folders, "relative", ""])
    monkeypatch.setenv(native.DLL_VARIABLE, preset)
    native.configure_weasyprint()
    native.configure_weasyprint()
    assert os.environ[native.DLL_VARIABLE] == preset
    assert os.environ["PATH"] == os.pathsep.join([*folders, "other"])


def test_configure_does_nothing_off_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _found(monkeypatch, tmp_path, "linux")
    native.configure_weasyprint()
    assert native.DLL_VARIABLE not in os.environ
    assert os.environ["PATH"] == "other"


@pytest.mark.slow
def test_weasyprint_renders() -> None:
    # Fails, not skips, without Pango (owner decision).
    native.configure_weasyprint()
    import weasyprint

    pdf = weasyprint.HTML(string="<p>x</p>").write_pdf()
    assert pdf is not None
    assert pdf.startswith(b"%PDF")
