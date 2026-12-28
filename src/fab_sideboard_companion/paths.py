"""Where the app keeps its files: the checkout's folders or the user's.

Run from a checkout (the package sits in ``<repo>/src/`` beside a
``pyproject.toml``), the card data lives in ``<repo>/data`` and the Pango
libraries in ``<repo>/.tools``. Installed, both live in the user data folder.
``FAB_SIDEBOARD_HOME`` names another root for both. The deck database is not
affected: its default is the user data folder in both modes (``store.db``). So is
the default of the private scoring set, which must stay out of the repository.

Trap: a stray ``pyproject.toml`` above ``site-packages`` must not count as a
checkout, so the package's parent has to be named ``src``.
"""

import os
from pathlib import Path

from platformdirs import user_data_dir

APP_DIR_NAME = "fab-sideboard-companion"
HOME_VARIABLE = "FAB_SIDEBOARD_HOME"
"""Names a root folder that replaces both the checkout's and the user's."""
SCORING_VARIABLE = "FAB_SIDEBOARD_SCORING"
"""Names another folder for the scoring set."""

_PACKAGE_DIR = Path(__file__).resolve().parent


def checkout_root(package_dir: Path = _PACKAGE_DIR) -> Path | None:
    """Return the checkout the package sits in, or ``None`` when installed."""
    source = package_dir.parent
    root = source.parent
    if source.name == "src" and (root / "pyproject.toml").is_file():
        return root
    return None


def _home() -> Path | None:
    value = os.environ.get(HOME_VARIABLE, "").strip()
    return Path(value) if value else None


def data_dir(package_dir: Path = _PACKAGE_DIR) -> Path:
    """Return the folder of the card data (``cards/``) and the overrides file."""
    home = _home()
    if home is not None:
        return home / "data"
    root = checkout_root(package_dir)
    if root is not None:
        return root / "data"
    return Path(user_data_dir(APP_DIR_NAME, appauthor=False))


def tools_dir(package_dir: Path = _PACKAGE_DIR) -> Path:
    """Return the folder that holds ``msys64`` (the Pango libraries)."""
    home = _home()
    if home is not None:
        return home / ".tools"
    root = checkout_root(package_dir)
    if root is not None:
        return root / ".tools"
    return Path(user_data_dir(APP_DIR_NAME, appauthor=False)) / ".tools"


def _private_dir() -> Path:
    """Return the folder of the owner's private files, never the checkout's."""
    home = _home()
    if home is not None:
        return home / "data"
    return Path(user_data_dir(APP_DIR_NAME, appauthor=False))


def scoring_dir() -> Path:
    """Return the folder of the private scoring set (``importers.scoring``)."""
    value = os.environ.get(SCORING_VARIABLE, "").strip()
    return Path(value) if value else _private_dir() / "scoring-set"


def scoring_salt_file() -> Path:
    """Return the file of the author keys' salt.

    ``SCORING_VARIABLE`` never moves it: it must not lie in the set.
    """
    return _private_dir() / "scoring-salt"
