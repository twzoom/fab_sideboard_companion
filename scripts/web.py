"""Build, run and check the web app in ``web/`` (stdlib only; needs Node).

    uv run --extra api python scripts/web.py run [--test-db | --review-db] [--port N]

``run`` builds the app and starts the API, which serves it; ``dev`` starts the
API (port 8000) and Vite, which reloads on every edit; both give their other
arguments to the API. ``install`` installs the packages of the lockfile,
``build`` builds, ``wheel`` builds the app and a wheel that carries it (``dist/``), ``check`` runs Biome, the type check, the tests and the
client check, ``format`` fixes what Biome can, ``client`` regenerates the API
client. Every command installs the packages first when the lockfile changed.
"""

import argparse
import contextlib
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
STAMP = Path("node_modules", ".installed-lockfile")
"""Holds the hash of the lockfile the packages were installed from."""
API = [sys.executable, "-m", "fab_sideboard_companion.api"]
WRITE_OPENAPI = """
import json, sys
from pathlib import Path
from fab_sideboard_companion.api.app import create_app
text = json.dumps(create_app().openapi(), indent=2, ensure_ascii=False)
Path(sys.argv[1]).write_text(text + "\\n", encoding="utf-8", newline="\\n")
"""
BUNDLE = ROOT / "src" / "fab_sideboard_companion" / "api" / "webapp"
"""Where the wheel build copies the built app (removed afterwards)."""
NPM_SCRIPTS = ("build", "check", "format")
"""The commands that only run the npm script of that name."""


class WebError(Exception):
    """A command can't run or failed; the message is the one line to show."""


def npm_program() -> str:
    """Return npm (``npm.cmd`` on Windows)."""
    found = shutil.which("npm")
    if found is None:
        msg = "npm is not installed: get Node.js 22 or newer (https://nodejs.org)"
        raise WebError(msg)
    return found


def npm(web: Path, *args: str) -> None:
    """Run npm in ``web``."""
    code = subprocess.run([npm_program(), *args], cwd=web, check=False).returncode
    if code != 0:
        msg = f"npm {' '.join(args)} failed with exit code {code}"
        raise WebError(msg)


def install(web: Path) -> None:
    """Install the lockfile's packages, unless they already are."""
    lock = (web / "package-lock.json").read_bytes().replace(b"\r\n", b"\n")
    digest = hashlib.sha256(lock).hexdigest()
    stamp = web / STAMP
    with contextlib.suppress(OSError):
        if stamp.read_text(encoding="utf-8") == digest:
            return
    npm(web, "ci", "--no-audit", "--no-fund")
    stamp.parent.mkdir(exist_ok=True)
    stamp.write_text(digest, encoding="utf-8")


def write_client(web: Path) -> None:
    """Regenerate ``openapi.json`` and, from it, the client."""
    command = [sys.executable, "-c", WRITE_OPENAPI, str(web / "openapi.json")]
    if subprocess.run(command, check=False).returncode != 0:
        msg = "the API's OpenAPI document could not be written"
        raise WebError(msg)
    npm(web, "run", "client")


def run(web: Path, args: list[str]) -> int:
    """Build the app and serve it; return the API's exit code."""
    npm(web, "run", "build")
    return subprocess.run([*API, *args], check=False).returncode


def wheel(web: Path, bundle: Path = BUNDLE) -> None:
    """Build the app, then a wheel that carries it as ``api/webapp``.

    The copy exists only while ``uv build`` runs: an installed app serves it,
    a checkout always serves ``web/dist`` (``api/web.py``).
    """
    npm(web, "run", "build")
    uv = shutil.which("uv")
    if uv is None:
        msg = "uv was not found on PATH"
        raise WebError(msg)
    shutil.rmtree(bundle, ignore_errors=True)
    shutil.copytree(web / "dist", bundle)
    try:
        done = subprocess.run([uv, "build", "--wheel"], cwd=ROOT, check=False)
    finally:
        shutil.rmtree(bundle, ignore_errors=True)
    if done.returncode != 0:
        msg = "uv build failed"
        raise WebError(msg)


def dev(web: Path, args: list[str]) -> int:
    """Run the API and Vite until Vite ends."""
    api = subprocess.Popen([*API, *args])
    try:
        npm(web, "run", "dev")
    finally:
        api.terminate()
        api.wait()
    return 0


def main(argv: list[str] | None = None, web: Path = WEB) -> int:
    """Run a command; return a process exit code."""
    parser = argparse.ArgumentParser(
        description=__doc__.partition("\n")[0], allow_abbrev=False
    )
    parser.add_argument(
        "command", choices=("install", *NPM_SCRIPTS, "wheel", "client", "run", "dev")
    )
    args, rest = parser.parse_known_args(argv)
    if rest and args.command not in ("run", "dev"):
        parser.error(f"{args.command} takes no arguments: {' '.join(rest)}")
    try:
        install(web)
        match args.command:
            case "run":
                return run(web, rest)
            case "dev":
                return dev(web, rest)
            case "client":
                write_client(web)
            case "wheel":
                wheel(web)
            case "install":
                sys.stdout.write("web packages installed\n")
            case command:
                npm(web, "run", command)
    except (WebError, OSError) as error:
        sys.stderr.write(f"web: {error}\n")
        return 1
    except KeyboardInterrupt:  # Ctrl+C is how `run` and `dev` end
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
