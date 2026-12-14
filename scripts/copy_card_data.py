"""Copy the main checkout's card data into a new worktree (stdlib only).

    uv run --no-project scripts/copy_card_data.py <main checkout> <worktree>

Copies `data/cards/VERSION`, the folder it names and the hero art (`hero_art/`, when present: the visual check
shows it); prints `card data <version>`. `pr-flow start` runs it as the
`[worktree] setup` command of `.claude/workflow.toml`. Missing data fails with one line on stderr, exit 1.
"""

import argparse
import shutil
import sys
from pathlib import Path

CARDS = Path("data", "cards")
HERO_ART = "hero_art"  # `ART_DIR` of fetch/hero_art.py (this script is stdlib only; a test keeps them equal)


class CopyError(Exception):
    """The card data is missing or could not be copied."""


def copy_card_data(root: Path, worktree: Path) -> str:
    """Copy the card data version `root` uses into `worktree`; return the version."""
    version_file = root / CARDS / "VERSION"
    if not version_file.is_file():
        message = f"{version_file} does not exist: run scripts/fetch_cards.py"
        raise CopyError(message)
    version = version_file.read_text(encoding="utf-8").strip()
    folder = version_file.parent / version
    if not version or not folder.is_dir():
        message = f"{folder} named by VERSION is not a card data folder"
        raise CopyError(message)
    target = worktree / CARDS
    try:
        shutil.copytree(folder, target / version)
        shutil.copy2(version_file, target / "VERSION")
        art = version_file.parent / HERO_ART
        if art.is_dir():
            shutil.copytree(art, target / HERO_ART)
    except OSError as error:
        message = f"copying failed: {' '.join(str(error).split())}"
        raise CopyError(message) from error
    return version


def main(argv: list[str] | None = None) -> int:
    """Copy the card data; return a process exit code."""
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("root", type=Path, help="the main checkout")
    parser.add_argument("worktree", type=Path, help="the new worktree")
    args = parser.parse_args(argv)
    try:
        version = copy_card_data(args.root, args.worktree)
    except CopyError as error:
        sys.stderr.buffer.write(f"card data: {error}\n".encode())
        return 1
    sys.stdout.buffer.write(f"card data {version}\n".encode())
    return 0


if __name__ == "__main__":
    sys.exit(main())
