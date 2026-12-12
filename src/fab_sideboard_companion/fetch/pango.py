"""Install the Pango libraries WeasyPrint needs on Windows into ``.tools/``.

Downloads a pinned portable MSYS2 base archive from repo.msys2.org, checks it
against the SHA-256 pinned here, unpacks it into ``.tools/msys64/``, updates
it and installs Pango with its ``pacman``. Nothing is installed system-wide,
and the PDF renderer finds the folder on its own (``pdf/native.py``).
Run it with ``uv run python scripts/setup_pango.py``, ``fab-sideboard setup-pdf`` or
in process (the app's "Install PDF support", with progress); Linux and macOS use the
system packages instead.

The download is untrusted data: nothing is unpacked unless the hash matches.
The pinned archive's GPG signature was verified against the MSYS2 installer
key (https://www.msys2.org/docs/installer/) before its hash was pinned; verify
it again before moving the pin. Package versions are not pinned: ``pacman``
checks the repository signatures itself.
"""

import argparse
import hashlib
import os
import shutil
import stat
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import TYPE_CHECKING

import httpx

from fab_sideboard_companion.paths import tools_dir
from fab_sideboard_companion.pdf.native import DLL_SUBDIR, PANGO_DLL

if TYPE_CHECKING:
    from collections.abc import Callable

ARCHIVE = "msys2-base-x86_64-20261120.tar.xz"
URL = "https://repo.msys2.org/distrib/x86_64/" + ARCHIVE
SHA256 = "bd267f65e3656706d5e3b27d4f7d6c498e8ee3a54fcc3be200b7079bfc01f74a"
PACKAGE = "mingw-w64-ucrt-x86_64-pango"
TIMEOUT = httpx.Timeout(30.0, read=120.0)
DEFAULT_DIR = tools_dir()
DLL_DIR = DLL_SUBDIR.relative_to(DLL_SUBDIR.parts[0])
"""The DLL folder below the install folder."""
MARKER = "*\n"
"""The install folder's ``.gitignore``: ignores itself and marks it as ours."""
STEPS = (
    ("first run (keyring setup)", "true"),
    ("system update, first pass", "pacman -Syuu --noconfirm"),
    ("system update, second pass", "pacman -Syuu --noconfirm"),
    ("Pango install", f"pacman -S --noconfirm --needed {PACKAGE}"),
)
"""What runs in the new MSYS2: (name, bash command), in order."""


type Progress = Callable[[str, int | None, int | None], None]
"""Gets a stage's text and, when known, its step and the number of steps."""


def _no_progress(_stage: str, _step: int | None, _total: int | None) -> None:
    """Ignore the progress (the command line prints its own lines)."""


class SetupError(Exception):
    """A step of the setup failed."""


def download(url: str, target: Path) -> None:
    """Stream the body of ``url`` into ``target``; raise ``SetupError``."""
    try:
        with (
            httpx.Client(timeout=TIMEOUT, follow_redirects=True) as client,
            client.stream("GET", url) as response,
        ):
            response.raise_for_status()
            with target.open("wb") as file:
                for chunk in response.iter_bytes():
                    file.write(chunk)
    except (httpx.HTTPError, OSError) as error:
        msg = f"could not download {url}: {error}"
        raise SetupError(msg) from error


def run_command(args: list[str], env: dict[str, str], log: Path | None = None) -> int:
    """Run ``args`` with ``env``; return the exit code.

    The output is inherited, or appended to the file ``log``; never captured
    in a pipe: MSYS2's lingering ``gpg-agent`` keeps pipes open, which would
    hang the run.
    """
    if log is None:
        return subprocess.run(args, env=env, check=False).returncode
    with log.open("ab") as file:
        return subprocess.run(
            args, env=env, check=False, stdout=file, stderr=subprocess.STDOUT
        ).returncode


def verify(path: Path) -> None:
    """Delete ``path`` and raise ``SetupError`` unless it has the pinned hash."""
    with path.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    if digest != SHA256:
        path.unlink()
        msg = f"SHA-256 mismatch for {path.name}: expected {SHA256}, got {digest}"
        raise SetupError(msg)


def extract(archive: Path, directory: Path) -> None:
    """Unpack ``archive`` into ``directory``, refusing unsafe members."""
    try:
        with tarfile.open(archive, "r:xz") as tar:
            tar.extractall(directory, filter="data")
    except (tarfile.TarError, OSError) as error:
        msg = f"could not extract {archive.name}: {error}"
        raise SetupError(msg) from error


def _retry_writable(
    function: Callable[[str], object], path: str, error: BaseException
) -> None:
    """``rmtree`` error handler: make a read-only file writable and try again.

    Windows refuses to delete read-only files, and MSYS2 unpacks many.
    """
    if not isinstance(error, PermissionError):
        raise error
    Path(path).chmod(stat.S_IWRITE)
    function(path)


def remove_install(msys: Path) -> None:
    """Delete an earlier (complete or partial) MSYS2 folder, if there is one."""
    if not msys.exists():
        return
    try:
        shutil.rmtree(msys, onexc=_retry_writable)
    except OSError as error:
        msg = f"could not remove {msys} (close running MSYS2 programs): {error}"
        raise SetupError(msg) from error


def check_folder(directory: Path) -> None:
    """Raise ``SetupError`` unless ``directory`` is new, empty or made by us.

    The setup writes a ``.gitignore`` there and removes an old ``msys64/``, so
    it must never run in a folder that holds anything else.
    """
    if not directory.exists():
        return
    marker = directory / ".gitignore"
    if directory.is_dir() and (
        not any(directory.iterdir())
        or (marker.is_file() and marker.read_bytes().splitlines() == [b"*"])
    ):
        return
    msg = (
        f"refusing to install into {directory}: it is not empty and was not made "
        "by this script (name a new or empty folder)"
    )
    raise SetupError(msg)


def run_steps(
    msys: Path,
    run: Callable[[list[str], dict[str, str]], int],
    progress: Progress = _no_progress,
) -> None:
    """Initialize and update the MSYS2 in ``msys``, then install Pango.

    ``progress`` gets each step's name, its number and the number of steps.
    """
    bash = str(msys / "usr" / "bin" / "bash.exe")
    # Without HOME, MSYS2 uses its own /home folder: its first-start setup
    # (the pacman keyring) runs only while that is missing, and the user's own
    # home folder is left alone. Windows ignores the case of variable names.
    env = {k: v for k, v in os.environ.items() if k.upper() != "HOME"}
    env |= {"MSYSTEM": "UCRT64", "CHERE_INVOKING": "1"}
    for number, (name, command) in enumerate(STEPS, start=1):
        progress(f"Installing PDF support: {name}", number, len(STEPS))
        sys.stdout.write(f"setup_pango: {name}\n")
        sys.stdout.flush()
        try:
            code = run([bash, "--login", "-c", command], env)
        except OSError as error:
            msg = f"step '{name}' could not start: {error}"
            raise SetupError(msg) from error
        if code != 0:
            msg = f"step '{name}' failed with exit code {code}"
            raise SetupError(msg)


def setup(
    directory: Path,
    *,
    force: bool,
    get: Callable[[str, Path], None],
    run: Callable[[list[str], dict[str, str]], int],
    progress: Progress = _no_progress,
) -> None:
    """Make sure Pango is installed below ``directory``."""
    check_folder(directory)
    directory.mkdir(parents=True, exist_ok=True)
    # Self-ignoring: git, ruff and typos skip the folder in any checkout.
    (directory / ".gitignore").write_text(MARKER, encoding="utf-8")
    dlls = directory / DLL_DIR
    if (dlls / PANGO_DLL).exists() and not force:
        sys.stdout.write(f"Pango is already installed in {dlls} (--force reinstalls)\n")
        return
    downloads = directory / "downloads"
    downloads.mkdir(exist_ok=True)
    archive = downloads / ARCHIVE
    sys.stdout.write(f"setup_pango: downloading {URL}\n")
    sys.stdout.flush()
    progress("Downloading the PDF libraries (about 50 MB)", None, None)
    get(URL, archive)
    progress("Checking the download", None, None)
    verify(archive)
    msys = directory / "msys64"
    remove_install(msys)
    progress("Unpacking the PDF libraries", None, None)
    sys.stdout.write(f"setup_pango: extracting into {directory}\n")
    sys.stdout.flush()
    extract(archive, directory)
    archive.unlink()
    run_steps(msys, run, progress)
    sys.stdout.write(
        f"Pango is installed: {dlls}\nThe PDF renderer finds it on its own "
        "(fab_sideboard_companion/pdf/native.py).\n"
    )


def main(
    argv: list[str] | None = None,
    *,
    get: Callable[[str, Path], None] = download,
    run: Callable[[list[str], dict[str, str]], int] = run_command,
) -> int:
    """Run the setup; return a process exit code."""
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument(
        "--dir",
        type=Path,
        default=DEFAULT_DIR,
        help="install folder (default: the app's .tools folder, see paths.py)",
    )
    parser.add_argument("--force", action="store_true", help="reinstall")
    args = parser.parse_args(argv)
    if sys.platform != "win32":
        sys.stdout.write(
            "Only Windows needs this. Linux and macOS use the system packages "
            "(see WeasyPrint's installation docs; CI: sudo apt-get install -y "
            "libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0).\n"
        )
        return 0
    try:
        setup(args.dir.resolve(), force=args.force, get=get, run=run)
    except SetupError as error:
        sys.stderr.write(f"setup_pango: {error}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
