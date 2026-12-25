"""Point WeasyPrint at the project-local Pango libraries on Windows.

``fetch/pango.py`` installs them into ``.tools/`` (``paths.tools_dir``). Call
``configure_weasyprint`` before every ``import weasyprint``. Standard library
only: this module must not import WeasyPrint.
"""

import os
import sys
from pathlib import Path

from fab_sideboard_companion.paths import tools_dir

DLL_SUBDIR = Path(".tools", "msys64", "ucrt64", "bin")
"""Where the DLLs are, below the folder that holds ``.tools/``."""
DLL_VARIABLE = "WEASYPRINT_DLL_DIRECTORIES"
PANGO_DLL = "libpango-1.0-0.dll"
"""The DLL that shows a folder holds a Pango install."""


def find_dll_directory(start: Path) -> Path | None:
    """Return the DLL folder below ``start`` or its nearest ancestor, if any.

    Only a folder holding Pango counts: a failed setup leaves an empty one.

    Every ancestor is searched on purpose: an issue worktree
    (``.agents/worktrees/<n>/``) finds the main checkout's ``.tools/``.
    """
    for folder in (start, *start.parents):
        candidate = folder / DLL_SUBDIR
        if (candidate / PANGO_DLL).is_file():
            return candidate
    # Installed (no checkout above): the user data folder's tools.
    candidate = tools_dir() / DLL_SUBDIR.relative_to(DLL_SUBDIR.parts[0])
    if (candidate / PANGO_DLL).is_file():
        return candidate
    return None


HOMEBREW_LIBRARIES = (Path("/opt/homebrew/lib"), Path("/usr/local/lib"))
"""Where Homebrew puts Pango on Apple Silicon and on Intel Macs."""
MAC_VARIABLE = "DYLD_FALLBACK_LIBRARY_PATH"
PANGO_DYLIB = "libpango-1.0.0.dylib"


def _configure_macos() -> None:
    """Let ``dlopen`` find Homebrew's Pango (not on its default search path).

    Untested on macOS by the agents (owner decision: the owner checks it).
    """
    for folder in HOMEBREW_LIBRARIES:
        if (folder / PANGO_DYLIB).is_file():
            current = os.environ.get(MAC_VARIABLE, "")
            if str(folder) not in current.split(os.pathsep):
                parts = [str(folder), *([current] if current else [])]
                os.environ[MAC_VARIABLE] = os.pathsep.join(parts)
            return


def configure_weasyprint() -> None:
    """Tell WeasyPrint where its libraries are (Windows tools folder, Homebrew).

    Sets ``WEASYPRINT_DLL_DIRECTORIES`` and puts its folders first on this
    process's ``PATH``: cffi looks up a library name without a dot (such as
    ``harfbuzz``) on ``PATH`` only, so another program's ``harfbuzz.dll`` there
    would be loaded next to Pango's and crash the rendering.

    A variable that is already set wins, and its folders go on ``PATH`` too
    (absolute ones, as WeasyPrint uses only those). Without a DLL folder nothing
    changes, and WeasyPrint raises its own error when imported.
    """
    if sys.platform == "darwin":
        _configure_macos()
        return
    if sys.platform != "win32":
        return
    if DLL_VARIABLE not in os.environ:
        directory = find_dll_directory(Path(__file__).resolve().parent)
        if directory is None:
            return
        os.environ[DLL_VARIABLE] = str(directory)
    listed = os.environ[DLL_VARIABLE].split(os.pathsep)
    folders = [folder for folder in listed if Path(folder).is_absolute()]
    path = os.environ.get("PATH", "").split(os.pathsep)
    if path[: len(folders)] != folders:  # called before every import
        os.environ["PATH"] = os.pathsep.join([*folders, *path])
