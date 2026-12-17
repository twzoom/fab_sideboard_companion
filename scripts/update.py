"""Update uv, the uv-managed Pythons and the project's dependencies (owner's tool).

    just update [--bump-requires-python] [--skip-self] [--skip-web]

Steps: `uv self update`, `uv python upgrade`, pin `.python-version` to the newest
installed stable CPython, optionally raise `requires-python` to it, set the
workflows' `UV_PYTHON` to the `requires-python` floor, `uv lock --upgrade`, raise every plain `>=` constraint in `pyproject.toml` (main, extras and
dependency groups) to the locked version, `uv sync --upgrade --all-extras`, then
raise the exact versions in `web/package.json` within their major version and
refresh `web/package-lock.json` (newer majors are only listed).
Exact `==` pins, ranges with an upper bound and the project's own extras are left
alone. The recipe starts it outside `.venv` and uv's Pythons (uv cannot replace a
running one on Windows), and under a uv-managed Python it re-runs itself. It works
on the checkout that holds this file, changes files and never commits.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Set on the re-launch so that it never repeats.
RELAUNCHED = "FAB_UPDATE_RELAUNCHED"
# Stable CPython only: the "-" after the patch rules out "3.15.0a1" and "+freethreaded".
CPYTHON = re.compile(r"cpython-(\d+)\.(\d+)\.(\d+)-")
REQUIRES_PYTHON = re.compile(r'(requires-python\s*=\s*["\']>=)(\d+\.\d+(?:\.\d+)?)')
# The interpreter every workflow job asks uv for.
UV_PYTHON = re.compile(r'(\bUV_PYTHON:[ \t]*["\']?)[^"\'\s]+')
# "name[extras]>=version" with an optional marker, and nothing else (no "<" bound).
FLOOR = re.compile(
    r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)(?P<extras>\[[^\]]*\])?\s*"
    r">=\s*[^\s,;]+(?P<marker>\s*;.*)?$"
)

# A plain release: no range, prerelease or build tag.
STABLE = re.compile(r"(\d+)\.(\d+)\.(\d+)")
PACKAGE_SECTIONS = ("dependencies", "devDependencies", "overrides")


def say(text: str = "") -> None:
    """Print a line (the repo's scripts avoid `print`)."""
    sys.stdout.write(f"{text}\n")
    sys.stdout.flush()


def uv(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    """Run uv in the project folder, showing its output."""
    return subprocess.run(["uv", *args], cwd=ROOT, check=check, text=True)


def normalize(name: str) -> str:
    """Return the canonical package name (PEP 503)."""
    return re.sub(r"[-_.]+", "-", name).lower()


def newest_cpython(listing: str) -> tuple[int, int, int] | None:
    """Return the highest stable CPython version in `uv python list` output."""
    found = [(int(a), int(b), int(c)) for a, b, c in CPYTHON.findall(listing)]
    return max(found, default=None)


def bump_requires_python(text: str, version: str) -> str:
    """Return pyproject text with `requires-python` set to `>=version`."""
    return REQUIRES_PYTHON.sub(rf"\g<1>{version}", text)


def requires_python_floor(text: str) -> str | None:
    """Return the version `requires-python` starts at, if it has a `>=` floor."""
    match = REQUIRES_PYTHON.search(text)
    return match[2] if match else None


def set_workflow_python(text: str, version: str) -> str:
    """Return workflow text with every `UV_PYTHON` set to `version`."""
    return UV_PYTHON.sub(rf"\g<1>{version}", text)


def sync_workflow_python(root: Path) -> list[str]:
    """Set the workflows' Python to the `requires-python` floor.

    Return the names of the files changed.
    """
    version = requires_python_floor(
        (root / "pyproject.toml").read_text(encoding="utf-8")
    )
    if version is None:
        return []
    changed = []
    for path in sorted((root / ".github" / "workflows").glob("*.yml")):
        # Bytes keep the file's own line endings.
        text = path.read_bytes().decode("utf-8")
        new = set_workflow_python(text, version)
        if new != text:
            path.write_bytes(new.encode("utf-8"))
            changed.append(path.name)
    return changed


def locked_versions(lock: dict) -> dict[str, str]:
    """Map package name to version from uv.lock; names locked twice are left out."""
    versions: dict[str, set[str]] = {}
    for package in lock.get("package", []):
        versions.setdefault(normalize(package["name"]), set()).add(package["version"])
    return {name: found.pop() for name, found in versions.items() if len(found) == 1}


def raised(spec: str, locked: dict[str, str]) -> str:
    """Return `spec` with its `>=` floor set to the locked version, if it has one."""
    match = FLOOR.match(spec.strip())
    version = match and locked.get(normalize(match["name"]))
    if match is None or version is None:
        return spec
    return f"{match['name']}{match['extras'] or ''}>={version}{match['marker'] or ''}"


def specs_of(data: dict) -> list[str]:
    """Return every requirement string of the project, extras and groups."""
    project = data.get("project", {})
    lists = [project.get("dependencies", [])]
    lists += project.get("optional-dependencies", {}).values()
    lists += data.get("dependency-groups", {}).values()
    return [spec for specs in lists for spec in specs if isinstance(spec, str)]


def raise_floors(pyproject: Path, lock: Path) -> list[str]:
    """Raise the floors in pyproject.toml in place; return the changes made."""
    text = pyproject.read_text(encoding="utf-8")
    locked = locked_versions(tomllib.loads(lock.read_text(encoding="utf-8")))
    changes = []
    for spec in dict.fromkeys(specs_of(tomllib.loads(text))):
        new = raised(spec, locked)
        if new != spec and f'"{spec}"' in text:
            text = text.replace(f'"{spec}"', f'"{new}"')
            changes.append(f"{spec} -> {new}")
    pyproject.write_text(text, encoding="utf-8")
    return changes


def update_python(*, bump_requires: bool) -> None:
    """Upgrade the managed Pythons, pin the newest and maybe raise requires-python."""
    say("2. Upgrading uv-managed Python versions...")
    uv("python", "upgrade")
    listing = subprocess.run(
        ["uv", "python", "list", "--only-installed", "--managed-python"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    newest = newest_cpython(listing)
    if newest is None:
        say("No stable uv-managed CPython installed: .python-version unchanged.")
        return
    version = ".".join(map(str, newest))
    say(f"\n3. Pinning .python-version to {version}...")
    uv("python", "pin", version)
    if bump_requires:
        say(f"\n4. Raising requires-python to >={version}...")
        pyproject = ROOT / "pyproject.toml"
        text = pyproject.read_text(encoding="utf-8")
        pyproject.write_text(bump_requires_python(text, version), encoding="utf-8")
        say("  The ruff target-version and pyrefly python-version stay as they are.")


def version_key(version: str) -> tuple[int, ...]:
    """Return a plain release's numbers, for comparing."""
    return tuple(map(int, version.split(".")))


def major_of(version: str) -> tuple[int, ...]:
    """Return the part a caret range keeps: the major, or for 0.x the minor too."""
    major, minor, _ = version_key(version)
    return (major,) if major else (major, minor)


def pick_versions(current: str, published: list[str]) -> tuple[str, str | None]:
    """Choose what to move `current` to from the published versions.

    Return the newest release within its major version (never lower than
    `current`) and the newest release of a later major version, if any.
    """
    stable = [v for v in published if STABLE.fullmatch(v)]
    same = [v for v in stable if major_of(v) == major_of(current)]
    target = max([current, *same], key=version_key)
    newest = max([current, *stable], key=version_key)
    return target, newest if major_of(newest) != major_of(current) else None


def exact_pins(package: dict) -> list[tuple[str, str]]:
    """Return the (name, version) pairs of `package.json` pinned to a release."""
    pins = [
        (name, version)
        for section in PACKAGE_SECTIONS
        for name, version in package.get(section, {}).items()
        if isinstance(version, str) and STABLE.fullmatch(version)
    ]
    return list(dict.fromkeys(pins))


def published_versions(npm: str, name: str) -> list[str]:
    """Return every version of an npm package."""
    out = subprocess.run(
        [npm, "view", name, "versions", "--json"],
        cwd=ROOT / "web",
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout
    found = json.loads(out)
    return [found] if isinstance(found, str) else found


def update_web(npm: str) -> list[tuple[str, str, str]]:
    """Raise the web packages within their major version and refresh the lockfile.

    Return (name, current, newest) for each newer major version, which is left to
    the owner.
    """
    path = ROOT / "web" / "package.json"
    # Bytes keep the file's own line endings.
    text = path.read_bytes().decode("utf-8")
    majors, changed = [], False
    for name, current in exact_pins(json.loads(text)):
        target, major = pick_versions(current, published_versions(npm, name))
        if major:
            majors.append((name, current, major))
        if target != current:
            text = text.replace(f'"{name}": "{current}"', f'"{name}": "{target}"')
            say(f"  {name} {current} -> {target}")
            changed = True
    if not changed:
        say("  no pin changed")
    path.write_bytes(text.encode("utf-8"))
    # `update` also moves the indirect packages; `ci` proves the lockfile installs.
    for command in ("install", "update", "ci"):
        subprocess.run(
            [npm, command, "--no-audit", "--no-fund"], cwd=ROOT / "web", check=True
        )
    return majors


def relaunch_outside_uv_python(argv: list[str]) -> int | None:
    """Re-run this script under a Python that uv does not manage, if needed.

    On Windows uv cannot replace the Python that is running it ("Access is
    denied"). Return the exit code of the re-run, or None to carry on here.
    """
    if os.environ.get(RELAUNCHED):
        return None
    managed = subprocess.run(
        ["uv", "python", "dir"], capture_output=True, text=True, check=True
    ).stdout.strip()
    if not Path(sys.base_prefix).resolve().is_relative_to(Path(managed).resolve()):
        return None
    found = subprocess.run(
        ["uv", "python", "find", "--no-managed-python"],
        capture_output=True,
        text=True,
        check=False,
    )
    host = found.stdout.strip()
    if found.returncode != 0 or not host:
        sys.stderr.write(
            "update: uv cannot replace the Python that runs this script and no"
            " Python outside uv's folder was found: install one or run this with"
            " another interpreter.\n"
        )
        return 1
    say(f"Re-running under {host} (uv cannot replace the Python running it).\n")
    command = ["uv", "run", "--no-project", "--no-sync", "--python", host]
    command += [str(Path(__file__).resolve()), *argv]
    env = {**os.environ, RELAUNCHED: "1"}
    return subprocess.run(command, env=env, check=False).returncode


def main(argv: list[str] | None = None) -> int:
    """Run the update steps; return the exit code."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--bump-requires-python",
        action="store_true",
        help="also raise requires-python in pyproject.toml to the newest Python",
    )
    parser.add_argument(
        "--skip-self", action="store_true", help="do not run `uv self update`"
    )
    parser.add_argument(
        "--skip-web", action="store_true", help="leave the web app's packages alone"
    )
    args = parser.parse_args(argv)
    majors: list[tuple[str, str, str]] = []
    try:
        relaunched = relaunch_outside_uv_python(sys.argv[1:] if argv is None else argv)
        if relaunched is not None:
            return relaunched
        if not args.skip_self:
            say("1. Updating uv...")
            # Fails when uv comes from winget/scoop/brew or an IDE holds the binary.
            if uv("self", "update", check=False).returncode != 0:
                sys.stderr.write("Warning: `uv self update` failed; continuing.\n")
        update_python(bump_requires=args.bump_requires_python)
        say("\n5. Keeping the workflows' Python at requires-python...")
        changed = sync_workflow_python(ROOT)
        say("\n".join(f"  {name} changed" for name in changed) or "  already in step")
        say("\n6. Upgrading uv.lock and raising constraints in pyproject.toml...")
        uv("lock", "--upgrade")
        changes = raise_floors(ROOT / "pyproject.toml", ROOT / "uv.lock")
        say("\n".join(f"  {change}" for change in changes) or "  no constraint changed")
        say("\n7. Syncing the environment (all extras)...")
        uv("sync", "--upgrade", "--all-extras")
        npm = shutil.which("npm")
        if args.skip_web:
            say("\n8. Web packages skipped (--skip-web).")
        elif npm is None:
            say("\n8. npm not found: web packages skipped.")
        else:
            say("\n8. Updating the web packages...")
            majors = update_web(npm)
    except subprocess.CalledProcessError as error:
        sys.stderr.write(f"update: `{' '.join(map(str, error.cmd))}` failed.\n")
        return error.returncode or 1
    if majors:
        say("\nNewer major versions, not applied (move these by hand):")
        for name, current, newest in majors:
            say(f"  {name} {current} -> {newest}")
    say(
        "\nDone. Review `git diff`, run `just test-full` and"
        " `npm --prefix web run check`, then commit."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
