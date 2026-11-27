"""Browser screenshots of the app for the agent UI check.

``install`` downloads the headless Chromium pinned by the locked Playwright
version into the main checkout's git-ignored ``.tools/ms-playwright/``, which
issue worktrees share (``PLAYWRIGHT_BROWSERS_PATH``, when set, names another
folder). Run it once with
``uv run python scripts/ui_screenshots.py install``.
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

BROWSERS_VARIABLE = "PLAYWRIGHT_BROWSERS_PATH"
BROWSERS_SUBDIR = Path(".tools", "ms-playwright")
"""Where the browser is, below the main checkout."""
BROWSER = "chromium-headless-shell"
BROWSER_PATTERN = "chromium_headless_shell-*"
"""The folder Playwright makes for ``BROWSER``, one per build."""
INSTALL_COMMAND = "uv run python scripts/ui_screenshots.py install"
SCRIPT_DIR = Path(__file__).resolve().parent


class CheckoutError(Exception):
    """There is no main checkout to hold the browser."""


def run_command(args: list[str], env: dict[str, str]) -> int:
    """Run ``args`` with ``env``, output inherited; return the exit code."""
    return subprocess.run(args, env=env, check=False).returncode


def checkout_root(start: Path) -> Path | None:
    """Return the nearest of ``start`` and its ancestors that is a main checkout.

    Its ``.git`` is a directory; an issue worktree's ``.git`` is a file, so a
    worktree below the main checkout finds that one.
    """
    for folder in (start, *start.parents):
        if (folder / ".git").is_dir():
            return folder
    return None


def browsers_path(start: Path, environ: Mapping[str, str]) -> Path:
    """Return the browser folder: from ``environ``, else the main checkout's.

    Raise ``CheckoutError`` when neither exists.
    """
    if value := environ.get(BROWSERS_VARIABLE):
        return Path(value)
    root = checkout_root(start)
    if root is None:
        msg = (
            f"no main checkout (a folder with a .git directory) at or above {start}; "
            f"set {BROWSERS_VARIABLE} to the browser folder"
        )
        raise CheckoutError(msg)
    return root / BROWSERS_SUBDIR


def browser_installed(path: Path) -> bool:
    """Return whether ``path`` holds an installed headless Chromium."""
    return any(folder.is_dir() for folder in path.glob(BROWSER_PATTERN))


def missing_browser_message(path: Path) -> str:
    """Say that ``path`` has no usable browser and how to install it."""
    return f"no browser in {path}; install it with: {INSTALL_COMMAND}"


def mark_tools_folder(directory: Path) -> None:
    """Give a new or empty ``.tools/`` its self-ignoring ``.gitignore``.

    ``setup_pango.py`` refuses a ``.tools/`` that holds files but not this
    marker, so a browser installed first must not leave it out.
    """
    if directory.is_dir() and any(directory.iterdir()):
        return
    directory.mkdir(parents=True, exist_ok=True)
    (directory / ".gitignore").write_text("*\n", encoding="utf-8")


def install(
    path: Path, *, force: bool, run: Callable[[list[str], dict[str, str]], int]
) -> int:
    """Install the browser into ``path``; return Playwright's exit code."""
    args = [sys.executable, "-m", "playwright", "install", BROWSER]
    if force:
        args.append("--force")
    code = run(args, {**os.environ, BROWSERS_VARIABLE: str(path)})
    if code != 0:
        sys.stderr.write(
            f"ui_screenshots: playwright install failed with exit code {code}\n"
        )
        return code
    sys.stdout.write(f"The browser is installed in {path}\n")
    return 0


def main(
    argv: list[str] | None = None,
    *,
    run: Callable[[list[str], dict[str, str]], int] = run_command,
) -> int:
    """Run a command; return a process exit code."""
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    install_parser = commands.add_parser("install", help="install the browser")
    install_parser.add_argument("--force", action="store_true", help="reinstall")
    args = parser.parse_args(argv)
    try:
        path = browsers_path(SCRIPT_DIR, os.environ)
    except CheckoutError as error:
        sys.stderr.write(f"ui_screenshots: {error}\n")
        return 2
    if not os.environ.get(BROWSERS_VARIABLE):
        mark_tools_folder(path.parent)
    return install(path, force=args.force, run=run)


if __name__ == "__main__":
    sys.exit(main())
