"""Streamlit ``AppTest`` smoke tests of the app's entry on a temp database.

The autouse fixture points ``FAB_SIDEBOARD_DB`` at a tmp file, so the app
never touches the user's library. Tests that load the pinned card data are
slow (and skip without it); the startup error screens need none. The tests of
the screens are in ``test_screens_*.py``.
"""

import sqlite3
import sys
from contextlib import closing
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.cards import database, overrides
from fab_sideboard_companion.cards.database import CardDataMissingError
from fab_sideboard_companion.services import review_db
from fab_sideboard_companion.store import throwaway_db
from fab_sideboard_companion.store.db import (
    get_engine,
    resolve_db_path,
    upgrade_database,
)
from fab_sideboard_companion.ui import icons, state
from fab_sideboard_companion.ui.screens.startup import COPY_DB_BANNER, TEST_DB_BANNER
from tests.factories import write_pre_living_legend_data
from tests.ui.app_helpers import paste, start

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path
    from types import SimpleNamespace

    from fab_sideboard_companion.cards.database import CardDatabase


# --- Startup errors (no card data needed) -----------------------------------------


def test_database_too_new_blocks_the_app() -> None:
    path = resolve_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(32))")
        connection.execute("INSERT INTO alembic_version VALUES ('9999_future')")
        connection.commit()
    app = start()
    assert app.error[0].value.startswith("**The deck library can't be opened.**")
    assert "9999" in app.error[0].value
    assert len(app.sidebar.button) == 0
    assert not app.text_area


def test_unversioned_database_blocks_the_app() -> None:
    path = resolve_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("CREATE TABLE deck (id INTEGER PRIMARY KEY)")
        connection.commit()
    app = start()
    assert "can't be opened" in app.error[0].value
    assert "no schema version" in app.error[0].value
    assert len(app.sidebar.button) == 0


def test_missing_card_data_blocks_the_app(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing() -> str:
        msg = "card data version not found; run scripts/fetch_cards.py"
        raise CardDataMissingError(msg)

    monkeypatch.setattr(services.core, "installed_version", missing)
    app = start()
    assert app.error[0].value.startswith("**The card data can't be loaded.**")
    text = " ".join(element.value for element in app.markdown)
    assert "Run the command named above, then start the app again." in text
    assert len(app.sidebar.button) == 0


def test_card_data_from_before_living_legend_blocks_the_app(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    version = write_pre_living_legend_data(tmp_path)
    monkeypatch.setattr(database, "DEFAULT_DATA_DIR", tmp_path)
    monkeypatch.setattr(services.core, "installed_version", lambda: version)
    services.core._card_database.clear()
    app = start()
    assert app.error[0].value.startswith("**The card data can't be loaded.**")
    assert "made before Living Legend support" in app.error[0].value
    assert "scripts/fetch" in app.error[0].value
    text = " ".join(element.value for element in app.markdown)
    assert "Run the command named above, then start the app again." in text
    assert len(app.sidebar.button) == 0


def test_card_data_error_for_override_names_the_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # No installed card data needed (CI): the overrides are read before the load.
    monkeypatch.setattr(services.core, "installed_version", lambda: "sample-1")
    path = overrides.DEFAULT_OVERRIDES_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("[[card]\n", encoding="utf-8")
    services.core._card_database.clear()
    app = start()
    assert app.error[0].value.startswith("**The card data can't be loaded.**")
    assert overrides.OVERRIDES_FILE.replace("_", "\\_") in app.error[0].value
    text = " ".join(element.value for element in app.markdown)
    assert "Fix or remove the override file named above, then start" in text
    assert "Run the command named above" not in text
    assert len(app.sidebar.button) == 0


def test_backup_notice_survives_a_card_data_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, db: CardDatabase
) -> None:
    """A start blocked by card data names the backup; the toast comes later."""
    backup = tmp_path / "library.db.20261114T000000Z.bak"
    real_upgrade = services.core.upgrade_database

    def upgrade(path: str) -> Path:
        real_upgrade(path)
        return backup

    monkeypatch.setattr(services.core, "upgrade_database", upgrade)
    services.core._upgraded.clear()
    services.core._announced.clear()

    def missing() -> str:
        msg = "card data version not found; run scripts/fetch_cards.py"
        raise CardDataMissingError(msg)

    monkeypatch.setattr(services.core, "installed_version", missing)
    app = start()
    assert app.error[0].value.startswith("**The card data can't be loaded.**")
    assert backup.name in app.info[0].value
    monkeypatch.setattr(
        services.core,
        "library",
        lambda: services.core.Library(get_engine(resolve_db_path()), db),
    )
    app.run()
    assert not app.exception, app.exception
    assert [backup.name in toast.value for toast in app.toast] == [True]
    app.run()
    assert not app.toast  # once per process
    services.core._upgraded.clear()
    services.core._announced.clear()


def test_unknown_argument_stops_the_app(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["app.py", "--tset-db"])
    app = start()
    assert app.error[0].value.startswith("**The app can't start.**")
    assert "--tset-db" in app.error[0].value
    assert "-- --test-db" in app.error[0].value
    assert len(app.sidebar.button) == 0
    assert not resolve_db_path().exists()  # nothing opened


def test_test_db_banner_shows_on_the_card_data_error_screen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "argv", ["app.py", "--test-db"])

    def missing() -> str:
        msg = "card data version not found; run scripts/fetch_cards.py"
        raise CardDataMissingError(msg)

    monkeypatch.setattr(services.core, "installed_version", missing)
    app = start()
    assert app.warning[0].value.startswith(f"**{TEST_DB_BANNER}**")
    assert app.error[0].value.startswith("**The card data can't be loaded.**")


def test_unwritable_temp_folder_shows_a_test_db_error(
    monkeypatch: pytest.MonkeyPatch,
    throwaway_state: SimpleNamespace,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(sys, "argv", ["app.py", "--test-db"])
    throwaway_state.base = tmp_path / "no-such-folder"
    app = start()
    assert app.warning[0].value.startswith(f"**{TEST_DB_BANNER}**")
    assert "File:" not in app.warning[0].value
    assert app.error[0].value.startswith("**The test database can't be created.**")
    assert len(app.sidebar.button) == 0
    assert not resolve_db_path().exists()


# --- The app's entry -----------------------------------------------------------------


@pytest.mark.slow
def test_starts_on_an_empty_database(pinned_card_db: CardDatabase) -> None:
    app = start()
    assert [t.value for t in app.title] == ["Import Deck"]
    assert [b.label for b in app.sidebar.button] == [
        "Import Deck",
        "Update card data",
        "Hero nicknames",
    ]
    assert "No decks yet." in [c.value for c in app.sidebar.caption]
    assert f"Card data {pinned_card_db.version}" in [c.value for c in app.caption]


def test_sidebar_credits_the_icons(sample_app: None) -> None:
    app = start()
    assert icons.CREDIT in [c.value for c in app.sidebar.caption]


def test_test_db_mode(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    text_export: Callable[..., str],
) -> None:
    """--test-db: a fresh temp file once per process, the real DB untouched."""
    real = resolve_db_path()  # FAB_SIDEBOARD_DB (the autouse tmp file)
    monkeypatch.setattr(sys, "argv", ["app.py", "--test-db"])
    app = start()
    test_file = services.db_path()
    assert test_file != real
    assert test_file.parent.parent == tmp_path
    assert test_file.parent.name.startswith(throwaway_db.PREFIX)
    assert test_file.exists()
    assert not real.exists()
    banner = app.warning[0].value
    assert banner.startswith(f"**{TEST_DB_BANNER}**")
    assert test_file.name in banner
    assert [t.value for t in app.title] == ["Import Deck"]
    app = paste(app, text_export())
    assert app.success[0].value == "Created Test deck."
    # Reruns and a new session (another tab) of this process share the file.
    app.run()
    again = start()
    assert services.db_path() == test_file
    assert again.sidebar.radio(key=state.DECK_RADIO).options == ["Test deck"]
    assert again.warning[0].value == banner
    assert not real.exists()


def test_review_db_mode_shows_a_copy(
    sample_app: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--review-db without database code changes: a copy, its own banner."""
    real = resolve_db_path()
    upgrade_database(real)
    monkeypatch.setattr(review_db, "changed_database_code", lambda _dir: [])
    monkeypatch.setattr(sys, "argv", ["app.py", "--review-db"])
    app = start()
    copy = services.db_path()
    assert copy != real
    assert copy.parent.name.startswith(throwaway_db.PREFIX)
    banner = app.warning[0].value
    assert banner.startswith(f"**{COPY_DB_BANNER}**")
    assert TEST_DB_BANNER not in banner  # the screenshot script refuses it


def test_review_db_mode_falls_back_with_a_note(
    sample_app: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--review-db with database code changes: the test banner says why."""
    real = resolve_db_path()
    upgrade_database(real)
    monkeypatch.setattr(
        review_db, "changed_database_code", lambda _dir: ["src/x/store/db.py"]
    )
    monkeypatch.setattr(sys, "argv", ["app.py", "--review-db"])
    app = start()
    banner = app.warning[0].value
    assert banner.startswith(f"**{TEST_DB_BANNER}**")
    assert "Your database was not used" in banner
    assert "src/x/store/db.py" in banner
    assert services.db_path() != real
