"""Point WeasyPrint at the project-local Pango libraries on Windows.

``scripts/setup_pango.py`` installs them into ``.tools/``. Call
``configure_weasyprint`` before every ``import weasyprint``. Standard library
only: this module must not import WeasyPrint.
"""

import os
import sys
from pathlib import Path

DLL_SUBDIR = Path(".tools", "msys64", "ucrt64", "bin")
"""Where the DLLs are, below the folder that holds ``.tools/``."""
DLL_VARIABLE = "WEASYPRINT_DLL_DIRECTORIES"
PANGO_DLL = "libpango-1.0-0.dll"
"""The DLL that shows a folder holds a Pango install."""


def find_dll_directory(start: Path) -> Path | None:
    """Return the DLL folder below ``start`` or its nearest ancestor, if any.

    Only a folder holding Pango counts: a failed setup leaves an empty one.

    Every ancestor is searched on purpose: an issue worktree
    (``.claude/worktrees/<n>/``) finds the main checkout's ``.tools/``.
    """
    for folder in (start, *start.parents):
        candidate = folder / DLL_SUBDIR
        if (candidate / PANGO_DLL).is_file():
            return candidate
    return None


def configure_weasyprint() -> None:
    """On Windows, tell WeasyPrint where the project-local DLLs are.

    Sets ``WEASYPRINT_DLL_DIRECTORIES`` and puts the folder first on this
    process's ``PATH``: cffi looks up a library name without a dot (such as
    ``harfbuzz``) on ``PATH`` only, so another program's ``harfbuzz.dll`` there
    would be loaded next to Pango's and crash the rendering.

    A variable that is already set wins. Without a DLL folder nothing changes,
    and WeasyPrint raises its own error when imported.
    """
    if sys.platform != "win32" or DLL_VARIABLE in os.environ:
        return
    directory = find_dll_directory(Path(__file__).resolve().parent)
    if directory is not None:
        os.environ[DLL_VARIABLE] = str(directory)
        os.environ["PATH"] = f"{directory}{os.pathsep}{os.environ.get('PATH', '')}"
