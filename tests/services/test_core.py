"""Tests of the core services: settings, startup, the test database, card data, aliases."""

import datetime as dt
import hashlib
import subprocess
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import sqlalchemy as sa

from fab_sideboard_companion import services
from fab_sideboard_companion.cards import (
    database as database_module,
    overrides as overrides_module,
)
from fab_sideboard_companion.cards.database import (
    CARD_FILE,
    HASH_FILE,
    LEGALITY_FILE,
    CardDataMissingError,
    card_data_version,
    hash_file_content,
)
from fab_sideboard_companion.changes.sync_target import NEW_DECK
from fab_sideboard_companion.domain.enums import Format
from fab_sideboard_companion.domain.hero_names import (
    DEFAULT_HERO_ALIASES,
    AliasError,
)
from fab_sideboard_companion.services.core import db_path
from fab_sideboard_companion.services.options import AppOptions
from fab_sideboard_companion.store import db as store_db, repo, throwaway_db
from fab_sideboard_companion.store.db import get_session
from tests.services.services_helpers import (
    BRAVO_NAME,
    DORI_NAME,
    SINK,
    parse_text,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.services.views import card_update_views


# --- Settings ----------------------------------------------------------------------


def test_card_data_version(library: services.core.Library) -> None:
    assert services.core.card_data_version() == "sample-1"


# --- Startup -----------------------------------------------------------------------


def test_the_library_is_opened_once_per_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(services.core, "open_library", calls.append)
    services.core._opened.clear()
    services.core._opened(str(db_path()))
    services.core._opened(str(db_path()))
    assert calls == [str(db_path())]
    services.core._opened.clear()


@pytest.mark.slow
def test_library_holds_the_pinned_card_data(
    pinned_card_db: CardDatabase, tmp_path: Path
) -> None:
    found = services.core.library()
    assert found.cards.version == pinned_card_db.version
    assert services.core.library().cards is found.cards


# --- --test-db ---------------------------------------------------------------------


def test_db_path_without_flag_is_the_store_path() -> None:
    assert db_path() == store_db.resolve_db_path()
    assert services.core.test_db_path() is None


def test_test_db_beats_the_env_var_and_is_made_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    real = store_db.resolve_db_path()
    services.core.use_options(AppOptions(test_db=True))
    first = db_path()
    assert first != real
    assert first.parent.parent == tmp_path
    assert db_path() == first  # once per process, not per call
    services.core._opened.clear()
    services.core._opened(str(db_path()))
    assert "deck" in sa.inspect(store_db.get_engine(first)).get_table_names()
    assert not real.exists()


def test_test_folder_is_removed_at_exit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    services.core.use_options(AppOptions(test_db=True))
    path = db_path()
    services.core._opened.clear()
    services.core._opened(str(db_path()))
    assert path.exists()
    sibling = tmp_path / "keep.txt"
    sibling.write_text("not ours", encoding="utf-8")
    throwaway_db.remove_own_folder()
    assert not path.parent.exists()
    assert sibling.exists()


# --- Hero aliases ------------------------------------------------------------------


def test_hero_aliases_default(library: services.core.Library) -> None:
    assert services.core.hero_aliases() == DEFAULT_HERO_ALIASES


def test_add_and_select_hero_alias(clean_library: services.core.Library) -> None:
    services.add_hero_alias(BRAVO_NAME, " Showman ")
    services.add_hero_alias(BRAVO_NAME, "Brav")
    services.select_hero_alias(BRAVO_NAME, "Brav")

    stored = services.core.hero_aliases()
    assert stored.aliases(BRAVO_NAME) == ("Showman", "Brav")
    view = services.aliases_view()
    row = next(row for row in view.rows if row.hero == BRAVO_NAME)
    assert (row.aliases, row.selected, row.in_card_data) == (
        ("Showman", "Brav"),
        "Brav",
        True,
    )
    services.select_hero_alias(BRAVO_NAME, None)
    assert services.core.hero_aliases().selected_alias(BRAVO_NAME) is None
    services.remove_hero_alias(BRAVO_NAME, "Showman")
    assert services.core.hero_aliases().aliases(BRAVO_NAME) == ("Brav",)


@pytest.mark.parametrize("taken", ["mario", BRAVO_NAME, "Bravo", "Mirror"])
def test_add_hero_alias_refuses_taken(
    clean_library: services.core.Library, taken: str
) -> None:
    with pytest.raises(AliasError):
        services.add_hero_alias(DORI_NAME, taken)

    assert services.core.hero_aliases() == DEFAULT_HERO_ALIASES


def test_remove_prefilled_alias_stays_removed(
    library: services.core.Library,
) -> None:
    services.remove_hero_alias("Arakni, Marionette", "Mario")

    assert services.core.hero_aliases() == DEFAULT_HERO_ALIASES.without_alias(
        "Arakni, Marionette", "Mario"
    )
    rows = services.aliases_view().rows
    assert [row.selected for row in rows] == ["Slippy", "Huntsman"]


# --- Card data updates --------------------------------------------------------


def _import_deck(export: str) -> int:
    services.core._opened(str(db_path()))
    parsed = parse_text(export)
    return services.confirm_sync(services.stage_sync(parsed, NEW_DECK)).deck_id


def test_apply_card_data_moves_decks(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    deck_id = _import_deck(text_export())
    card_versions("sample-2", banned=(SINK,))
    services.core.apply_card_data()
    with get_session(services.core.library().engine) as session:
        assert repo.get_deck(session, deck_id).card_db_version == "sample-2"
    view = services.pending_card_update()
    assert view is not None
    assert [deck.deck_id for deck in view.flagged] == [deck_id]
    services.dismiss_card_update()
    assert services.pending_card_update() is None


def test_quiet_card_update_is_taken_once(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    _import_deck(text_export())
    assert services.take_quiet_card_update() is None
    card_versions("sample-2")
    services.core.apply_card_data()
    assert services.take_quiet_card_update() == (
        "Card data updated",
        "now sample-2",
        "No deck newly flagged.",
    )
    assert services.pending_card_update() is None
    assert services.take_quiet_card_update() is None


def test_flagged_card_update_is_kept(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    _import_deck(text_export())
    card_versions("sample-2", banned=(SINK,))
    services.core.apply_card_data()
    assert services.take_quiet_card_update() is None
    assert services.pending_card_update() is not None


def test_deleted_flagged_deck_lets_it_fade(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    deck_id = _import_deck(text_export())
    card_versions("sample-2", banned=(SINK,))
    services.core.apply_card_data()
    services.delete_deck(deck_id)
    message = services.take_quiet_card_update()
    assert message is not None
    assert message[2].endswith(" changes, no deck flagged.")
    assert services.pending_card_update() is None


def test_apply_card_data_after_versions_a_b_a(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    deck_id = _import_deck(text_export())
    for version in ("sample-2", "sample-1", "sample-2"):
        card_versions(version)
        services.core.apply_card_data()
        with get_session(services.core.library().engine) as session:
            assert repo.get_deck(session, deck_id).card_db_version == version


_FORBIDDEN = """\
fetch_cards: notice: the vault's products list doesn't name 1 product
fetch_cards: could not download https://fabtcg.com/x: Client error '403 Forbidden'
For more information check: https://developer.mozilla.org/403 (fabtcg.com refused)
"""


_UNCHANGED = " The card data on disk and your decks are unchanged."


_NOT_UPDATED = "The card data could not be updated: "


type _Run = Callable[[list[str]], subprocess.CompletedProcess[str]]


def _fetch(
    monkeypatch: pytest.MonkeyPatch, run: _Run, before: str, after: str
) -> card_update_views.FetchOutcome:
    """Run the button's update with a fake script between two installed versions."""
    installed = iter((before, after))
    monkeypatch.setattr(services.core, "installed_version", lambda: next(installed))
    monkeypatch.setattr(services.core, "run_fetch", run)
    return services.update_card_data()


def _exits(code: int, stderr: str = "") -> _Run:
    return lambda command: subprocess.CompletedProcess(command, code, "", stderr)


def _raises(error: Exception) -> _Run:
    def run(command: list[str]) -> subprocess.CompletedProcess[str]:
        raise error

    return run


@pytest.mark.parametrize(
    ("run", "after", "status", "message"),
    [
        (_exits(0), "v2", "updated", ""),
        (_exits(0), "v1", "up_to_date", "The card data is already up to date (v1)."),
        (
            _exits(1, "fetch_cards: the card data does not load: bad\n"),
            "v1",
            "failed",
            f"{_NOT_UPDATED}the card data does not load: bad.{_UNCHANGED}",
        ),
        (
            _exits(1, "Traceback (most recent call last):\n  boom\n"),
            "v1",
            "failed",
            f"{_NOT_UPDATED}the download failed (exit code 1).{_UNCHANGED}",
        ),
        (_exits(3, "fetch_cards: not updated\n"), "v2", "not_applied", ""),
        (
            _raises(OSError("no python")),
            "v1",
            "failed",
            (f"{_NOT_UPDATED}the fetch could not be started: no python.{_UNCHANGED}"),
        ),
        (
            _exits(2),
            "v1",
            "failed",
            f"{_NOT_UPDATED}the download ended with exit code 2.{_UNCHANGED}",
        ),
    ],
    ids=[
        "updated",
        "up-to-date",
        "failed",
        "traceback",
        "exit-3",
        "not-started",
        "other-exit",
    ],
)
def test_update_card_data_outcomes(
    monkeypatch: pytest.MonkeyPatch,
    run: _Run,
    after: str,
    status: str,
    message: str,
) -> None:
    found = _fetch(monkeypatch, run, "v1", after)
    assert (found.status, found.version, found.message) == (status, after, message)


def test_update_card_data_reads_a_multi_line_403(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    found = _fetch(monkeypatch, _exits(1, _FORBIDDEN), "v1", "v1")
    assert found.message == (
        f"{_NOT_UPDATED}could not download https://fabtcg.com/x: Client error "
        "'403 Forbidden' For more information check: "
        f"https://developer.mozilla.org/403 (fabtcg.com refused).{_UNCHANGED}"
    )


@pytest.mark.parametrize("test_db", [False, True])
def test_update_card_data_passes_the_app_db(
    monkeypatch: pytest.MonkeyPatch, *, test_db: bool
) -> None:
    services.core.use_options(AppOptions(test_db=test_db))
    commands: list[list[str]] = []

    def run(command: list[str]) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    _fetch(monkeypatch, run, "v1", "v1")
    assert commands == [["--db", str(db_path())]]
    users = store_db.resolve_db_path()
    assert (db_path() == users) is (not test_db)


# --- Legality overrides -----------------------------------------------------------


@pytest.fixture
def overridden_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Install the sample card data and an override banning Sink Below in CC.

    Yields the version.
    """
    fixtures = Path(__file__).parents[1] / "fixtures"
    files = {
        CARD_FILE: (fixtures / "cards_sample.csv").read_bytes(),
        LEGALITY_FILE: (fixtures / "legality_sample.json").read_bytes(),
    }
    sums = hash_file_content(files)
    version = card_data_version(dt.date(2026, 11, 15), hashlib.sha256(sums).hexdigest())
    folder = tmp_path / "cards" / version
    folder.mkdir(parents=True)
    for name, content in (files | {HASH_FILE: sums}).items():
        (folder / name).write_bytes(content)
    path = tmp_path / "overrides.toml"
    path.write_text('[[card]]\nname = "Sink Below"\ncc = "banned"\n', encoding="utf-8")
    monkeypatch.setattr(database_module, "DEFAULT_DATA_DIR", folder.parent)
    monkeypatch.setattr(overrides_module, "DEFAULT_OVERRIDES_FILE", path)
    services.core._card_database.clear()
    yield version
    services.core._card_database.clear()


def test_card_database_applies_overrides(overridden_data: str) -> None:
    assert services.core._card_database(overridden_data).get(SINK).banned[Format.CC]


def test_old_card_data_applies_overrides(overridden_data: str) -> None:
    assert services.core.load_old_card_data(overridden_data).get(SINK).banned[Format.CC]


class _CountingLoad:
    """Stands in for ``CardDatabase``: counts loads, each taking a little while."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def load(self, version: str, overrides: object = None) -> object:
        self.calls.append(version)
        time.sleep(0.05)
        return object()


@pytest.fixture
def counting_load(monkeypatch: pytest.MonkeyPatch) -> Iterator[_CountingLoad]:
    fake = _CountingLoad()
    monkeypatch.setattr(services.core, "CardDatabase", fake)
    services.core._card_database.clear()
    yield fake
    services.core._card_database.clear()


def test_card_database_is_cached_per_version(counting_load: _CountingLoad) -> None:
    first = services.core._card_database("v1")
    assert services.core._card_database("v1") is first
    services.core._card_database("v2")
    assert services.core._card_database("v1") is not first  # only the newest is kept
    assert counting_load.calls == ["v1", "v2", "v1"]


def test_two_threads_load_the_card_data_once(counting_load: _CountingLoad) -> None:
    found: list[object] = []
    threads = [
        threading.Thread(target=lambda: found.append(services.core._card_database("v")))
        for _ in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert counting_load.calls == ["v"]
    assert found[0] is found[1]


def test_a_failed_opening_is_not_cached(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[str] = []

    def refuse_once(path: str) -> None:
        calls.append(path)
        if len(calls) == 1:
            raise store_db.LibraryFileError(path, "refused")

    monkeypatch.setattr(services.core, "open_library", refuse_once)
    services.core._opened.clear()
    target = str(tmp_path / "x.db")
    with pytest.raises(store_db.LibraryFileError):
        services.core._opened(target)
    services.core._opened(target)
    services.core._opened(target)
    assert len(calls) == 2
    services.core._opened.clear()


def test_the_first_update_works_before_any_card_data_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def never() -> str:
        msg = "no card data"
        raise CardDataMissingError(msg)

    versions = [never, lambda: "v1"]

    def installed() -> str:
        return versions.pop(0)()

    monkeypatch.setattr(services.core, "installed_version", installed)
    monkeypatch.setattr(services.core, "run_fetch", _exits(0))
    found = services.update_card_data()
    assert (found.status, found.version) == ("updated", "v1")
    versions[:] = [never, never]
    monkeypatch.setattr(services.core, "run_fetch", _exits(1, "fetch_cards: down\n"))
    failed = services.update_card_data()
    assert (failed.status, failed.version) == ("failed", "")
