"""Streamlit ``AppTest`` smoke tests of the whole app on a temp database.

The autouse fixture points ``FAB_SIDEBOARD_DB`` at a tmp file, so the app
never touches the user's library. Tests that load the pinned card data are
slow (and skip without it); the startup error screens need none.
"""

import dataclasses
import sqlite3
import subprocess
import sys
import time
from collections import Counter
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from fab_sideboard_companion.cards import database, overrides
from fab_sideboard_companion.cards.database import (
    CardDatabase,
    CardDataMissingError,
)
from fab_sideboard_companion.changes.matchup_import import (
    MatchupImportError,
    StaleMatchupImportError,
)
from fab_sideboard_companion.changes.sync_stage import SyncError
from fab_sideboard_companion.changes.sync_target import NEW_DECK, SyncTarget
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import (
    Format,
    MatchupStatus,
    NoticeKind,
    PdfSplitMode,
    Pitch,
    PitchDisplay,
    PlanKind,
    TurnOrder,
)
from fab_sideboard_companion.domain.flags import Flag, FlagLevel
from fab_sideboard_companion.domain.hero_names import (
    DEFAULT_HERO_NICKNAMES,
    HeroNicknames,
)
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.pitch_warning import (
    ColorWarning,
    PitchWarningSettings,
)
from fab_sideboard_companion.domain.rules import GENERAL, AddCut, Condition, Rule
from fab_sideboard_companion.domain.tags import GO_FIRST
from fab_sideboard_companion.engine.suggestions import SharedOpponentTag
from fab_sideboard_companion.importers import InputKind, ParsedExports
from fab_sideboard_companion.importers.fabrary.pdf import (
    FabraryMatchup,
    FabraryPdfExport,
    PdfCardLine,
    SheetColumn,
)
from fab_sideboard_companion.pdf.render import FittedPdf
from fab_sideboard_companion.pdf.settings import (
    PageSize,
    SheetField,
)
from fab_sideboard_companion.store import (
    new_cards,
    plans,
    repo,
    resolution,
    throwaway_db,
)
from fab_sideboard_companion.store.db import get_engine, get_session, resolve_db_path
from fab_sideboard_companion.store.models import decode_choice
from fab_sideboard_companion.ui import (
    export_views,
    icons,
    markup,
    matchup_views,
    rule_views,
    services,
    state,
    views,
)
from fab_sideboard_companion.ui.card_update_views import (
    FetchOutcome,
    FetchStatus,
)
from fab_sideboard_companion.ui.import_box import ImportItem
from fab_sideboard_companion.ui.markup import label, line_label
from fab_sideboard_companion.ui.models import DroppedFile, ItemChip, WornState
from fab_sideboard_companion.ui.screens import deck as deck_screen
from fab_sideboard_companion.ui.screens import drop_box, loadout
from fab_sideboard_companion.ui.screens.startup import TEST_DB_BANNER
from tests.changes.test_review import submit_moved, three_plans
from tests.factories import (
    FILLERS,
    FUTURE_HERO,
    SAMPLE_HERO,
    SIDE_FILLERS,
    SPARE_HEAD,
    clean_decklist,
    sage_decklist,
    write_pre_living_legend_data,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import SimpleNamespace
    from typing import NoReturn

    from streamlit.testing.v1.element_tree import (
        Button,
        Multiselect,
        NumberInput,
        Selectbox,
        TextInput,
        Toggle,
    )

    from fab_sideboard_companion.engine.suggestions import Suggestion
    from fab_sideboard_companion.ui import suggestion_views

APP = Path(services.__file__).parent.parent / "app.py"
FABRARY = Path(__file__).parents[1] / "fixtures" / "fabrary"
TIMEOUT = 60
SINK_RED = CardKey("Sink Below", Pitch.RED)
STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)


def pk(hero: str) -> PlanKey:
    """Return the plain matchup's key."""
    return PlanKey(CardKey(hero))


def start() -> AppTest:
    """Run the app once and check it raised nothing."""
    app = AppTest.from_file(str(APP), default_timeout=TIMEOUT).run()
    assert not app.exception, app.exception
    return app


def click(app: AppTest, label: str) -> AppTest:
    """Click the main-area button ``label`` and rerun."""
    button = next(b for b in app.main.button if b.label == label)
    assert not button.disabled, f"{label} is disabled"
    button.click().run()
    assert not app.exception, app.exception
    return app


def read_text(app: AppTest, name: str) -> AppTest:
    """Paste a fixture card list txt into the Import Deck box and import it."""
    return paste_text(app, (FABRARY / name).read_text(encoding="utf-8"))


def pasted(text: str) -> ImportItem:
    """Return the box's item for a pasted card list txt."""
    return ImportItem(InputKind.TEXT, None, len(text.encode()), text)


def dropped_pdf(name: str, data: bytes) -> ImportItem:
    """Return the box's item for a dropped registration pdf."""
    return ImportItem(InputKind.PDF, name, len(data), data)


def fill_box(app: AppTest, *items: ImportItem) -> AppTest:
    """Put items in the Import Deck box (AppTest can't drive the component)."""
    app.session_state[state.IMPORT_ITEMS] = items
    app.run()
    assert not app.exception, app.exception
    return app


def paste_text(app: AppTest, text: str) -> AppTest:
    """Paste a card list txt into the Import Deck box and import it."""
    return click(fill_box(app, pasted(text)), "Import")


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

    monkeypatch.setattr(services, "installed_version", missing)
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
    monkeypatch.setattr(services, "installed_version", lambda: version)
    services._card_database.clear()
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
    monkeypatch.setattr(services, "installed_version", lambda: "sample-1")
    path = overrides.DEFAULT_OVERRIDES_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("[[card]\n", encoding="utf-8")
    services._card_database.clear()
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
    real_upgrade = services.upgrade_database

    def upgrade(path: str) -> Path:
        real_upgrade(path)
        return backup

    monkeypatch.setattr(services, "upgrade_database", upgrade)
    services._upgraded.clear()
    services._announced.clear()

    def missing() -> str:
        msg = "card data version not found; run scripts/fetch_cards.py"
        raise CardDataMissingError(msg)

    monkeypatch.setattr(services, "installed_version", missing)
    app = start()
    assert app.error[0].value.startswith("**The card data can't be loaded.**")
    assert backup.name in app.info[0].value
    monkeypatch.setattr(
        services,
        "library",
        lambda: services.Library(get_engine(resolve_db_path()), db),
    )
    app.run()
    assert not app.exception, app.exception
    assert [backup.name in toast.value for toast in app.toast] == [True]
    app.run()
    assert not app.toast  # once per process
    services._upgraded.clear()
    services._announced.clear()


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

    monkeypatch.setattr(services, "installed_version", missing)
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


# --- Import, sync, delete (pinned card data) ----------------------------------------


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


@pytest.mark.slow
def test_text_import_with_loadout_pick_resync_and_delete(
    pinned_card_db: CardDatabase,
) -> None:
    app = read_text(start(), "cindra_overflow.txt")
    # A new deck is created at once; its open loadout pick waits on the deck page.
    assert [s.value for s in app.success] == ["Created Finalizing Deck."]
    assert [t.value for t in app.title] == ["Finalizing Deck"]
    assert [(m.label, m.value) for m in app.metric] == [
        ("Decklist", "80"),
        ("Main Cards", "80"),
        ("Sideboard Cards", "0"),
    ]
    assert "Default loadout" in [s.value for s in app.subheader]
    assert not has_key(app, "deck_edit_save")  # nothing changed yet
    app = click_key(answer_loadout(app), "deck_edit_save")
    assert app.success[0].value.startswith("Saved Finalizing Deck")
    # Re-sync the same export: the link matches, nothing changed.
    app.sidebar.button[0].click().run()
    app = read_text(app, "cindra_overflow.txt")
    assert app.success[0].value.startswith("No changes.")
    app = click(app, "Done")
    assert app.success[0].value == (
        "Synced Finalizing Deck: no new version: the decklist is unchanged."
    )
    # Pitch as dots: saved app-wide in the database.
    pitch = app.sidebar.radio(key="pitch_radio")
    pitch.set_value(PitchDisplay.DOTS).run()
    with get_session(get_engine(resolve_db_path())) as session:
        assert repo.get_pitch_display(session) is PitchDisplay.DOTS
    # Delete: the confirm button ignores clicks for a moment after opening.
    app = click(app, "Delete deck")
    app.session_state[state.DELETE_OPENED_AT] = time.monotonic() - 5
    app.run()
    confirm = next(b for b in app.button if b.label == "Delete permanently")
    assert not confirm.disabled
    confirm.click().run()
    assert not app.exception, app.exception
    assert app.success[0].value == "Deleted Finalizing Deck."
    assert [t.value for t in app.title] == ["Import Deck"]


@pytest.mark.slow
def test_text_and_pdf_import(pinned_card_db: CardDatabase) -> None:
    """Both exports in the box (AppTest can't drive the component)."""
    data = (FABRARY / "deck1.pdf").read_bytes()
    text = (FABRARY / "deck1.txt").read_text(encoding="utf-8")
    app = fill_box(start(), pasted(text), dropped_pdf("deck1.pdf", data))
    app = click(app, "Import")
    assert [s.value for s in app.success] == ["Created Current."]
    assert any(
        "Split: inferred from Fabrary's matchups" in m.value for m in app.markdown
    )
    # Zyggy's main-deck equipment overflows the head and the hands: answer.
    app = pick_loadout(app)
    metrics = {m.label: int(m.value) for m in app.metric}
    assert metrics["Sideboard Cards"] > 0
    assert metrics["Main Cards"] + metrics["Sideboard Cards"] == metrics["Decklist"]


def can_save(app: AppTest) -> bool:
    return has_key(app, "deck_edit_save") and not by_key(app, "deck_edit_save").disabled


def answer_loadout(app: AppTest) -> AppTest:
    """Answer the Deck tab's open loadout pick until "Save" is enabled.

    Leaves a pending group empty, else wears an item (one click at a time).
    """
    for _ in range(20):
        if can_save(app):
            break
        buttons = [
            b for b in app.main.button if (b.key or "").startswith("leave_empty")
        ]
        buttons = buttons or [
            b
            for b in app.main.button
            if (b.key or "").startswith("eq__")
            and not b.disabled
            and b.proto.type != "primary"
        ]
        buttons[0].click().run()
        assert not app.exception, app.exception
    return app


def pick_loadout(app: AppTest) -> AppTest:
    """Answer the open deck's loadout pick on the Deck tab and save."""
    return click_key(answer_loadout(app), "deck_edit_save")


def create_cindra() -> AppTest:
    """Start the app, create the Cindra deck from its txt and pick its loadout."""
    app = read_text(start(), "cindra_overflow.txt")
    assert [s.value for s in app.success] == ["Created Finalizing Deck."]
    return pick_loadout(app)


@pytest.mark.slow
def test_import_failure_lists_the_problems(pinned_card_db: CardDatabase) -> None:
    text = (FABRARY / "soul_of_existence.txt").read_text(encoding="utf-8")
    unknown = "".join(f"1x Unreal Card {number} (red)\n" for number in range(8))
    soul = "1x Soul of Existence (purple)\n"
    text = text.replace("Boneseer Skullcap", "Boneseer Skullcrown")
    text = text.replace(soul, soul + unknown)
    app = paste_text(start(), text)
    body = app.error[0].value
    assert body.startswith("**The card list txt can't be imported:**")
    assert "line 6: unknown card: Boneseer Skullcrown" in body
    assert [e.label for e in app.main.expander] == ["Show all 9 problems"]
    assert [t.value for t in app.title] == ["Import Deck"]


@pytest.mark.slow
def test_link_held_by_another_hero_offers_only_a_new_deck(
    pinned_card_db: CardDatabase,
) -> None:
    app = create_cindra()
    app.sidebar.button[0].click().run()
    app = read_text(app, "deck2.txt")
    assert "A sync can't change a deck's hero" in app.error[0].value
    assert [b.label for b in app.main.button] == ["Import as a new deck", "Cancel"]
    app = click(app, "Import as a new deck")
    assert app.success[0].value.startswith("Created Latvia National Championship")
    assert "No general rules yet." in [i.value for i in app.info]
    assert len(app.sidebar.radio(key=state.DECK_RADIO).options) == 2


@pytest.mark.slow
def test_pdf_only_choice_then_stale_stage_again(
    pdf_card_db: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Cindra as in the data the fixtures were exported with (``pdf_card_db``).
    monkeypatch.setattr(services, "_card_database", lambda _version: pdf_card_db)
    app = create_cindra()
    deck_id = state.OPEN_DECK
    data = (FABRARY / "cindra_overflow.pdf").read_bytes()
    app.sidebar.button[0].click().run()
    app = click(fill_box(app, dropped_pdf("c.pdf", data)), "Import")
    assert [t.value for t in app.title] == ["Where should this export go?"]
    where = app.main.radio[0]
    assert where.value == "Sync into an existing deck"  # the open deck preselects
    app = click(app, "Continue")
    assert [t.value for t in app.title] == ["Review the sync into Finalizing Deck"]
    # The deck changes under the stage: confirming it is stale.
    services.set_pdf_split_mode(
        int(str(app.session_state[deck_id])), PdfSplitMode.INFER
    )
    app = click(app, "Confirm sync")
    assert "changed since this sync was staged" in app.error[0].value
    app = click(app, "Stage again")
    app = click(app, "Confirm sync")
    assert app.success[0].value.startswith("Synced Finalizing Deck")


# --- Fast app tests on the sample card data ------------------------------------------


@pytest.fixture
def sample_app(monkeypatch: pytest.MonkeyPatch, db: CardDatabase) -> None:
    """Run the app on the tmp database with the sample cards (no pinned data)."""
    monkeypatch.setattr(
        services,
        "library",
        lambda: services.Library(get_engine(services.db_path()), db),
    )


def paste(app: AppTest, text: str) -> AppTest:
    """Paste ``text`` into the Import Deck box and import it."""
    return paste_text(app, text)


def saved_deck(text: str) -> int:
    """Create a deck from a sample export through the services; return its id."""
    services.open_library()
    parsed = services.parse_inputs(text, None)
    return services.confirm_sync(services.stage_sync(parsed, NEW_DECK)).deck_id


def open_deck(deck_id: int) -> AppTest:
    """Start the app with ``deck_id`` open."""
    app = AppTest.from_file(str(APP), default_timeout=TIMEOUT)
    app.session_state[state.OPEN_DECK] = deck_id
    app.run()
    assert not app.exception, app.exception
    return app


def test_leave_empty_hands_enables_save(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    """Owner decision: a group can be left empty (here: no weapon at all)."""
    arena = "1x Talishar, the Lost Prince\n1x Parry Blade\n1x Teklo Base Head"
    app = paste(start(), text_export(arena=arena))
    app = click(app, "Leave empty")
    app = click_key(app, "deck_edit_save")
    assert app.success[0].value.startswith("Saved Test deck")
    assert worn(app, "Hands") == []
    assert not has_key(app, "deck_edit_save")


def test_deck_page_counts_and_checks(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    text_export: Callable[..., str],
) -> None:
    deck_id = saved_deck(text_export())
    app = open_deck(deck_id)
    assert [(m.label, m.value) for m in app.metric] == [
        ("Decklist", "9"),
        ("Main Cards", "9"),
        ("Sideboard Cards", "0"),
    ]
    captions = [c.value for c in app.main.caption]
    assert "8 deck cards + 1 equipment" in captions
    assert "0 deck cards + 0 equipment cards" in captions
    assert "Deck checks" in [s.value for s in app.subheader]
    flags = services.deck_view(deck_id).flags
    assert flags
    groups = {"error": "Errors", "warning": "Warnings", "info": "Info"}
    expected = {groups[f.level.value] for f in flags}
    shown = {
        title
        for title in groups.values()
        if any(m.value.startswith(f"**{title} (") for m in app.markdown)
    }
    assert shown == expected  # only the groups with messages
    monkeypatch.setattr(services, "deck_flags", lambda *_args: ())
    app.run()
    assert "Deck checks" not in [s.value for s in app.subheader]


def test_messages_keep_pitch_words_with_dots_on(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    text_export: Callable[..., str],
) -> None:
    """Owner decision: dots only in card listings, never in alerts.

    Also the deck page's decklist shows dots and the sidebar radio says so.
    """
    services.open_library()
    services.set_pitch_display(PitchDisplay.DOTS)
    wrong = text_export().replace("Sink Below (red)", "Sink Below (blue)")
    body = paste(start(), wrong).error[0].value
    assert "Sink Below (blue)" in body
    assert "Sink Below (red)" in body  # the suggestion
    assert "<span" not in body
    deck_id = saved_deck(text_export())
    message = "3 copies of Sink Below (red), at most 2 allowed"
    flag = Flag.create(FlagLevel.WARNING, "test.flag", message, "Sink Below")
    monkeypatch.setattr(services, "deck_flags", lambda *_args: (flag,))
    app = open_deck(deck_id)
    assert [w.value for w in app.warning] == [message]
    assert not [m for m in app.markdown if "<div style=" in m.value]
    main = next(m.value for m in app.markdown if "Sink Below" in m.value)
    assert 'Sink Below <span style="color:#d01007' in main  # the decklist
    assert "Sink Below (red)" not in main
    assert app.sidebar.radio(key="pitch_radio").value is PitchDisplay.DOTS


def test_delete_guard_ignores_early_clicks(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app = click(open_deck(saved_deck(text_export())), "Delete deck")
    # Opened "just now", whatever the machine's speed: the guard is still on.
    app.session_state[state.DELETE_OPENED_AT] = time.monotonic() + 60
    app.run()
    confirm = next(b for b in app.button if b.label == "Delete permanently")
    assert confirm.disabled
    app.session_state[state.DELETE_OPENED_AT] = time.monotonic() - 5
    app.run()
    confirm = next(b for b in app.button if b.label == "Delete permanently")
    assert not confirm.disabled
    confirm.click().run()
    assert app.success[0].value == "Deleted Test deck."
    assert services.list_decks() == []


def click_dialog(app: AppTest, key: str, rerun_spy: list[str]) -> None:
    """Click the dialog button ``key``: it must rerun the whole app."""
    button = next(b for b in app.button if b.key == key)
    rerun_spy.clear()
    button.click().run()
    assert not app.exception, app.exception
    assert "app" in rerun_spy


def test_deck_delete_cancel_reruns_app(
    sample_app: None, text_export: Callable[..., str], rerun_spy: list[str]
) -> None:
    deck_id = saved_deck(text_export())
    app = click(open_deck(deck_id), "Delete deck")
    click_dialog(app, "delete_cancel", rerun_spy)
    assert app.session_state[state.DELETE_OPENED_AT] is None
    assert [d.deck_id for d in services.list_decks()] == [deck_id]


def test_open_deck_deleted_elsewhere(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    """Another tab deleted the open deck: it and the import flow are dropped."""
    deck_id = saved_deck(text_export())
    other = saved_deck(text_export(name="Other"))
    app = open_deck(deck_id)
    app.session_state[state.SIDE_EDITS] = {}
    services.delete_deck(deck_id)
    app.run()
    assert not app.exception, app.exception
    assert app.session_state[state.OPEN_DECK] is None
    assert not edits(app)
    assert "no longer exists" in app.info[0].value
    assert [s.value for s in app.subheader] == ["No deck open"]
    assert app.sidebar.radio(key=state.DECK_RADIO).options == ["Other"]
    assert other != deck_id


@pytest.mark.parametrize(
    ("prefix", "value"),
    [("turn_default", TurnOrder.FIRST), ("split_mode", PdfSplitMode.KEEP)],
)
def test_setting_of_a_deck_deleted_elsewhere(
    sample_app: None,
    text_export: Callable[..., str],
    prefix: str,
    value: TurnOrder | PdfSplitMode,
) -> None:
    """Changing a Deck setting after another tab deleted the deck: no crash (#107)."""
    deck_id = saved_deck(text_export())
    app = open_deck(deck_id)
    services.delete_deck(deck_id)
    app.radio(key=f"{prefix}_{deck_id}").set_value(value).run()
    assert not app.exception, app.exception
    assert app.session_state[state.OPEN_DECK] is None
    assert "no longer exists" in app.info[0].value


def test_deck_gone_between_list_and_page(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    text_export: Callable[..., str],
) -> None:
    """A deck deleted after the sidebar listed it: back to the deck list."""
    deck_id = saved_deck(text_export())

    def gone(_deck_id: int) -> None:
        msg = "gone"
        raise repo.DeckNotFoundError(msg)

    monkeypatch.setattr(services, "deck_view", gone)
    app = open_deck(deck_id)
    assert app.session_state[state.OPEN_DECK] is None
    assert [s.value for s in app.subheader] == ["No deck open"]


def test_cancel_forgets_the_edit(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app = edit_new_deck(text_export())
    app = click_key(app, sink(app, "side"))
    app = click_key(app, "deck_edit_cancel")
    assert not edits(app)
    assert not has_key(app, "deck_edit_save")
    assert any(m.value == "#### Main 8 · Sideboard 0" for m in app.markdown)


def drive_box(monkeypatch: pytest.MonkeyPatch, *sent: object) -> None:
    """Replace the drop box: each click on "Send" delivers the next payload."""
    payloads = iter(sent)

    def mount(*, filled: bool, on_added: Callable[[], None]) -> None:
        st.button("Send", key="fake_box", on_click=on_added, help=str(filled))

    monkeypatch.setattr(drop_box, "mount", mount)
    monkeypatch.setattr(drop_box, "added", lambda: next(payloads))


def test_sidebar_credits_the_icons(sample_app: None) -> None:
    app = start()
    assert icons.CREDIT in [c.value for c in app.sidebar.caption]


def test_drop_box_callback(sample_app: None, monkeypatch: pytest.MonkeyPatch) -> None:
    big = {"name": "scan.pdf", "size": 3 * 1024 * 1024, "data": None}
    drive_box(monkeypatch, [big], [{"text": "Name: x", "size": 7}])
    app = start()
    assert app.button(key="import_run").disabled
    app.button(key="fake_box").click().run()
    assert app.error[0].value.startswith("scan.pdf is 3.0 MB")
    assert app.button(key="import_run").disabled
    app.button(key="fake_box").click().run()
    assert not app.error
    assert not app.button(key="import_run").disabled
    assert app.session_state[state.IMPORT_ITEMS] == (pasted("Name: x"),)


def test_import_page_lists_and_removes_items(sample_app: None) -> None:
    app = start()
    assert [t.value for t in app.title] == ["Import Deck"]
    assert [b.label for b in app.main.button] == ["Import"]
    assert app.button(key="import_run").disabled
    assert "A new deck is created at once; a sync saves nothing until you confirm." in [
        c.value for c in app.caption
    ]
    item = ImportItem(InputKind.PDF, "**a** :red[x].pdf", 2048, b"%PDF-")
    app.session_state[state.IMPORT_BOX_ERROR] = ("old refusal",)
    app = fill_box(app, pasted("- Name: x\nmore"), item)
    assert [e.value for e in app.error] == ["old refusal"]
    shown = [m.value for m in app.main.markdown]
    assert "**Pasted text** · 2 lines" in shown
    assert f"**{label('**a** :red[x].pdf')}** · PDF · 2 KB" in shown
    assert line_label("- Name: x") in [c.value for c in app.caption]
    app = click_key(app, "import_remove_text")
    assert app.session_state[state.IMPORT_ITEMS] == (item,)
    assert not app.error


def test_box_survives_a_failed_first_import(sample_app: None) -> None:
    app = paste(start(), "not a card list")
    assert app.error
    assert [i.data for i in app.session_state[state.IMPORT_ITEMS]] == [
        "not a card list"
    ]
    # Still the first run: no deck to go back to.
    assert [b.label for b in app.main.button if b.label == "Cancel"] == []


def test_box_is_emptied_by_leaving_the_import(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    unlinked = text_export(name="Other").split("\nSee the full")[0]
    for leave in ("Cancel", "sidebar", "open", "confirm"):
        app = fill_box(import_page(), pasted(unlinked))
        if leave == "Cancel":
            app = click(app, "Cancel")
        elif leave == "sidebar":
            app.sidebar.button[0].click().run()
        elif leave == "open":
            app.sidebar.radio(key=state.DECK_RADIO).set_value(deck_id).run()
        else:
            app = click(app, "Import")
            app.main.radio[0].set_value("Create a new deck").run()
            app = click(app, "Continue")
        assert state.IMPORT_ITEMS not in app.session_state, leave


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


def import_page() -> AppTest:
    """Start the app on the import page."""
    app = start()
    app.sidebar.button[0].click().run()
    return app


def _title_of(app: AppTest) -> str:
    return app.title[0].value


def test_rename_from_deck_page(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    app = open_deck(deck_id)
    assert _title_of(app) == "Test deck"
    app = click(app, "Rename")
    box = app.text_input(key=f"rename_input_{deck_id}")
    assert box.value == "Test deck"
    # A blank name is refused with the message and nothing changes.
    box.set_value("   ")
    app = click(app, "Save")
    assert "A deck name can't be blank." in [w.value for w in app.warning]
    assert services.deck_view(deck_id).name == "Test deck"
    # Cancel keeps the name.
    app = click(app, "Cancel")
    assert _title_of(app) == "Test deck"
    # Save trims, renames, shows a toast and leaves the rename box.
    app = click(app, "Rename")
    app.text_input(key=f"rename_input_{deck_id}").set_value("  Kano Aggro  ")
    app = click(app, "Save")
    assert _title_of(app) == "Kano Aggro"
    assert [t.value for t in app.toast] == ["Renamed to Kano Aggro"]
    assert app.sidebar.radio(key=state.DECK_RADIO).options == ["Kano Aggro"]
    # The next run shows the Rename button again, with no box.
    app.run()
    assert "Rename" in [b.label for b in app.main.button]


def test_rename_box_closes_when_switching_decks(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    first = saved_deck(text_export())
    second = saved_deck(text_export(name="Second").split("\nSee the full")[0])
    app = click(open_deck(first), "Rename")
    assert app.text_input(key=f"rename_input_{first}")
    app.sidebar.radio(key=state.DECK_RADIO).set_value(second).run()
    assert _title_of(app) == "Second"
    app.sidebar.radio(key=state.DECK_RADIO).set_value(first).run()
    assert _title_of(app) == "Test deck"
    assert "Rename" in [b.label for b in app.main.button]


def test_deck_page_shows_fabrary_name_when_different(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    app = open_deck(deck_id)
    assert not [m for m in app.markdown if m.value.startswith("Fabrary name:")]
    assert any("last modified " in c.value for c in app.main.caption)
    assert "01ARZ3NDEKTSV4RRFFQ69G5FAV" in [c.value for c in app.main.caption]
    services.rename_deck(deck_id, "Own name")
    app = open_deck(deck_id)
    assert [m.value for m in app.markdown if m.value.startswith("Fabrary name:")] == [
        "Fabrary name: **Test deck**"
    ]


def test_picker_shows_modified_time(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    saved_deck(text_export())
    app = open_deck(1)
    captions = app.sidebar.radio(key=state.DECK_RADIO).proto.captions
    assert captions[0].startswith("Dorinthea Ironsong · Classic Constructed")
    assert "modified " in captions[0]


def _share_link(deck_id: int, day: int) -> None:
    """Give the deck the placeholder link and a modified day in February."""
    with get_session(get_engine(services.db_path())) as session:
        deck = repo.get_deck(session, deck_id)
        repo.set_link(session, deck, "01ARZ3NDEKTSV4RRFFQ69G5FAV")
        deck.modified_at = datetime(2026, 2, day, 12, 0, tzinfo=UTC)
        session.commit()


def test_choice_preselects_link_match(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    older = saved_deck(text_export(name="Older"))
    unlinked = text_export(name="Newer").split("\nSee the full")[0]
    newer = saved_deck(unlinked)
    saved_deck(text_export(name="Plain").split("\nSee the full")[0])
    _share_link(older, 1)
    _share_link(newer, 5)
    app = paste(import_page(), text_export(name="Fabrary version"))
    assert [t.value for t in app.title] == ["Where should this export go?"]
    assert "2 saved decks have this export's Fabrary link" in app.info[0].value
    box = app.main.selectbox(key=state.CHOICE_DECK)
    assert box.value == newer
    now = datetime.now(UTC)  # local time zone: the shown time depends on it
    when = [
        views.format_modified(datetime(2026, 2, d, 12, tzinfo=UTC), now=now)
        for d in (5, 1)
    ]
    assert box.options[:2] == [
        f"Newer (Classic Constructed) · same link · modified {when[0]}",
        f"Older (Classic Constructed) · same link · modified {when[1]}",
    ]
    assert box.options[2].startswith("Plain (Classic Constructed) · modified ")
    captions = [c.value for c in app.main.caption]
    assert any(
        c.startswith("Preselected: the most recently modified deck with this link.")
        for c in captions
    )
    app = click(app, "Continue")
    assert next(t.value for t in app.title).startswith("Review the sync into Newer")


def test_review_shows_fabrary_name_change(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    services.rename_deck(deck_id, "My list")
    app = paste(import_page(), text_export(name="Renamed on Fabrary"))
    assert [t.value for t in app.title] == ["Review the sync into My list"]
    lines = [m.value for m in app.markdown]
    assert any(
        "Fabrary name changed from Test deck to Renamed on Fabrary" in v for v in lines
    )
    assert 'Your deck keeps its name "My list".' in [c.value for c in app.main.caption]
    app = click(app, "Confirm sync")
    view = services.deck_view(deck_id)
    assert (view.name, view.fabrary_name) == ("My list", "Renamed on Fabrary")


# --- The Default loadout section (#62) ------------------------------------------------

LANTERN = CardKey("Arcane Lantern")
PARRY = CardKey("Parry Blade")
TALISHAR = CardKey("Talishar, the Lost Prince")
FIT_ARENA = "1x Parry Blade\n1x Arcane Lantern"


def by_key(app: AppTest, key: str) -> Button:
    """Return the main-area button with widget ``key``."""
    return next(b for b in app.main.button if b.key == key)


def keys(app: AppTest, label: str) -> list[str]:
    """Return the widget keys of the main-area buttons labeled ``label``."""
    return [b.key for b in app.main.button if b.label == label and b.key]


def edits(app: AppTest) -> object:
    """Return the unsaved split moves (``None`` or empty: none)."""
    state_ = app.session_state
    if state.SIDE_EDITS not in state_:
        return None
    return state_[state.SIDE_EDITS]


def has_key(app: AppTest, key: str) -> bool:
    return any(b.key == key for b in app.main.button)


def click_key(app: AppTest, key: str) -> AppTest:
    """Click the main-area button with widget ``key`` and rerun."""
    button = by_key(app, key)
    assert not button.disabled
    button.click().run()
    assert not app.exception, app.exception
    return app


def item(app: AppTest, group: str, name: str, copy: int = 0) -> str:
    """Return the widget key of an item's button in the slot row ``group``."""
    end = f"__{name}__{copy}"
    return next(
        b.key
        for b in app.main.button
        if b.key
        and b.key.startswith("eq__")
        and b.key.split("__")[2] == group
        and b.key.endswith(end)
    )


def _slot(app: AppTest, group: str) -> list[tuple[str, bool]]:
    """Return (item name, highlighted) of the slot row ``group``, as drawn."""
    found: list[tuple[str, bool]] = []
    for button in app.main.button:
        parts = (button.key or "").split("__")
        if parts[0] == "eq" and parts[2] == group:
            found.append((parts[4], button.proto.type == "primary"))
    return found


def chips(app: AppTest, group: str) -> list[str]:
    """Return the item names of the slot row ``group``, as drawn."""
    return [name for name, _ in _slot(app, group)]


def worn(app: AppTest, group: str) -> list[str]:
    """Return the highlighted item names of the slot row ``group``."""
    return [name for name, highlighted in _slot(app, group) if highlighted]


def wear(app: AppTest, group: str, name: str) -> AppTest:
    return click_key(app, item(app, group, name))


def edit_new_deck(text: str) -> AppTest:
    """Import ``text`` as a new deck; its Deck tab is the editor."""
    return paste(start(), text)


def lantern_in_sideboard(text: str) -> AppTest:
    """Save a deck with the Arcane Lantern in the sideboard and open it."""
    services.open_library()
    staged = services.stage_sync(services.parse_inputs(text, None), NEW_DECK)
    moved = views.with_side(staged.decklist, services.library().cards, 1, {LANTERN: 1})
    return open_deck(services.confirm_sync(staged, decklist=moved).deck_id)


def test_deck_tab_shows_loadout_then_split_without_save(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app = edit_new_deck(text_export())
    shown = subheaders(app)
    assert shown.index("Default loadout") < shown.index("Main and sideboard")
    assert not has_key(app, "deck_edit")
    assert not has_key(app, "deck_edit_save")  # nothing changed yet
    assert not has_key(app, "deck_edit_cancel")


def test_one_click_wears_and_takes_off(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app = lantern_in_sideboard(text_export(arena=FIT_ARENA))
    assert chips(app, "Hands") == ["Arcane Lantern", "Parry Blade"]
    assert worn(app, "Hands") == ["Parry Blade"]
    app = wear(app, "Hands", "Arcane Lantern")
    assert worn(app, "Hands") == ["Arcane Lantern", "Parry Blade"]
    app = wear(app, "Hands", "Arcane Lantern")
    assert worn(app, "Hands") == ["Parry Blade"]
    app = wear(app, "Hands", "Arcane Lantern")
    app = click_key(app, "deck_edit_save")
    assert app.success[0].value == "Saved Test deck: a new version."
    deck_id = int(str(app.session_state[state.OPEN_DECK]))
    saved = services.deck_view(deck_id)
    assert saved.split_mode is PdfSplitMode.KEEP
    equipment = next(z for z in saved.zones if z.label == "Main-deck equipment")
    assert {line.key for line in equipment.lines} == {LANTERN, PARRY}
    assert worn(app, "Hands") == ["Arcane Lantern", "Parry Blade"]


def test_undone_edit_drops_state(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app = lantern_in_sideboard(text_export(arena=FIT_ARENA))
    app = wear(app, "Hands", "Arcane Lantern")
    assert has_key(app, "deck_edit_save")
    app = wear(app, "Hands", "Arcane Lantern")
    assert not has_key(app, "deck_edit_save")
    assert state.WORN not in app.session_state


def test_two_handed_swaps_in_one_click(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app = edit_new_deck(text_export(arena="1x Talishar, the Lost Prince"))
    app = click_key(app, sink(app, "side"))
    assert worn(app, "Hands") == ["Talishar, the Lost Prince"]
    app = wear(app, "Hands", "Talishar, the Lost Prince")
    assert worn(app, "Hands") == []


def test_edit_overflow_blocks_until_answered(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    arena = "1x Talishar, the Lost Prince\n1x Parry Blade\n1x Teklo Base Head"
    app = edit_new_deck(text_export(arena=arena))
    assert by_key(app, "leave_empty_hands").label == "Leave empty"
    assert any("leave it empty" in w.value for w in app.warning)
    assert worn(app, "Hands") == []
    app = click_key(app, sink(app, "side"))
    assert by_key(app, "deck_edit_save").disabled
    assert any("Pick hands to save." in c.value for c in app.caption)
    app = click_key(app, "leave_empty_hands")
    assert not by_key(app, "deck_edit_save").disabled
    assert any(c.value == "left empty" for c in app.caption)
    assert not any("leave it empty" in w.value for w in app.warning)
    # Wearing a candidate answers it too, and clears "left empty".
    app = wear(app, "Hands", "Talishar, the Lost Prince")
    assert not has_key(app, "leave_empty_hands")
    assert not any(c.value == "left empty" for c in app.caption)
    assert not by_key(app, "deck_edit_save").disabled


def test_edit_nothing_worn_blocks(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app = edit_new_deck(text_export(arena="1x Talishar, the Lost Prince"))
    app = wear(app, "Hands", "Talishar, the Lost Prince")
    assert by_key(app, "deck_edit_save").disabled
    assert views.NOTHING_EQUIPPED in [e.value for e in app.error]
    app = wear(app, "Hands", "Talishar, the Lost Prince")
    assert views.NOTHING_EQUIPPED not in [e.value for e in app.error]
    assert not has_key(app, "deck_edit_save")  # back to the saved loadout


def sink(app: AppTest, action: str) -> str:
    """Return the widget key of the Sink Below (red) row's ``action`` button."""
    return f"split_{action}_{SINK_RED}"


def test_split_move_buttons_move_one_copy(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app = edit_new_deck(text_export())
    assert any(m.value == "#### Main 8 · Sideboard 0" for m in app.markdown)
    assert by_key(app, sink(app, "main")).disabled
    app = click_key(app, sink(app, "side"))
    assert any(m.value == "#### Main 7 · Sideboard 1" for m in app.markdown)
    app = click_key(app, sink(app, "side"))
    assert app.session_state[state.SIDE_EDITS] == {SINK_RED: 2}
    assert any(m.value == "#### Main 6 · Sideboard 2" for m in app.markdown)
    app = click_key(app, sink(app, "main"))
    assert app.session_state[state.SIDE_EDITS] == {SINK_RED: 1}
    assert any(m.value == "#### Main 7 · Sideboard 1" for m in app.markdown)


def test_split_row_reset_restores_default(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app = edit_new_deck(text_export())
    app = click_key(app, sink(app, "side"))
    app = click_key(app, sink(app, "side"))
    app = click_key(app, sink(app, "reset"))
    assert not edits(app)  # back to the saved split
    assert any(m.value == "#### Main 8 · Sideboard 0" for m in app.markdown)
    assert not any("moved" in m.value for m in app.markdown)


def test_split_reset_shown_only_when_row_differs(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app = edit_new_deck(text_export())
    assert not [b for b in app.main.button if (b.key or "").startswith("split_reset_")]
    app = click_key(app, sink(app, "side"))
    assert [
        b.key for b in app.main.button if (b.key or "").startswith("split_reset_")
    ] == [sink(app, "reset")]
    assert any(":orange-badge[moved]" in m.value for m in app.markdown)


def test_split_has_no_equipment_tab(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app = edit_new_deck(text_export(arena="1x Talishar, the Lost Prince"))
    assert not [
        b
        for b in app.main.button
        if "Talishar" in (b.key or "") and (b.key or "").startswith("split_")
    ]


def test_split_move_keeps_loadout_and_reset_all_drops_it(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app = edit_new_deck(text_export(arena="1x Talishar, the Lost Prince"))
    assert state.WORN not in app.session_state
    app.session_state[state.WORN] = WornState({TALISHAR: 1})
    app = click_key(app, sink(app, "side"))
    assert state.WORN in app.session_state
    app = click(app, "Reset all rows")
    assert state.WORN not in app.session_state
    assert not edits(app)


def test_no_changes_review_has_no_loadout(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    text = text_export(arena=FIT_ARENA)
    app = open_deck(saved_deck(text))
    app.sidebar.button[0].click().run()
    app = paste(app, text)
    assert app.success[0].value.startswith("No changes.")
    assert "Default loadout" not in subheaders(app)
    app = click(app, "Done")
    assert app.success[0].value.startswith("Synced Test deck: no new version")


def test_deck_page_order_and_sideboard_equipment(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    services.open_library()
    parsed = services.parse_inputs(
        text_export(arena="1x Talishar, the Lost Prince\n1x Parry Blade"), None
    )
    staged = services.stage_sync(parsed, NEW_DECK)
    edited = views.with_side(staged.decklist, services.library().cards, 1, {PARRY: 1})
    deck_id = services.confirm_sync(staged, decklist=edited).deck_id
    app = open_deck(deck_id)
    assert [s.value for s in app.tabs[0].subheader] == [
        "Default loadout",
        "Main and sideboard",
        "Deck checks",
        "Decklist",
    ]
    order = [
        getattr(el, "label", None) or getattr(el, "value", el.type)
        for el in app.tabs[0]
        if el.type in {"expander", "subheader", "metric"}
    ]
    assert order[:2] == ["Deck settings", "Default loadout"]
    assert chips(app, "Hands") == ["Parry Blade", "Talishar, the Lost Prince"]
    assert worn(app, "Hands") == ["Talishar, the Lost Prince"]
    app = wear(app, "Hands", "Parry Blade")  # a 2H weapon gives way in one click
    assert worn(app, "Hands") == ["Parry Blade"]


def test_open_row_takes_one_click_per_item(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    arena = "1x Talishar, the Lost Prince\n1x Parry Blade\n1x Arcane Lantern"
    app = edit_new_deck(text_export(arena=arena))
    assert chips(app, "Hands") == [
        "Arcane Lantern",
        "Parry Blade",
        "Talishar, the Lost Prince",
    ]
    assert worn(app, "Hands") == []
    assert has_key(app, "leave_empty_hands")
    app = wear(app, "Hands", "Parry Blade")
    assert not has_key(app, "leave_empty_hands")
    app = wear(app, "Hands", "Arcane Lantern")
    assert worn(app, "Hands") == ["Arcane Lantern", "Parry Blade"]
    app = wear(app, "Hands", "Talishar, the Lost Prince")
    assert worn(app, "Hands") == ["Talishar, the Lost Prince"]
    assert not by_key(app, "deck_edit_save").disabled


MODULAR_ARENA = (
    "1x Teklo Base Head\n1x Achilles Accelerator\n2x Adaptive Plating\n"
    "1x Adaptive Dissolver"
)


def dash_export(text: str) -> str:
    return text.replace(
        "Hero: Dorinthea Ironsong", "Hero: Dash, Inventor Extraordinaire"
    )


def test_pending_modular_group_is_listed_and_answerable(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    """More modular items than free zones: the group has no row of its own."""
    app = edit_new_deck(dash_export(text_export(arena=MODULAR_ARENA)))
    assert has_key(app, "leave_empty_modular")
    app = click_key(app, "leave_empty_modular")
    # Answered, but nothing is worn yet (the contested zone items wait too).
    assert not has_key(app, "leave_empty_modular")
    assert views.NOTHING_EQUIPPED in [e.value for e in app.error]
    assert by_key(app, "deck_edit_save").disabled
    app = wear(app, "Head", "Teklo Base Head")
    assert not by_key(app, "deck_edit_save").disabled


def test_modular_slot_is_picked_and_saved(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app = edit_new_deck(dash_export(text_export(arena="1x Adaptive Plating")))
    assert worn(app, "Head") == ["Adaptive Plating"]
    assert "Adaptive Plating" not in chips(app, "Legs")  # all copies assigned
    app = wear(app, "Head", "Adaptive Plating")
    app = wear(app, "Legs", "Adaptive Plating")
    assert worn(app, "Legs") == ["Adaptive Plating"]
    assert worn(app, "Head") == []
    assert "Adaptive Plating" not in chips(app, "Head")  # all copies assigned
    app = click_key(app, "deck_edit_save")
    assert app.success[0].value.startswith("Saved Test deck")
    assert worn(app, "Legs") == ["Adaptive Plating"]


def test_leaving_the_deck_page_drops_the_edit(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app = lantern_in_sideboard(text_export(arena=FIT_ARENA))
    app = wear(app, "Hands", "Arcane Lantern")
    app.sidebar.button(key="nickname_open").click().run()
    assert state.WORN not in app.session_state
    app = click_key(app, "nick_back")
    assert not has_key(app, "deck_edit_save")
    assert worn(app, "Hands") == ["Parry Blade"]


def test_chip_label_adds_pitch_for_repeated_names() -> None:
    red = CardKey("Sink Below", Pitch.RED)
    blue = CardKey("Sink Below", Pitch.BLUE)
    other = CardKey("Parry Blade")
    keys_ = [red, blue, other]
    chip = ItemChip(red, "", worn=False)
    assert loadout._chip_label(chip, keys_) == "Sink Below (red)"
    chip = ItemChip(other, "", worn=False, note="2H", left=2)
    assert loadout._chip_label(chip, keys_) == "Parry Blade (2H) · 2 left"


# --- Review: Deck settings, split mode, Import log (#63) -------------------------------

PDF_SHEET = [
    (1, "Talishar, the Lost Prince", SheetColumn.EQUIPMENT),
    (3, "Sink Below", SheetColumn.WHITE_OR_RED),
    (1, "Hala Goldenhelm", SheetColumn.WHITE_OR_RED),
    (2, "Glistening Steelblade", SheetColumn.YELLOW),
    (2, "Blood on Her Hands", SheetColumn.YELLOW),
]
SPLIT_RADIO = "review_split_mode"


def pdf_only(
    monkeypatch: pytest.MonkeyPatch,
    sheet: list[tuple[int, str, SheetColumn]] | None = None,
    *,
    hero: str = "Dorinthea Ironsong",
    options: tuple[Format, ...] = (Format.CC, Format.LL),
) -> None:
    """Make the next "Import" read a decklist registration pdf of the sample deck."""
    lines = tuple(
        PdfCardLine(name=name, count=count, column=column, page=1, line=number)
        for number, (count, name, column) in enumerate(sheet or PDF_SHEET, start=1)
    )
    parsed = ParsedExports(
        text=None,
        pdf=FabraryPdfExport(hero=hero, lines=lines, matchups=()),
        hero=hero,
        deck_link=None,
        hero_key=CardKey(hero),
        format=None,
        format_options=options,
    )
    monkeypatch.setattr(services, "parse_items", lambda _items: parsed)


def new_pdf_review(monkeypatch: pytest.MonkeyPatch) -> AppTest:
    pdf_only(monkeypatch)
    return new_deck_as_cc(paste(start(), "pdf"))


def format_box(app: AppTest) -> Selectbox:
    return next(box for box in app.main.selectbox if box.label == "Format")


def pick_format(app: AppTest, deck_format: Format) -> AppTest:
    format_box(app).set_value(deck_format).run()
    assert not app.exception, app.exception
    return app


def new_deck_as_cc(app: AppTest) -> AppTest:
    """Pick CC on the format step and create the deck."""
    return click(pick_format(app, Format.CC), "Create a new deck")


def sync_pdf_review(
    monkeypatch: pytest.MonkeyPatch,
    text: str,
    sheet: list[tuple[int, str, SheetColumn]] | None = None,
) -> tuple[AppTest, int]:
    deck_id = saved_deck(text)
    app = open_deck(deck_id)
    pdf_only(monkeypatch, sheet)
    app.sidebar.button[0].click().run()
    app = paste(app, "pdf")
    app = click(app, "Continue")
    assert [t.value for t in app.title] == ["Review the sync into Test deck"]
    return app, deck_id


def pick_split_mode(app: AppTest, mode: PdfSplitMode) -> AppTest:
    app.radio(key=SPLIT_RADIO).set_value(mode).run()
    assert not app.exception, app.exception
    return app


def subheaders(app: AppTest) -> list[str]:
    return [s.value for s in app.subheader]


# --- The format of a registration-pdf-only new deck (#40) ---------------------------

NO_SAVED_DECK = (
    "Nothing is saved yet. No saved deck has the hero {}, so this export becomes a "
    "new deck."
)
FORMAT_CAPTION = (
    "A decklist registration pdf states no format, and {} is legal in Classic "
    "Constructed and Living Legend. Later syncs keep the format you pick."
)
NOWHERE_WARNING = (
    "{} is not legal in any format. Pick the format the deck is for: the deck page "
    "will show the hero's legality error."
)


def button(app: AppTest, text: str) -> Button:
    return next(b for b in app.main.button if b.label == text)


def format_line(app: AppTest) -> str:
    return next(m.value for m in app.markdown if "**Format:**" in m.value)


@pytest.mark.slow
def test_pdf_only_new_deck_asks_for_the_format(pinned_card_db: CardDatabase) -> None:
    data = (FABRARY / "deck1.pdf").read_bytes()
    app = click(fill_box(import_page(), dropped_pdf("deck1.pdf", data)), "Import")
    assert [t.value for t in app.title] == ["Where should this export go?"]
    assert "**Format:** choose below" in format_line(app)
    assert [i.value for i in app.info] == [NO_SAVED_DECK.format("Zyggy Starlight")]
    box = format_box(app)
    assert box.options == ["Classic Constructed", "Living Legend"]
    assert box.value is None
    assert box.placeholder == "Choose a format"
    assert FORMAT_CAPTION.format("Zyggy Starlight") in [c.value for c in app.caption]
    assert not app.warning
    assert button(app, "Create a new deck").disabled
    app = click(pick_format(app, Format.LL), "Create a new deck")
    assert any("Living Legend" in c.value for c in app.main.caption)
    assert [deck.format for deck in services.list_decks()] == [Format.LL]


def test_pdf_only_format_with_saved_decks(
    sample_app: None, text_export: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    saved_deck(text_export())
    app = import_page()
    pdf_only(monkeypatch)
    app = paste(app, "pdf")
    order = [
        getattr(el, "label", "") for el in app.main if el.type in {"radio", "selectbox"}
    ]
    assert order == [
        "Where should this export go?",
        "Format",
        "Copy plan from",
        "Deck with Dorinthea Ironsong (any format)",
    ]
    captions = list(app.main.radio[0].proto.captions)
    assert captions[0] == "Named after the hero: Dorinthea Ironsong"
    assert FORMAT_CAPTION.format("Dorinthea Ironsong") not in [
        c.value for c in app.main.caption
    ]
    assert format_box(app).disabled
    assert button(app, "Continue").disabled
    app.main.radio[0].set_value("Sync into an existing deck").run()
    assert format_box(app).disabled
    app.main.radio[0].set_value("Create a new deck").run()
    assert not format_box(app).disabled
    assert button(app, "Continue").disabled
    app = click(pick_format(app, Format.LL), "Continue")
    assert Format.LL in [deck.format for deck in services.list_decks()]


def test_pdf_only_format_with_other_hero_decks(
    sample_app: None, text_export: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    saved_deck(text_export())
    app = import_page()
    pdf_only(monkeypatch, hero=BRAVO.name)
    app = paste(app, "pdf")
    assert not app.main.radio
    assert app.info[0].value.endswith(
        f"No saved deck has the hero {BRAVO.name}, so this export becomes a new deck."
    )
    assert format_box(app).value is None
    assert FORMAT_CAPTION.format(BRAVO.name) in [c.value for c in app.main.caption]
    assert [b.label for b in app.main.button] == ["Create a new deck", "Cancel"]
    assert button(app, "Create a new deck").disabled
    app = pick_format(app, Format.CC)
    assert not button(app, "Create a new deck").disabled


@pytest.mark.parametrize("with_saved_deck", [False, True])
def test_pdf_only_hero_legal_nowhere_lists_every_format(
    sample_app: None,
    db: CardDatabase,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
    *,
    with_saved_deck: bool,
) -> None:
    if with_saved_deck:
        saved_deck(text_export())
    cards = {card.key: card for card in db}
    hero = CardKey("Dorinthea Ironsong")
    cards[hero] = cards[hero].model_copy(update={"legality": {}})
    nowhere = CardDatabase(cards, version=db.version)
    monkeypatch.setattr(
        services,
        "library",
        lambda: services.Library(get_engine(services.db_path()), nowhere),
    )
    app = import_page() if with_saved_deck else start()
    pdf_only(monkeypatch, options=tuple(Format))
    app = paste(app, "pdf")
    go = "Create a new deck"
    if with_saved_deck:
        app.main.radio[0].set_value(go).run()
        go = "Continue"
    assert format_box(app).options == [
        "Classic Constructed",
        "Silver Age",
        "Living Legend",
    ]
    assert NOWHERE_WARNING.format(hero.name) in [w.value for w in app.warning]
    assert not any("states no format, and" in c.value for c in app.caption)
    assert button(app, go).disabled
    app = click(pick_format(app, Format.LL), go)
    assert any(f"{hero.name} is not legal in LL" in e.value for e in app.error)


def test_pdf_only_sync_does_not_ask(
    sample_app: None, text_export: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    app = open_deck(saved_deck(text_export()))
    pdf_only(monkeypatch)
    app.sidebar.button[0].click().run()
    app = paste(app, "pdf")
    assert format_box(app).disabled  # the sync is preselected
    app = click(app, "Continue")
    assert [t.value for t in app.title] == ["Review the sync into Test deck"]
    assert not [b for b in app.selectbox if b.label == "Format"]
    staged = app.session_state[state.STAGED]
    assert (staged.format, staged.format_options) == (Format.CC, ())


def split_review(
    monkeypatch: pytest.MonkeyPatch, text: str, block: Callable[..., FabraryMatchup]
) -> tuple[AppTest, int]:
    """Sync a pdf whose matchups split a saved deck differently from its own split."""
    deck_id = saved_deck(text)
    app = open_deck(deck_id)
    read_pdf(monkeypatch, pdf_with(block("Bravo", *SWAP)))
    app.sidebar.button[0].click().run()
    app = click(paste(app, "pdf"), "Continue")
    assert [t.value for t in app.title] == ["Review the sync into Test deck"]
    return app, deck_id


def test_split_is_asked_when_it_differs(
    sample_app: None,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    """The saved split gives no changes here, but Fabrary's would: still asked."""
    app, deck_id = split_review(monkeypatch, text_export(), matchup_block)
    assert not app.success  # not the "No changes" page
    assert app.radio(key=SPLIT_RADIO).value is PdfSplitMode.KEEP
    assert "Main and sideboard split" in subheaders(app)
    assert not {"Default loadout", "Main and sideboard"} & set(subheaders(app))
    assert not app.tabs
    assert not [b for b in app.main.button if (b.key or "").startswith("split_")]
    assert any(
        m.value.startswith("**Differences between the two") for m in app.markdown
    )
    assert any("Fabrary" in m.value and "saved" in m.value for m in app.markdown)
    app = pick_split_mode(app, PdfSplitMode.INFER)
    assert services.deck_view(deck_id).split_mode is PdfSplitMode.KEEP  # not yet
    app = click(app, "Confirm sync")
    saved = services.deck_view(deck_id)
    assert saved.split_mode is PdfSplitMode.INFER
    metrics = {m.label: m.value for m in saved.metrics}
    assert metrics["Sideboard Cards"] > 0


def test_split_cancel_keeps_the_saved_mode(
    sample_app: None,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    app, deck_id = split_review(monkeypatch, text_export(), matchup_block)
    app = click(pick_split_mode(app, PdfSplitMode.INFER), "Cancel")
    assert services.deck_view(deck_id).split_mode is PdfSplitMode.KEEP
    assert state.SPLIT_CHOICE not in app.session_state


def test_split_is_not_asked_without_matchups(
    sample_app: None, text_export: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    sync, _ = sync_pdf_review(monkeypatch, text_export())
    assert "Main and sideboard split" not in subheaders(sync)
    assert not [r for r in sync.radio if r.key == SPLIT_RADIO]


def test_about_this_import(sample_app: None, text_export: Callable[..., str]) -> None:
    app = paste(start(), text_export())
    assert [s.value for s in app.success] == ["Created Test deck."]
    assert [t.value for t in app.title] == ["Test deck"]
    shown = " ".join(m.value for m in app.markdown)
    assert "**About this import**" in shown
    assert "Mark the sideboard on the Deck tab." in shown
    assert any(e.label.startswith("Import log") for e in app.expander)
    app = click_key(app, "ai_dismiss")
    assert state.IMPORT_NOTES not in app.session_state
    assert "ai_dismiss" not in {b.key for b in app.main.button}


def test_about_this_import_goes_with_another_deck(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    other = saved_deck(text_export(name="Other").split("\nSee the full")[0])
    app = start_fork(fork_page(text_export), None)
    assert state.IMPORT_NOTES in app.session_state
    app.sidebar.radio(key=state.DECK_RADIO).set_value(other).run()
    assert state.IMPORT_NOTES not in app.session_state


def test_sync_review_import_log(
    sample_app: None, text_export: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    sync, _ = sync_pdf_review(monkeypatch, text_export())
    log = next(e for e in sync.expander if e.label.startswith("Import log"))
    assert "every card of the export" in log.label
    # A card the sync does not change is listed too.
    assert any("Blood on Her Hands" in m.value for m in log.markdown)


def test_no_changes_review_import_log_not_empty(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    text = text_export()
    app = open_deck(saved_deck(text))
    app.sidebar.button[0].click().run()
    app = paste(app, text)
    assert app.success[0].value.startswith("No changes.")
    log = next(e for e in app.expander if e.label.startswith("Import log"))
    assert not log.label.startswith("Import log · 0 lines")
    assert any("Sink Below" in m.value for m in log.markdown)


@pytest.mark.parametrize("mode", list(PdfSplitMode))
def test_sync_review_no_matchups_caption(
    sample_app: None,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
    mode: PdfSplitMode,
) -> None:
    fewer = [
        (2, name, col) if name == "Sink Below" else (n, name, col)
        for n, name, col in PDF_SHEET
    ]
    deck_id = saved_deck(text_export())
    services.set_pdf_split_mode(deck_id, mode)
    app = open_deck(deck_id)
    pdf_only(monkeypatch, fewer)
    app.sidebar.button[0].click().run()
    app = click(paste(app, "pdf"), "Continue")
    assert any(
        c.value.startswith("The PDF has no matchups, so your saved split is kept.")
        for c in app.caption
    )


def test_stage_again_keeps_the_chosen_split_mode(
    sample_app: None,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    app, deck_id = split_review(monkeypatch, text_export(), matchup_block)
    app = pick_split_mode(app, PdfSplitMode.INFER)
    with get_session(get_engine(services.db_path())) as session:
        repo.set_loadout_choice(session, repo.get_deck(session, deck_id), {TALISHAR: 1})
        session.commit()
    app = click(app, "Confirm sync")
    assert "changed since this sync was staged" in app.error[0].value
    app = click(app, "Stage again")
    assert app.session_state[state.SPLIT_CHOICE] is PdfSplitMode.INFER
    assert app.session_state[state.STAGED].split_mode is PdfSplitMode.INFER


def test_choice_screen_staging_clears_the_chosen_split_mode(
    sample_app: None,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    app, _ = split_review(monkeypatch, text_export(), matchup_block)
    app = click(pick_split_mode(app, PdfSplitMode.INFER), "Cancel")
    app.session_state[state.SPLIT_CHOICE] = PdfSplitMode.INFER  # a leftover
    app.sidebar.button[0].click().run()
    app = click(paste(app, "pdf"), "Continue")
    assert app.session_state[state.SPLIT_CHOICE] is None
    assert app.session_state[state.STAGED].split_mode is PdfSplitMode.KEEP


def test_deck_settings_under_title(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app = open_deck(saved_deck(text_export()))
    order = [
        getattr(el, "label", None) or getattr(el, "value", el.type)
        for el in app.main
        if el.type in {"caption", "expander"}
    ]
    assert order.index("Deck settings") < order.index("01ARZ3NDEKTSV4RRFFQ69G5FAV")


# --- Matchup import (#18) ------------------------------------------------------------

BLOOD_YELLOW = CardKey("Blood on Her Hands", Pitch.YELLOW)
SWAP = ((+1, SINK_RED), (-1, BLOOD_YELLOW))
ANOTHOS = CardKey("Anothos")
BALL_BREAKER = CardKey("Ball Breaker")
GRAVY = CardKey("Gravy Bones, Shipwrecked Looter")
KANO_NAME = "Kano"
SCURV_NAME = "Scurv, Stowaway"
BRAVO = CardKey("Bravo, Star of the Show")
SPARES = [
    (1, "Anothos", SheetColumn.EQUIPMENT),
    (1, "Ball Breaker", SheetColumn.EQUIPMENT),
]


def pdf_with(*matchups: FabraryMatchup, spares: bool = False) -> ParsedExports:
    """Return the parsed registration pdf of the sample deck with ``matchups``."""
    lines = tuple(
        PdfCardLine(name=name, count=count, column=column, page=1, line=number)
        for number, (count, name, column) in enumerate(
            PDF_SHEET + (SPARES if spares else []), start=1
        )
    )
    hero = "Dorinthea Ironsong"
    return ParsedExports(
        text=None,
        pdf=FabraryPdfExport(hero=hero, lines=lines, matchups=matchups),
        hero=hero,
        deck_link=None,
        hero_key=CardKey(hero),
        format=None,
        format_options=(Format.CC, Format.LL),
    )


def read_pdf(monkeypatch: pytest.MonkeyPatch, parsed: ParsedExports) -> None:
    """Make the import read ``parsed`` as the dropped decklist registration pdf."""
    monkeypatch.setattr(services, "parse_items", lambda _items: parsed)
    monkeypatch.setattr(services, "parse_inputs", lambda _text, _file: parsed)


def drop_in_settings(monkeypatch: pytest.MonkeyPatch, parsed: ParsedExports) -> None:
    """Make Deck settings' uploader hand over one PDF, read as ``parsed``."""
    files = [DroppedFile("deck.pdf", 10, b"%PDF-1.4")]
    monkeypatch.setattr(
        deck_screen, "settings_dropped", lambda: files.pop() if files else None
    )
    read_pdf(monkeypatch, parsed)


def sideboard_deck(db: CardDatabase) -> int:
    """Save the sample deck with a sideboard Sink Below, Anothos and Ball Breaker."""
    services.open_library()
    decklist = DeckList(
        CardKey("Dorinthea Ironsong"),
        db,
        main={
            SINK_RED: 2,
            STEELBLADE: 2,
            BLOOD_YELLOW: 2,
            CardKey("Hala Goldenhelm"): 1,
        },
        side_cards={SINK_RED: 1},
        default_loadout={CardKey("Talishar, the Lost Prince"): 1},
        side_equipment={ANOTHOS: 1, BALL_BREAKER: 1},
    )
    with get_session(get_engine(services.db_path())) as session:
        deck = repo.create_deck(
            session,
            name="Dori",
            deck_format=Format.CC,
            decklist=decklist,
            card_db_version="sample-1",
        )
        session.commit()
        assert deck.id is not None
        return deck.id


def import_screen(
    app: AppTest, monkeypatch: pytest.MonkeyPatch, *matchups: FabraryMatchup
) -> AppTest:
    """Drop a PDF with ``matchups`` into Deck settings; the import screen opens."""
    drop_in_settings(monkeypatch, pdf_with(*matchups, spares=True))
    app = app.run()
    assert not app.exception, app.exception
    assert [t.value for t in app.title] == ["Import Fabrary matchups · Dori"], [
        e.value for e in app.error
    ]
    return app


def matchup_names(deck_id: int) -> list[str]:
    """Return the Fabrary names of the deck's stored matchups."""
    with get_session(get_engine(services.db_path())) as session:
        deck = repo.get_deck(session, deck_id)
        return sorted(m.fabrary_name or "" for m in plans.list_matchups(session, deck))


def offer_buttons(app: AppTest) -> list[str]:
    """Return the labels of the offer's Import button, if shown."""
    return [b.label for b in app.main.button if b.key == "mi_offer_import"]


def test_offer_after_first_import(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    read_pdf(monkeypatch, pdf_with(matchup_block("Bravo", *SWAP)))
    app = new_deck_as_cc(paste(start(), "pdf"))
    assert offer_buttons(app) == ["Import matchups…"]
    assert any("Import the PDF's 1 Fabrary matchups?" in m.value for m in app.markdown)
    app = click(app, "Not now")
    assert offer_buttons(app) == []


def test_no_offer_without_matchups(
    sample_app: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    read_pdf(monkeypatch, pdf_with())
    app = new_deck_as_cc(paste(start(), "pdf"))
    assert offer_buttons(app) == []


def test_no_offer_on_a_sync(
    sample_app: None,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    app = open_deck(saved_deck(text_export()))
    read_pdf(monkeypatch, pdf_with(matchup_block("Bravo", *SWAP)))
    app.sidebar.button[0].click().run()
    app = click(paste(app, "pdf"), "Continue")
    app = click(app, "Confirm sync")
    assert offer_buttons(app) == []


def test_offer_goes_when_a_new_import_starts(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    read_pdf(monkeypatch, pdf_with(matchup_block("Bravo", *SWAP)))
    app = new_deck_as_cc(paste(start(), "pdf"))
    assert state.MATCHUP_OFFER in app.session_state
    app.sidebar.button[0].click().run()
    assert state.MATCHUP_OFFER not in app.session_state


def test_offer_opens_the_import_screen(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    read_pdf(monkeypatch, pdf_with(matchup_block("Bravo", *SWAP)))
    app = new_deck_as_cc(paste(start(), "pdf"))
    app = click(app, "Import matchups…")
    assert next(t.value for t in app.title).startswith("Import Fabrary matchups")


def test_matchup_import_from_settings(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = open_deck(deck_id)
    assert any(
        "Only heroes without a matchup are filled" in c.value for c in app.caption
    )
    app = import_screen(app, monkeypatch, matchup_block("Bravo", *SWAP))
    assert app.caption[0].value == "1 Fabrary matchup: 1 ready"
    assert len(app.dataframe) == 1
    app = click(app, "Import 1 matchup")
    assert matchup_names(deck_id) == ["Bravo"]
    assert [t.value for t in app.title] == ["Dori"]
    assert any(i.value.startswith("Imported 1 matchup from Fabrary.") for i in app.info)
    app.run()
    assert not any(i.value.startswith("Imported 1 matchup") for i in app.info)


def test_non_pdf_drop_is_refused(
    sample_app: None, monkeypatch: pytest.MonkeyPatch, db: CardDatabase
) -> None:
    deck_id = sideboard_deck(db)
    files = [DroppedFile("deck.txt", 10, b"1x Sink Below")]
    monkeypatch.setattr(
        deck_screen, "settings_dropped", lambda: files.pop() if files else None
    )
    app = open_deck(deck_id)
    assert any("Drop the decklist registration pdf" in e.value for e in app.error)


def test_matchup_pdf_of_another_hero_is_an_error(
    sample_app: None, monkeypatch: pytest.MonkeyPatch, db: CardDatabase
) -> None:
    deck_id = sideboard_deck(db)
    other = CardKey("Kayo, Armed and Dangerous")
    drop_in_settings(monkeypatch, dataclasses.replace(pdf_with(), hero_key=other))
    app = open_deck(deck_id)
    assert any("can't be imported" in e.value for e in app.error)


def test_hero_pick_and_import(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(
        open_deck(deck_id),
        monkeypatch,
        matchup_block("Bravo", *SWAP),
        matchup_block("Wide", *SWAP),
    )
    assert (
        app.caption[0].value == "2 Fabrary matchups: 1 ready · 1 need a hero or target"
    )
    (heroes,) = app.multiselect
    assert heroes.value == []
    heroes.select(GRAVY).run()
    assert not app.exception, app.exception
    app = click(app, "Import 2 matchups")
    assert matchup_names(deck_id) == ["Bravo", "Wide"]


def test_listed_heroes_are_preselected_and_left_out_ones_named(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    app = import_screen(
        open_deck(sideboard_deck(db)),
        monkeypatch,
        matchup_block("Bravo", *SWAP),
        matchup_block("Bravo and Gravy", *SWAP),
    )
    (heroes,) = app.multiselect
    assert heroes.value == [GRAVY]
    (note,) = (i.value for i in app.info)
    assert note.startswith("Left out of the heroes this name lists")
    assert "filled by the name" in note


def test_empty_hero_pick_skips_the_name(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(
        open_deck(deck_id),
        monkeypatch,
        matchup_block("Bravo", *SWAP),
        matchup_block("Wide", *SWAP),
    )
    app = click(app, "Import 1 matchup")
    assert matchup_names(deck_id) == ["Bravo"]
    assert any("Skipped: Wide." in i.value for i in app.info)


def test_hero_picked_twice_blocks_import(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(
        open_deck(deck_id),
        monkeypatch,
        matchup_block("Wide", *SWAP),
        matchup_block("Fast", *SWAP),
    )
    for heroes in app.multiselect:
        heroes.select(GRAVY)
    app.run()
    assert not app.exception, app.exception
    assert any("Gravy" in w.value and "keep it on one" in w.value for w in app.warning)
    assert next(b for b in app.main.button if b.key == "mi_import").disabled
    app.multiselect[1].unselect(GRAVY).run()
    assert not next(b for b in app.main.button if b.key == "mi_import").disabled


def test_equipment_pick(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(
        open_deck(deck_id),
        monkeypatch,
        matchup_block("Bravo", (+1, ANOTHOS), (+1, BALL_BREAKER)),
    )
    assert any("Pick equipment (1)" in s.value for s in app.subheader)
    assert next(b for b in app.main.button if b.key == "mi_import").disabled
    next(b for b in app.main.button if b.label == "Ball Breaker").click().run()
    assert not app.exception, app.exception
    app = click(app, "Import 1 matchup")
    assert matchup_names(deck_id) == ["Bravo"]


def test_nothing_new_to_import(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    pdf = (matchup_block("Bravo", *SWAP),)
    app = click(
        import_screen(open_deck(deck_id), monkeypatch, *pdf), "Import 1 matchup"
    )
    drop_in_settings(monkeypatch, pdf_with(*pdf, spares=True))
    app = app.run()
    assert any(i.value == "Nothing new to import." for i in app.info)
    app = click(app, "Back")
    assert [t.value for t in app.title] == ["Dori"]


def test_cancel_drops_stage(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(open_deck(deck_id), monkeypatch, matchup_block("Bravo", *SWAP))
    assert state.MATCHUP_STAGE in app.session_state
    app = click(app, "Cancel")
    assert state.MATCHUP_STAGE not in app.session_state
    assert not [k for k in app.session_state if k.startswith(("mi_pick", "mi_heroes"))]
    assert matchup_names(deck_id) == []


def test_stale_stage_offers_stage_again_or_cancel(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(open_deck(deck_id), monkeypatch, matchup_block("Bravo", *SWAP))

    def stale(*_args: object) -> NoReturn:
        raise StaleMatchupImportError(["The deck changed since the stage."])

    real = services.confirm_matchup_import
    monkeypatch.setattr(services, "confirm_matchup_import", stale)
    app = click(app, "Import 1 matchup")
    assert any("The deck changed since the stage." in w.value for w in app.warning)
    assert not [b for b in app.main.button if b.key == "mi_import"]
    monkeypatch.setattr(services, "confirm_matchup_import", real)
    app = click(app, "Stage again")
    assert not app.warning
    app = click(app, "Import 1 matchup")
    assert matchup_names(deck_id) == ["Bravo"]


def test_stale_stage_cancel(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(open_deck(deck_id), monkeypatch, matchup_block("Bravo", *SWAP))

    def stale(*_args: object) -> NoReturn:
        raise StaleMatchupImportError(["The deck changed since the stage."])

    monkeypatch.setattr(services, "confirm_matchup_import", stale)
    app = click(app, "Import 1 matchup")
    app = click(app, "Cancel")
    assert [t.value for t in app.title] == ["Dori"]
    assert state.MATCHUP_STAGE not in app.session_state


def test_confirm_error_is_shown_and_keeps_the_screen(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(open_deck(deck_id), monkeypatch, matchup_block("Bravo", *SWAP))

    def refuse(*_args: object) -> NoReturn:
        raise MatchupImportError(["the service refuses this"])

    monkeypatch.setattr(services, "confirm_matchup_import", refuse)
    app = click(app, "Import 1 matchup")
    assert any("the service refuses this" in e.value for e in app.error)
    assert any(b.key == "mi_import" for b in app.main.button)
    assert matchup_names(deck_id) == []


def test_preselected_hero_reaches_the_multiselect(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    """Two names on one hero preselect it for both: Import waits for one to go."""
    deck_id = sideboard_deck(db)
    app = import_screen(
        open_deck(deck_id),
        monkeypatch,
        matchup_block("Bravo", *SWAP),
        matchup_block("bravo", *SWAP),
    )
    assert [m.value for m in app.multiselect] == [[BRAVO], [BRAVO]]
    assert next(b for b in app.main.button if b.key == "mi_import").disabled
    app.multiselect[1].unselect(BRAVO).run()
    assert not next(b for b in app.main.button if b.key == "mi_import").disabled


def test_ready_matchup_with_changes_is_marked(
    sample_app: None,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    """A line that no longer fits imports with a warning, shown in an expander."""
    app = open_deck(saved_deck(text_export()))
    drop_in_settings(
        monkeypatch,
        pdf_with(matchup_block("Bravo", *SWAP, (+1, ANOTHOS)), spares=True),
    )
    app = app.run()
    assert not app.exception, app.exception
    (table,) = app.dataframe
    assert table.value["Changes"][0].endswith("with changes")
    assert any(
        "imported with changes" in e.label and "left out" in e.markdown[0].value
        for e in app.expander
    )


# --- Tags tab (#19) -----------------------------------------------------------------

HALA = CardKey("Hala Goldenhelm")


def set_roles(app: AppTest, key: CardKey, names: list[str]) -> AppTest:
    """Set the role tags multi-select of ``key`` and rerun."""
    app.multiselect(key=f"tag_roles_{key}").set_value(names).run()
    assert not app.exception, app.exception
    return app


def pick_rank_tag(app: AppTest, tag: str) -> AppTest:
    """Pick ``tag`` in the Rankings selectbox and rerun."""
    app.selectbox(key="rank_tag").set_value(tag).run()
    assert not app.exception, app.exception
    return app


def test_card_tags_persist_across_reload(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    app = open_deck(deck_id)
    set_roles(app, SINK_RED, ["slow"])
    app.checkbox(key=f"tag_core_{STEELBLADE}").check().run()
    assert not app.exception, app.exception
    again = open_deck(deck_id)
    assert again.multiselect(key=f"tag_roles_{SINK_RED}").value == ["slow"]
    assert again.checkbox(key=f"tag_core_{STEELBLADE}").value is True
    assert again.multiselect(key=f"tag_roles_{STEELBLADE}").value == []
    assert [t.label for t in again.tabs] == ["Deck", "Tags", "Rules", "Matchups"]


def test_ranking_move_buttons(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    app = open_deck(deck_id)
    set_roles(app, SINK_RED, ["slow"])
    set_roles(app, STEELBLADE, ["slow"])
    app = pick_rank_tag(app, "slow")
    first = services.tags_view(deck_id)
    assert first is not None
    top, bottom = (r.key for r in first.rankings["slow"])
    assert by_key(app, f"rank_up_{top}").disabled
    assert by_key(app, f"rank_down_{bottom}").disabled
    click_key(app, f"rank_down_{top}")
    moved = services.tags_view(deck_id)
    assert moved is not None
    assert [r.key for r in moved.rankings["slow"]] == [bottom, top]
    assert by_key(app, f"rank_up_{bottom}").disabled
    click_key(app, f"rank_up_{top}")
    back = services.tags_view(deck_id)
    assert back is not None
    assert [r.key for r in back.rankings["slow"]] == [top, bottom]


def test_rename_role_tag_in_rankings(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    app = open_deck(deck_id)
    set_roles(app, SINK_RED, ["slow"])
    app = pick_rank_tag(app, "slow")
    app = click_key(app, "rank_rename_open")
    app.text_input(key="rank_rename_input").set_value("sluggish")
    app = click(app, "Save")
    assert app.selectbox(key="rank_tag").value == "sluggish"
    assert app.multiselect(key=f"tag_roles_{SINK_RED}").value == ["sluggish"]
    assert [t.value for t in app.toast] == ["Renamed tag slow to sluggish"]
    # A name in use is refused with the message; the form stays open.
    set_roles(app, STEELBLADE, ["fast"])
    app = click_key(app, "rank_rename_open")
    app.text_input(key="rank_rename_input").set_value("fast")
    app = click(app, "Save")
    assert any("already in use" in w.value for w in app.warning)
    view = services.tags_view(deck_id)
    assert view is not None
    assert view.role_options == ("fast", "sluggish")


def test_refused_role_tag_shows_error(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    app = open_deck(deck_id)
    set_roles(app, SINK_RED, ["kw:go-again"])
    assert any("inferred" in e.value for e in app.error)
    assert app.multiselect(key=f"tag_roles_{SINK_RED}").value == []
    set_roles(app, SINK_RED, ["core"])
    assert any("core" in e.value for e in app.error)
    view = services.tags_view(deck_id)
    assert view is not None
    assert view.role_options == ()


def test_equipment_has_tag_row(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    app = open_deck(deck_id)
    set_roles(app, HALA, ["head"])
    assert open_deck(deck_id).multiselect(key=f"tag_roles_{HALA}").value == ["head"]
    assert "tag_roles_Dorinthea Ironsong" not in {m.key for m in app.multiselect}


def test_tags_tab_needs_a_readable_decklist(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    text_export: Callable[..., str],
) -> None:
    deck_id = saved_deck(text_export())
    monkeypatch.setattr(services, "tags_view", lambda _id: None)
    app = open_deck(deck_id)
    assert "Tags need a readable decklist." in [i.value for i in app.info]
    assert not app.tabs[1].multiselect


def test_show_inferred_tags_toggle(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app = open_deck(saved_deck(text_export()))

    def inferred() -> list[str]:
        return [c.value for c in app.caption if c.value.startswith("Inferred:")]

    assert inferred() == []
    app.toggle(key="tag_show_inferred").set_value(True).run()
    assert not app.exception, app.exception
    assert inferred()
    app.toggle(key="tag_show_inferred").set_value(False).run()
    assert inferred() == []


def test_open_rename_form_does_not_follow_to_another_deck(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    first = saved_deck(text_export())
    second = saved_deck(text_export(name="Other").split("\nSee the full")[0])
    app = open_deck(first)
    set_roles(app, SINK_RED, ["slow"])
    app = click_key(pick_rank_tag(app, "slow"), "rank_rename_open")
    assert "rank_rename_input" in {t.key for t in app.text_input}
    app.sidebar.radio(key=state.DECK_RADIO).set_value(second).run()
    assert not app.exception, app.exception
    assert state.TAG_RENAMING not in app.session_state
    assert "rank_rename_input" not in {t.key for t in app.text_input}
    assert first != second


KAYO_NAME = "Kayo, Armed and Dangerous"
GRAVY_NAME = "Gravy Bones, Shipwrecked Looter"
BRAVO_NAME = "Bravo, Star of the Show"
DORI_NAME = "Dorinthea Ironsong"


def add_opp_tag(app: AppTest, name: str, heroes: list[str]) -> AppTest:
    """Fill the New opponent tag form and press "Add tag"."""
    app.text_input(key="opp_new_name").set_value(name)
    app.multiselect(key="opp_new_heroes").set_value(heroes)
    return click(app, "Add tag")


def test_opponent_tags_persist_across_reload(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    app = add_opp_tag(open_deck(deck_id), "aggro", [KAYO_NAME])
    assert app.multiselect(key="opp_heroes_aggro").value == [KAYO_NAME]
    assert app.text_input(key="opp_new_name").value == ""  # the form is cleared
    app.multiselect(key="opp_heroes_aggro").set_value([KAYO_NAME, GRAVY_NAME]).run()
    assert not app.exception, app.exception
    again = open_deck(deck_id)
    assert again.multiselect(key="opp_heroes_aggro").value == [GRAVY_NAME, KAYO_NAME]
    # Removing the last heroes drops the tag's card.
    again.multiselect(key="opp_heroes_aggro").set_value([]).run()
    assert "opp_heroes_aggro" not in {m.key for m in again.multiselect}


def test_add_opponent_tag_needs_a_hero(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    app = add_opp_tag(open_deck(deck_id), "aggro", [])
    assert "Pick at least one hero." in [w.value for w in app.warning]
    view = services.tags_view(deck_id)
    assert view is not None
    assert all(t.builtin for t in view.opponent.tags)


def test_rename_opponent_tag_updates_rule_condition(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    rule = Rule(
        id="01968a2e-4c1d-7a3b-9f00-0123456789aa",
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"aggro"})),
        actions=(AddCut(key=SINK_RED, delta=1),),
        priority=0,
    )
    with get_session(get_engine(services.db_path())) as session:
        plans.save_rule(session, repo.get_deck(session, deck_id), rule)
        session.commit()
    app = add_opp_tag(open_deck(deck_id), "aggro", [KAYO_NAME])
    assert any("used by 1 rule" in c.value for c in app.caption)
    app = click_key(app, "opp_rnbtn_aggro")
    app.text_input(key="opp_rnin_aggro").set_value("fast")
    app = click(app, "Save")
    assert app.multiselect(key="opp_heroes_fast").value == [KAYO_NAME]
    with get_session(get_engine(services.db_path())) as session:
        (stored,) = plans.list_rules(session, repo.get_deck(session, deck_id))
    assert stored.condition == Condition(opponent_tags=frozenset({"fast"}))
    # A name in use is refused with the message and the form stays open.
    app = add_opp_tag(app, "slow", [GRAVY_NAME])
    app = click_key(app, "opp_rnbtn_slow")
    app.text_input(key="opp_rnin_slow").set_value("fast")
    app = click(app, "Save")
    assert any("already in use" in w.value for w in app.warning)


def test_opponent_tag_names_cannot_collide_widget_keys(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    app = add_opp_tag(open_deck(deck_id), "x", [KAYO_NAME])
    app = add_opp_tag(app, "input_x", [GRAVY_NAME])
    app = click_key(app, "opp_rnbtn_x")
    assert app.text_input(key="opp_rnin_x").value == "x"
    app.text_input(key="opp_rnin_x").set_value("y")
    app = click(app, "Save")
    assert app.multiselect(key="opp_heroes_y").value == [KAYO_NAME]
    assert app.multiselect(key="opp_heroes_input_x").value == [GRAVY_NAME]


def test_switching_decks_drops_tag_widget_state(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    first = saved_deck(text_export())
    second = saved_deck(text_export(name="Other").split("\nSee the full")[0])
    app = add_opp_tag(open_deck(first), "aggro", [KAYO_NAME])
    app.text_input(key="opp_new_name").set_value("draft")
    app.run()
    app.sidebar.radio(key=state.DECK_RADIO).set_value(second).run()
    assert not app.exception, app.exception
    assert app.text_input(key="opp_new_name").value == ""
    assert "opp_heroes_aggro" not in {m.key for m in app.multiselect}
    assert first != second


# --- Rules tab (#19) ----------------------------------------------------------------


def draft_rule(
    deck_id: int, name: str, tag: str = "aggro", cut: CardKey = SINK_RED
) -> str:
    """Save a general add/cut rule through the services; return its id."""
    draft = rule_views.RuleDraft(
        name=name,
        opponent_tags=(tag,),
        actions=(rule_views.AddCutDraft(1, key=cut, add=False),),
        next_uid=2,
    )
    assert services.save_rule(deck_id, draft, None) == ()
    return services.rules_tab(deck_id)[-1].rule_id


def rule_select(app: AppTest, suffix: str) -> Selectbox:
    """Return the editor's one selectbox whose key ends in ``suffix``."""
    found = [
        w
        for w in app.selectbox
        if w.key and w.key.startswith("redit_") and w.key.endswith(suffix)
    ]
    assert len(found) == 1, (suffix, [w.key for w in app.selectbox])
    return found[0]


def rule_multi(app: AppTest, suffix: str) -> Multiselect:
    """Return the editor's one multiselect whose key ends in ``suffix``."""
    found = [
        w
        for w in app.multiselect
        if w.key and w.key.startswith("redit_") and w.key.endswith(suffix)
    ]
    assert len(found) == 1, (suffix, [w.key for w in app.multiselect])
    return found[0]


def rule_name(app: AppTest) -> TextInput:
    """Return the editor's name box."""
    found = [
        w
        for w in app.text_input
        if w.key and w.key.startswith("redit_") and w.key.endswith("_name")
    ]
    assert len(found) == 1, [w.key for w in app.text_input]
    return found[0]


def open_editor(deck_id: int, rule_id: str | None = None) -> AppTest:
    """Open the deck and the rule editor ("New rule" or Edit of ``rule_id``)."""
    app = open_deck(deck_id)
    return click_key(app, "rule_new" if rule_id is None else f"rule_edit_{rule_id}")


def press(app: AppTest, label: str) -> AppTest:
    """Click the one main-area button labeled ``label``."""
    found = [b for b in app.main.button if b.label == label]
    assert len(found) == 1, (label, [b.label for b in app.main.button])
    found[0].click().run()
    assert not app.exception, app.exception
    return app


def add_rule_action(app: AppTest, kind: str) -> AppTest:
    """Pick ``kind`` in "Add an action" and press "Add action"."""
    rule_select(app, "_kind").set_value(kind).run()
    return press(app, "Add action")


def test_create_tag_rule_listed_with_matches_caption(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    services.set_role_tags(deck_id, SINK_RED, ["slow"])
    services.set_role_tags(deck_id, BLOOD_YELLOW, ["fast"])
    with get_session(get_engine(services.db_path())) as session:
        deck = repo.get_deck(session, deck_id)
        plans.create_matchup(session, deck, Matchup(hero=CardKey(GRAVY_NAME)))
        session.commit()
    first = draft_rule(deck_id, "First", "other")
    app = add_opp_tag(open_deck(deck_id), "aggro", [GRAVY_NAME])
    app = click_key(app, "rule_new")
    rule_multi(app, "_tags").set_value(["aggro"]).run()
    app = add_rule_action(app, rule_views.KIND_TAG)
    rule_select(app, "_cut").set_value("slow").run()
    rule_select(app, "_add").set_value("fast").run()
    press(app, "Save rule")
    rows = services.rules_tab(deck_id)
    assert rows[0].rule_id == first
    assert len(rows) == 2
    caption = "matches 1 hero, 1 with a matchup"
    assert rows[-1].matches == caption
    assert caption in [c.value for c in app.caption]
    with get_session(get_engine(services.db_path())) as session:
        resolution.resolve_all(
            session,
            deck_id,
            services.library().cards,
            today=datetime.now(UTC).date(),
        )


def test_edit_rule_keeps_position(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    first = draft_rule(deck_id, "First")
    second = draft_rule(deck_id, "Second", "fast")
    app = open_editor(deck_id, first)
    assert rule_name(app).value == "First"
    rule_name(app).set_value("Renamed").run()
    press(app, "Save rule")
    rows = services.rules_tab(deck_id)
    assert [r.rule_id for r in rows] == [first, second]
    assert rows[0].title == "Renamed"


def test_reorder_rules_buttons(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    first = draft_rule(deck_id, "First")
    second = draft_rule(deck_id, "Second", "fast")
    app = open_deck(deck_id)
    assert by_key(app, f"rule_up_{first}").disabled
    assert by_key(app, f"rule_down_{second}").disabled
    click_key(app, f"rule_down_{first}")
    assert [r.rule_id for r in services.rules_tab(deck_id)] == [second, first]
    click_key(app, f"rule_up_{first}")
    assert [r.rule_id for r in services.rules_tab(deck_id)] == [first, second]


def test_delete_rule_dialog(sample_app: None, text_export: Callable[..., str]) -> None:
    deck_id = saved_deck(text_export())
    first = draft_rule(deck_id, "First")
    second = draft_rule(deck_id, "Second", "fast")
    app = click_key(open_deck(deck_id), f"rule_del_{first}")
    assert any("can't be undone" in m.value for m in app.markdown)
    next(b for b in app.button if b.key == "rule_del_cancel").click().run()
    assert len(services.rules_tab(deck_id)) == 2
    click_key(app, f"rule_del_{first}")
    next(b for b in app.button if b.key == "rule_del_confirm").click().run()
    assert not app.exception, app.exception
    assert [r.rule_id for r in services.rules_tab(deck_id)] == [second]


def test_rule_delete_cancel_reruns_app(
    sample_app: None, text_export: Callable[..., str], rerun_spy: list[str]
) -> None:
    deck_id = saved_deck(text_export())
    first = draft_rule(deck_id, "First")
    second = draft_rule(deck_id, "Second", "fast")
    app = click_key(open_deck(deck_id), f"rule_del_{first}")
    click_dialog(app, "rule_del_cancel", rerun_spy)
    assert state.RULE_DELETE not in app.session_state
    assert [r.rule_id for r in services.rules_tab(deck_id)] == [first, second]


def test_rule_delete_confirm_reruns_app(
    sample_app: None, text_export: Callable[..., str], rerun_spy: list[str]
) -> None:
    deck_id = saved_deck(text_export())
    first = draft_rule(deck_id, "First")
    second = draft_rule(deck_id, "Second", "fast")
    app = click_key(open_deck(deck_id), f"rule_del_{first}")
    click_dialog(app, "rule_del_confirm", rerun_spy)
    assert state.RULE_DELETE not in app.session_state
    assert [r.rule_id for r in services.rules_tab(deck_id)] == [second]


def test_rule_delete_dialog_rule_gone(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    text_export: Callable[..., str],
    rerun_spy: list[str],
) -> None:
    """A rule deleted while its dialog opens: the dialog closes, no traceback."""
    deck_id = saved_deck(text_export())
    rule = draft_rule(deck_id, "First")

    def gone(_deck_id: int, _rule_id: str) -> None:
        msg = "gone"
        raise plans.RuleNotFoundError(msg)

    app = open_deck(deck_id)
    monkeypatch.setattr(services, "rule_delete_impact", gone)
    button = by_key(app, f"rule_del_{rule}")
    rerun_spy.clear()
    button.click().run()
    assert not app.exception, app.exception
    assert state.RULE_DELETE not in app.session_state
    assert "app" in rerun_spy


def test_save_rule_shows_messages(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    app = open_editor(deck_id)
    rule_name(app).set_value("Typed").run()
    press(app, "Save rule")
    text = "\n".join(e.value for e in app.error)
    assert "Add an opponent tag or a class or talent." in text
    assert "Add at least one action." in text
    assert rule_name(app).value == "Typed"
    assert services.rules_tab(deck_id) == []


def test_editor_every_action_kind(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    """One action of each kind; the sample cards have no zone-less modular item.

    The modular action stays unfilled and its message is shown, so the other five
    kinds are saved after it is removed.
    """
    deck_id = saved_deck(text_export())
    services.set_role_tags(deck_id, SINK_RED, ["slow"])
    services.set_role_tags(deck_id, BLOOD_YELLOW, ["fast"])
    app = open_editor(deck_id)
    rule_multi(app, "_classes").set_value(["warrior"]).run()
    for kind in rule_views.KIND_TITLES:
        app = add_rule_action(app, kind)
    press(app, "Save rule")
    text = "\n".join(e.value for e in app.error)
    assert "Action 6 (Modular equipment)" in text
    add_card = [b.key for b in app.main.button if b.label == "+ card" and b.key]
    click_key(app, add_card[0])
    for box in list(app.selectbox):
        key = box.key or ""
        if key.endswith(("_card", "_hand1")) and len(box.options) > 1:
            box.set_value(box.options[1])
        elif key.endswith("_cut"):
            box.set_value("slow")
        elif key.endswith("_add"):
            box.set_value("fast")
    app.run()
    remove = [b.key for b in app.main.button if b.key and b.key.endswith("a6_remove")]
    click_key(app, remove[0])
    press(app, "Save rule")
    assert not [e.value for e in app.error if "Action" in e.value]
    (row,) = services.rules_tab(deck_id)
    rule = services.get_rule(deck_id, row.rule_id)
    assert [type(a).__name__ for a in rule.actions] == [
        "ConcreteSwap",
        "TagSwap",
        "AddCut",
        "ZoneChange",
        "HandsChange",
    ]


def test_cancel_editor_saves_nothing(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    app = open_editor(deck_id)
    rule_name(app).set_value("Nope").run()
    press(app, "Cancel")
    assert state.RULE_EDITOR not in app.session_state
    assert services.rules_tab(deck_id) == []
    assert "No general rules yet." in [i.value for i in app.info]


# --- Matchups tab and matchup page (#20) -----------------------------------------------


@pytest.fixture
def clean_app(monkeypatch: pytest.MonkeyPatch, clean_db: CardDatabase) -> None:
    """Run the app on the tmp database with the sample cards plus the clean fillers."""
    monkeypatch.setattr(
        services,
        "library",
        lambda: services.Library(get_engine(services.db_path()), clean_db),
    )


@pytest.fixture
def sage_app(monkeypatch: pytest.MonkeyPatch, sage_db: CardDatabase) -> None:
    """Run the app on the tmp database with ``sage_db``."""
    use_cards(monkeypatch, sage_db)


def saved_clean_deck(
    clean_db: CardDatabase, name: str = "Gravy", deck_format: Format = Format.CC
) -> int:
    """Save the legal 60-card CC or 40-card SAGE deck; return its id.

    A SAGE deck needs ``sage_db`` as ``clean_db``.
    """
    services.open_library()
    if deck_format is Format.SAGE:
        decklist = sage_decklist(clean_db)
    else:
        decklist = clean_decklist(clean_db)
    with get_session(get_engine(services.db_path())) as session:
        deck = repo.create_deck(
            session,
            name=name,
            deck_format=deck_format,
            decklist=decklist,
            card_db_version=clean_db.version or "sample-1",
        )
        session.commit()
        assert deck.id is not None
        return deck.id


def test_matchups_tab_lists_matchups_and_not_started(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    services.create_matchup(deck_id, GRAVY_NAME)
    services.set_note(deck_id, pk(BRAVO_NAME), "Keep the blades")
    warn(deck_id, GRAVY_NAME)
    app = open_deck(deck_id)
    assert len(app.tabs) == 4
    assert app.tabs[3].label == "Matchups"
    assert "Matchups (2)" in [s.value for s in app.tabs[3].subheader]
    captions = [c.value for c in app.tabs[3].caption]
    assert "1 ready · 1 need attention" in captions
    assert "1 unacknowledged warning" in captions
    assert "Notes" in captions
    rows = [m.value for m in app.tabs[3].markdown]
    assert "**Bravo** :green-badge[Ready]" in rows
    assert "**Gravy Bones** :orange-badge[Needs attention]" in rows
    assert f"mlist_open_{BRAVO_NAME}" in {b.key for b in app.main.button}
    not_started = services.matchups_tab(deck_id)
    assert not_started is not None
    expander = next(e for e in app.tabs[3].expander if "Not started" in e.label)
    assert expander.label == f"Not started ({len(not_started.not_started)})"
    keys = {b.key for b in app.main.button}
    assert f"mlist_create_{DORI_NAME}" in keys
    assert f"mlist_create_{BRAVO_NAME}" not in keys
    app.text_input(key="mlist_filter").set_value("DORIN").run()
    created = [
        b.key for b in app.main.button if (b.key or "").startswith("mlist_create_")
    ]
    assert created == [f"mlist_create_{DORI_NAME}"]


@pytest.fixture
def unreleased_app(
    monkeypatch: pytest.MonkeyPatch, unreleased_db: CardDatabase
) -> None:
    """Run the app with ``unreleased_db`` before any of its heroes is released."""
    use_cards(monkeypatch, unreleased_db)
    monkeypatch.setattr(services, "today", lambda: date(2026, 12, 1))


def expander_labels(app: AppTest) -> list[str]:
    return [e.label for e in app.tabs[3].expander]


def test_unreleased_list_shown(
    unreleased_app: None, unreleased_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(unreleased_db)
    app = open_deck(deck_id)
    tab = services.matchups_tab(deck_id)
    assert tab is not None
    labels = expander_labels(app)
    assert labels == [
        f"Not started ({len(tab.not_started)})",
        "Unreleased (3)",
        "Archived (0)",
    ]
    unreleased = app.tabs[3].expander[1]
    assert unreleased.proto.expanded is False
    assert [c.value for c in unreleased.caption] == [
        "Releases 2026-12-15",
        "Releases 2027-01-01",
        "Release date unknown",
    ]
    click_key(app, f"mlist_create_{FUTURE_HERO.name}")
    assert app.session_state[state.PAGE] == state.Page.MATCHUP
    assert app.session_state[state.OPEN_MATCHUP] == pk(FUTURE_HERO.name)


def test_unreleased_toggle_hides_list(
    unreleased_app: None, unreleased_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(unreleased_db)
    services.create_matchup(deck_id, FUTURE_HERO.name)
    app = open_deck(deck_id)
    not_started = expander_labels(app)[0]
    toggle = app.sidebar.toggle(key="unreleased_toggle")
    assert toggle.label == "Show unreleased heroes"
    assert toggle.value is True
    assert "Unreleased (2)" in expander_labels(app)
    toggle.set_value(False).run()
    assert not app.exception, app.exception
    assert expander_labels(app) == [not_started, "Archived (0)"]
    again = open_deck(deck_id)
    assert again.sidebar.toggle(key="unreleased_toggle").value is False
    assert expander_labels(again) == [not_started, "Archived (0)"]
    assert f"mlist_open_{FUTURE_HERO.name}" in {b.key for b in again.main.button}


def test_no_empty_unreleased_list(clean_app: None, clean_db: CardDatabase) -> None:
    app = open_deck(saved_clean_deck(clean_db))
    assert not [x for x in expander_labels(app) if x.startswith("Unreleased")]


@pytest.mark.parametrize(
    ("hero", "target"),
    [(FUTURE_HERO.name, "Unreleased"), (BRAVO_NAME, "Not started")],
)
def test_delete_unreleased_matchup_dialog_text(
    unreleased_app: None, unreleased_db: CardDatabase, hero: str, target: str
) -> None:
    deck_id = saved_clean_deck(unreleased_db)
    services.create_matchup(deck_id, hero)
    app = click_key(open_deck(deck_id), f"mlist_open_{hero}")
    click_key(app, "mu_delete")
    assert any(f"goes back to {target}." in m.value for m in app.markdown)


def save_nickname(hero: str, nickname: str) -> None:
    """Store one nickname as the only one in the app's database."""
    with get_session(get_engine(services.db_path())) as session:
        repo.set_hero_nicknames(session, HeroNicknames({hero: nickname}))
        session.commit()


def test_matchups_tab_shows_nickname(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    nickname = "**Show** :fire:"
    save_nickname(BRAVO_NAME, nickname)
    shown = markup.label(nickname)
    app = open_deck(deck_id)
    assert f"**{shown}** :green-badge[Ready]" in markdown_values(app)
    click_key(app, f"mlist_open_{BRAVO_NAME}")
    assert app.session_state[state.OPEN_MATCHUP] == pk(BRAVO_NAME)
    assert [t.value for t in app.title] == [markup.label(f"Gravy vs. {nickname}")]
    assert markup.label(BRAVO_NAME) in [c.value for c in app.caption]
    headings = [s.value for s in app.subheader]
    assert f"{shown} rules (0)" in headings
    assert f"General rules for {shown} (0 of 0)" in headings


def test_not_started_filter_by_full_name(
    clean_app: None, clean_db: CardDatabase
) -> None:
    app = open_deck(saved_clean_deck(clean_db))
    app.text_input(key="mlist_filter").set_value("ironsong").run()
    assert not app.exception, app.exception
    created = [
        b.key for b in app.main.button if (b.key or "").startswith("mlist_create_")
    ]
    assert created == [f"mlist_create_{DORI_NAME}"]
    assert "Dorinthea" in [m.value for m in app.tabs[3].markdown]


def test_not_started_nickname_is_no_list(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    save_nickname(BRAVO_NAME, "- Tank")
    app = open_deck(deck_id)
    assert markup.line_label("- Tank") in [m.value for m in app.tabs[3].markdown]


def test_delete_dialog_and_toast_use_label(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    save_nickname(BRAVO_NAME, "Showman")
    app = click_key(open_page(deck_id), "mu_delete")
    assert any(
        "Showman goes back to Not started." in value for value in markdown_values(app)
    )
    next(b for b in app.button if b.key == "mu_del_confirm").click().run()
    assert not app.exception, app.exception
    assert [t.value for t in app.toast] == ["Deleted the matchup against Showman."]
    tab = services.matchups_tab(deck_id)
    assert tab is not None
    assert BRAVO_NAME in [e.hero for e in tab.not_started]


MARIO = "Arakni, Marionette"


def open_nickname_page(app: AppTest) -> AppTest:
    """Press the sidebar's "Hero nicknames" button."""
    app.sidebar.button(key="nickname_open").click().run()
    assert not app.exception, app.exception
    assert app.session_state[state.PAGE] == state.Page.HERO_NICKNAMES
    return app


def nickname_values(app: AppTest) -> dict[str, str]:
    """Return the shown nicknames by hero."""
    return {
        str(t.key).removeprefix("nick_edit_"): str(t.value)
        for t in app.main.text_input
        if str(t.key).startswith("nick_edit_")
    }


def add_nickname(app: AppTest, hero: str, nickname: str) -> AppTest:
    """Fill the add form and press "Add nickname"."""
    app.selectbox(key="nick_add_hero").set_value(hero)
    app.text_input(key="nick_add_name").set_value(nickname)
    return click(app, "Add nickname")


def test_nickname_page_lists_prefills(clean_app: None, clean_db: CardDatabase) -> None:
    app = open_nickname_page(open_deck(saved_clean_deck(clean_db)))
    assert [t.value for t in app.title] == ["Hero nicknames"]
    assert list(nickname_values(app).values()) == ["Slippy", "Huntsman", "Mario"]
    assert any(m.value.endswith("(not in the card data)") for m in app.main.markdown)
    assert BRAVO_NAME in app.selectbox(key="nick_add_hero").options


def test_add_nickname_shows_on_matchups_tab(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    app = open_nickname_page(open_deck(deck_id))
    add_nickname(app, BRAVO_NAME, "Showman")
    assert [t.value for t in app.toast] == ["Nickname saved"]
    assert nickname_values(app)[BRAVO_NAME] == "Showman"
    assert app.text_input(key="nick_add_name").value == ""
    assert BRAVO_NAME not in app.selectbox(key="nick_add_hero").options
    click_key(app, "nick_back")
    assert app.session_state[state.PAGE] == state.Page.HOME
    assert "**Showman** :green-badge[Ready]" in markdown_values(app)


@pytest.mark.parametrize(
    ("nickname", "message"),
    [("mario", "is already the nickname of"), ("  ", "must not be empty")],
)
def test_add_nickname_refused(
    clean_app: None, clean_db: CardDatabase, nickname: str, message: str
) -> None:
    app = open_nickname_page(open_deck(saved_clean_deck(clean_db)))
    add_nickname(app, BRAVO_NAME, nickname)
    assert [message in e.value for e in app.error] == [True]
    assert not app.toast
    assert services.hero_nicknames() == DEFAULT_HERO_NICKNAMES
    app.run()
    assert not app.error


@pytest.mark.parametrize(
    ("nickname", "message"),
    [
        ("slippy", "is already the nickname of"),
        ("", "Use Remove to delete a nickname"),
    ],
)
def test_edit_nickname_refused_when_taken(
    clean_app: None, clean_db: CardDatabase, nickname: str, message: str
) -> None:
    app = open_nickname_page(open_deck(saved_clean_deck(clean_db)))
    app.text_input(key=f"nick_edit_{MARIO}").set_value(nickname).run()
    assert not app.exception, app.exception
    assert [message in e.value for e in app.error] == [True]
    assert app.text_input(key=f"nick_edit_{MARIO}").value == "Mario"
    assert services.hero_nicknames() == DEFAULT_HERO_NICKNAMES
    app.run()
    assert not app.error


def test_edit_nickname_saves(clean_app: None, clean_db: CardDatabase) -> None:
    app = open_nickname_page(open_deck(saved_clean_deck(clean_db)))
    app.text_input(key=f"nick_edit_{MARIO}").set_value("Puppet").run()
    assert not app.exception, app.exception
    assert not app.error
    assert services.hero_nicknames().nickname(MARIO) == "Puppet"


def test_remove_nickname(clean_app: None, clean_db: CardDatabase) -> None:
    app = open_nickname_page(open_deck(saved_clean_deck(clean_db)))
    for hero in list(nickname_values(app)):
        click_key(app, f"nick_remove_{hero}")
    assert nickname_values(app) == {}
    assert "No nicknames yet." in [c.value for c in app.main.caption]
    assert services.hero_nicknames() == HeroNicknames({})


def test_nickname_page_without_open_deck(
    clean_app: None, clean_db: CardDatabase
) -> None:
    app = open_nickname_page(start())
    add_nickname(app, BRAVO_NAME, "Showman")
    assert services.hero_nicknames().nickname(BRAVO_NAME) == "Showman"
    click_key(app, "nick_back")
    assert app.session_state[state.PAGE] == state.Page.HOME


def test_nickname_back_returns_to_matchup_page(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    app = open_nickname_page(open_page(deck_id))
    # Opening it again keeps the page to return to.
    open_nickname_page(app)
    click_key(app, "nick_back")
    assert app.session_state[state.PAGE] == state.Page.MATCHUP
    assert app.session_state[state.OPEN_MATCHUP] == pk(BRAVO_NAME)
    assert app.radio(key="mu_turn").value == "default"
    assert state.NICKNAME_RETURN not in app.session_state


def test_nickname_back_keeps_pasted_text(
    clean_app: None, clean_db: CardDatabase
) -> None:
    app = fill_box(import_page(), pasted("Name: kept"))
    open_nickname_page(app)
    app.run()
    click_key(app, "nick_back")
    assert app.session_state[state.PAGE] == state.Page.IMPORT
    assert app.session_state[state.IMPORT_ITEMS] == (pasted("Name: kept"),)


def test_nickname_back_keeps_target_page_picks(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    older = saved_deck(text_export(name="Older"))
    newer = saved_deck(text_export(name="Newer").split("\nSee the full")[0])
    _share_link(older, 1)
    _share_link(newer, 5)
    app = paste(import_page(), text_export(name="Fabrary version"))
    app.main.selectbox(key=state.CHOICE_DECK).set_value(older).run()
    open_nickname_page(app)
    app.run()
    click_key(app, "nick_back")
    assert app.main.radio[0].value == "Sync into an existing deck"
    assert app.main.selectbox(key=state.CHOICE_DECK).value == older
    app.main.radio[0].set_value("Create a new deck").run()
    open_nickname_page(app)
    app.run()
    click_key(app, "nick_back")
    assert app.main.radio[0].value == "Create a new deck"
    # A new read starts from the preselection again.
    app = click(app, "Cancel")
    next(b for b in app.sidebar.button if b.label == "Import Deck").click().run()
    app = paste(app, text_export(name="Fabrary version"))
    assert app.main.radio[0].value == "Sync into an existing deck"
    assert app.main.selectbox(key=state.CHOICE_DECK).value == newer


def test_nickname_back_keeps_picked_format(
    sample_app: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    pdf_only(monkeypatch)
    app = pick_format(paste(start(), "pdf"), Format.LL)
    open_nickname_page(app)
    app.run()
    click_key(app, "nick_back")
    assert format_box(app).value is Format.LL
    assert not button(app, "Create a new deck").disabled


def test_nickname_back_keeps_matchup_import_picks(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(open_deck(deck_id), monkeypatch, matchup_block("Wide", *SWAP))
    app.multiselect[0].select(GRAVY).run()
    picked = app.multiselect[0].value
    open_nickname_page(app)
    app.run()
    click_key(app, "nick_back")
    assert app.session_state[state.PAGE] == state.Page.MATCHUP_IMPORT
    assert app.multiselect[0].value == picked


def test_sage_matchups_tab_lists_matchups_and_not_started(
    sage_app: None, sage_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(sage_db, "Young", Format.SAGE)
    services.create_matchup(deck_id, KANO_NAME)
    app = open_deck(deck_id)
    assert "Matchups (1)" in [s.value for s in app.tabs[3].subheader]
    assert not app.tabs[3].info
    keys = {b.key for b in app.main.button}
    assert f"mlist_open_{KANO_NAME}" in keys
    assert f"mlist_create_{SCURV_NAME}" in keys
    assert f"mlist_create_{KANO_NAME}" not in keys
    # The Deck tab shows the Silver Age checks.
    assert any("maximum of 55" in w.value for w in app.warning)


def test_sage_matchup_page_has_no_fat_checkbox(
    sage_app: None, sage_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(sage_db, "Young", Format.SAGE)
    services.create_matchup(deck_id, KANO_NAME)
    app = open_deck(deck_id)
    click_key(app, f"mlist_open_{KANO_NAME}")
    assert app.session_state[state.PAGE] == state.Page.MATCHUP
    assert app.radio(key="mu_turn").value == "default"
    assert "mu_fat" not in {c.key for c in app.checkbox}


def test_create_matchup_opens_its_page(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = saved_clean_deck(clean_db)
    app = open_deck(deck_id)
    click_key(app, f"mlist_create_{DORI_NAME}")
    assert app.session_state[state.PAGE] == state.Page.MATCHUP
    assert app.session_state[state.OPEN_MATCHUP] == pk(DORI_NAME)
    assert [t.value for t in app.title] == ["Gravy vs. Dorinthea"]
    view = services.matchups_tab(deck_id)
    assert view is not None
    assert [row.plan.hero.name for row in view.rows] == [DORI_NAME]
    click_key(app, "mu_back")
    assert f"mlist_open_{DORI_NAME}" in {b.key for b in app.main.button}
    assert f"mlist_create_{DORI_NAME}" not in {b.key for b in app.main.button}


def test_open_matchup_and_back(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    app = open_deck(deck_id)
    click_key(app, f"mlist_open_{BRAVO_NAME}")
    assert [t.value for t in app.title] == ["Gravy vs. Bravo"]
    assert ":green-badge[Ready]" in [m.value for m in app.markdown]
    click_key(app, "mu_back")
    assert state.OPEN_MATCHUP not in app.session_state
    assert [t.value for t in app.title] == ["Gravy"]


def test_matchup_page_gone_returns_to_deck(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    app = open_deck(deck_id)
    click_key(app, f"mlist_open_{BRAVO_NAME}")
    services.delete_matchup(deck_id, pk(BRAVO_NAME))
    app.run()
    assert not app.exception, app.exception
    assert [t.value for t in app.title] == ["Gravy"]
    assert state.OPEN_MATCHUP not in app.session_state


def test_turn_order_default_radio_saves(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    app = open_deck(deck_id)
    radio = app.radio(key=f"turn_default_{deck_id}")
    assert radio.options == ["Go first", "Go second", "No preference"]
    assert radio.value is TurnOrder.SECOND
    radio.set_value(TurnOrder.FIRST).run()
    assert not app.exception, app.exception
    assert services.deck_view(deck_id).turn_order == "first"
    assert any("turn order default: first" in c.value for c in app.caption)
    assert any("First (default)" in w.value for w in app.tabs[3].markdown)
    app.radio(key=f"turn_default_{deck_id}").set_value(TurnOrder.NO_PREFERENCE).run()
    assert not app.exception, app.exception
    assert services.deck_view(deck_id).turn_order == "no_preference"
    assert any("turn order default: no preference" in c.value for c in app.caption)
    assert any("No preference (default)" in w.value for w in app.tabs[3].markdown)


def test_matchup_page_state_dropped_on_switch(
    clean_app: None, clean_db: CardDatabase
) -> None:
    first = saved_clean_deck(clean_db)
    second = saved_clean_deck(clean_db, "Other")
    services.create_matchup(first, BRAVO_NAME)
    services.create_matchup(second, GRAVY_NAME)
    app = open_deck(first)
    app.text_input(key=state.MATCHUP_FILTER).set_value("bravo").run()
    click_key(app, f"mlist_open_{BRAVO_NAME}")
    app.session_state["mu_probe"] = 1
    app.sidebar.radio(key=state.DECK_RADIO).set_value(second).run()
    assert not app.exception, app.exception
    assert app.text_input(key=state.MATCHUP_FILTER).value == ""
    assert state.OPEN_MATCHUP not in app.session_state
    assert "mu_probe" not in app.session_state
    click_key(app, f"mlist_open_{GRAVY_NAME}")
    app.session_state["mu_probe"] = 2
    app.sidebar.radio(key=state.DECK_RADIO).set_value(first).run()
    click_key(app, f"mlist_open_{BRAVO_NAME}")
    assert app.session_state[state.OPEN_MATCHUP] == pk(BRAVO_NAME)


# --- Matchup page: settings, result, flags, delete (#20 plan 5) -----------------------


def swap_draft(outs: list[CardKey], ins: list[CardKey]) -> rule_views.RuleDraft:
    """Return a hero draft with one concrete swap (one copy per card)."""
    action = rule_views.ConcreteSwapDraft(
        1,
        outs=tuple(rule_views.SwapRow(10 + i, k, 1) for i, k in enumerate(outs)),
        ins=tuple(rule_views.SwapRow(20 + i, k, 1) for i, k in enumerate(ins)),
    )
    return rule_views.RuleDraft(actions=(action,), next_uid=2)


def warn(deck_id: int, hero: str) -> None:
    """Give the hero's clean-deck matchup one warning (a hero rule's swap)."""
    draft = swap_draft(*pitch_swap())
    assert services.save_rule(deck_id, draft, None, plan=pk(hero)) == ()


def matchup_with_swap(
    clean_db: CardDatabase, outs: list[CardKey], ins: list[CardKey]
) -> int:
    """Save the clean deck with a matchup against Bravo and one hero swap."""
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    assert (
        services.save_rule(deck_id, swap_draft(outs, ins), None, plan=pk(BRAVO_NAME))
        == ()
    )
    return deck_id


def open_page(deck_id: int) -> AppTest:
    """Open the deck and then its matchup against Bravo."""
    app = open_deck(deck_id)
    return click_key(app, f"mlist_open_{BRAVO_NAME}")


def page_view(deck_id: int) -> matchup_views.MatchupPageView:
    """Return the stored state of the Bravo page."""
    view = services.matchup_page(deck_id, pk(BRAVO_NAME))
    assert view is not None
    return view


def markdown_values(app: AppTest) -> list[str]:
    """Return the value of every markdown element on the page."""
    return [m.value for m in app.markdown]


def pitch_swap() -> tuple[list[CardKey], list[CardKey]]:
    """Return a swap that shifts the pitch curve (one warning)."""
    return [FILLERS[0]], [SIDE_FILLERS[1]]


def test_matchup_settings_save_at_once(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    app = open_page(deck_id)
    assert app.radio(key="mu_turn").value == "default"
    assert "mu_fat" in {c.key for c in app.checkbox}
    app.radio(key="mu_turn").set_value("second").run()
    app.checkbox(key="mu_fat").check().run()
    assert not app.exception, app.exception
    stored = page_view(deck_id)
    assert stored.turn_order is TurnOrder.SECOND
    assert stored.fat_deck
    click_key(app, "mu_back")
    app = open_page(deck_id)
    assert app.radio(key="mu_turn").value == "second"
    assert app.checkbox(key="mu_fat").value
    app.radio(key="mu_turn").set_value("default").run()
    assert page_view(deck_id).turn_order is None


def test_matchup_page_saves_the_note(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    app = open_page(deck_id)
    note = app.text_area(key="mu_note")
    assert (note.label, note.help) == (
        "Notes",
        "Printed on the PDF as typed. Optional.",
    )
    note.set_value("Race them\nBlock late").run()
    app.run()
    assert not app.exception, app.exception
    assert page_view(deck_id).note == "Race them\nBlock late"
    labels = [w.label for w in [*app.text_input, *app.text_area]]
    assert not any("short note" in text.lower() for text in labels)
    assert [w.key for w in app.text_area] == ["mu_note"]
    click_key(app, "mu_back")
    assert "Race them …" in " ".join(markdown_values(app))
    app = open_page(deck_id)
    assert app.text_area(key="mu_note").value == "Race them\nBlock late"


def test_matchup_fabrary_name_caption_escaped(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    name = "Da**sh** <b>x</b> :fire:"
    with get_session(get_engine(services.db_path())) as session:
        deck = repo.get_deck(session, deck_id)
        matchup = plans.get_matchup(session, deck, pk(BRAVO_NAME))
        assert matchup is not None
        plans.save_matchup(session, deck, matchup.replace(fabrary_name=name))
        session.commit()
    app = open_page(deck_id)
    captions = [c.value for c in app.caption]
    assert f'Imported from Fabrary as "{markup.label(name)}".' in captions


def test_matchup_result_shows_out_in_and_loadout(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = matchup_with_swap(clean_db, *pitch_swap())
    app = open_page(deck_id)
    values = markdown_values(app)
    assert "**Out (1)**" in values
    assert "**In (1)**" in values
    assert any(e.label == "Full match deck (60)" for e in app.expander)
    unchanged = saved_clean_deck(clean_db, "Plain")
    services.create_matchup(unchanged, BRAVO_NAME)
    app = open_page(unchanged)
    assert "Plays the main deck and default loadout." in [
        m.value for m in app.main.markdown
    ]


def test_acknowledge_warning_and_withdraw(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = matchup_with_swap(clean_db, *pitch_swap())
    fingerprint = page_view(deck_id).flags.open[0].fingerprint  # type: ignore[union-attr]
    app = open_page(deck_id)
    click_key(app, f"mu_ack_{fingerprint}")
    flags = page_view(deck_id).flags
    assert flags is not None
    assert not flags.open
    assert [f.fingerprint for f in flags.acknowledged] == [fingerprint]
    assert any(e.label == "Acknowledged (1)" for e in app.expander)
    click_key(app, f"mu_withdraw_{fingerprint}")
    flags = page_view(deck_id).flags
    assert flags is not None
    assert len(flags.open) == 1
    assert not any(e.label.startswith("Acknowledged") for e in app.expander)


def test_acknowledge_stacking_pair(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = matchup_with_swap(clean_db, [FILLERS[0]], [SIDE_FILLERS[0]])
    again = swap_draft([FILLERS[0]], [SIDE_FILLERS[0]])
    assert services.save_rule(deck_id, again, None, plan=pk(BRAVO_NAME)) == ()
    flags = page_view(deck_id).flags
    assert flags is not None
    stacking = [f for f in flags.open if f.kind == matchup_views.KIND_STACKING]
    assert len(stacking) == 1
    assert stacking[0].pair is not None
    first, second = stacking[0].pair.first, stacking[0].pair.second
    app = open_page(deck_id)
    click_key(app, f"mu_pair_{first}_{second}")
    flags = page_view(deck_id).flags
    assert flags is not None
    assert not [f for f in flags.open if f.kind == matchup_views.KIND_STACKING]
    assert len(flags.acknowledged) == 1
    click_key(app, f"mu_unpair_{first}_{second}")
    flags = page_view(deck_id).flags
    assert flags is not None
    assert [f.kind for f in flags.open] == [matchup_views.KIND_STACKING]


def test_mark_fat_deck_from_flag(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = matchup_with_swap(clean_db, [], [SIDE_FILLERS[1]])
    flags = page_view(deck_id).flags
    assert flags is not None
    assert matchup_views.KIND_FAT_DECK in [f.kind for f in flags.open]
    app = open_page(deck_id)
    assert not app.checkbox(key="mu_fat").value
    click_key(app, "mu_fat_flag")
    assert app.checkbox(key="mu_fat").value
    assert "mu_fat_flag" not in {b.key for b in app.main.button}
    stored = page_view(deck_id)
    assert stored.fat_deck
    assert stored.flags is not None
    assert matchup_views.KIND_FAT_DECK not in [f.kind for f in stored.flags.open]


def test_matchup_from_needs_attention_to_ready(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = matchup_with_swap(clean_db, *pitch_swap())
    fingerprint = page_view(deck_id).flags.open[0].fingerprint  # type: ignore[union-attr]
    app = open_page(deck_id)
    assert ":orange-badge[Needs attention]" in markdown_values(app)
    reasons = " ".join(m.value for m in app.markdown)
    assert "1 unacknowledged warning" in reasons
    click_key(app, f"mu_ack_{fingerprint}")
    assert ":green-badge[Ready]" in markdown_values(app)
    assert not any("Not Ready yet" in m.value for m in app.markdown)
    click_key(app, "mu_back")
    assert "**Bravo** :green-badge[Ready]" in markdown_values(app)


def test_delete_matchup_confirmed(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = matchup_with_swap(clean_db, *pitch_swap())
    app = open_page(deck_id)
    click_key(app, "mu_delete")
    dialog = [m.value for m in app.markdown]
    assert any("1 hero rule" in v for v in dialog)
    next(b for b in app.button if b.key == "mu_del_confirm").click().run()
    assert not app.exception, app.exception
    assert state.OPEN_MATCHUP not in app.session_state
    assert [t.value for t in app.title] == ["Gravy"]
    tab = services.matchups_tab(deck_id)
    assert tab is not None
    assert BRAVO_NAME in [e.hero for e in tab.not_started]
    with get_session(get_engine(services.db_path())) as session:
        rules = plans.list_rules(session, repo.get_deck(session, deck_id))
    assert not [r for r in rules if r.hero is not None]


def test_delete_matchup_cancelled(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = matchup_with_swap(clean_db, *pitch_swap())
    app = open_page(deck_id)
    click_key(app, "mu_delete")
    next(b for b in app.button if b.key == "mu_del_cancel").click().run()
    assert not app.exception, app.exception
    assert state.MATCHUP_DELETE not in app.session_state
    assert app.session_state[state.OPEN_MATCHUP] == pk(BRAVO_NAME)
    assert "mu_del_confirm" not in {b.key for b in app.button}
    assert len(services.matchup_rules(deck_id, pk(BRAVO_NAME)).hero_rules) == 1


def test_delete_matchup_dialog_dismissed(
    clean_app: None, clean_db: CardDatabase
) -> None:
    """Cancel and the dialog's ``on_dismiss`` share ``_close_delete``: no reopen."""
    deck_id = matchup_with_swap(clean_db, *pitch_swap())
    app = open_page(deck_id)
    click_key(app, "mu_delete")
    assert app.session_state[state.MATCHUP_DELETE]
    next(b for b in app.button if b.key == "mu_del_cancel").click().run()
    app.run()
    assert not app.exception, app.exception
    assert "mu_del_confirm" not in {b.key for b in app.button}


def test_matchup_delete_cancel_reruns_app(
    clean_app: None, clean_db: CardDatabase, rerun_spy: list[str]
) -> None:
    deck_id = matchup_with_swap(clean_db, *pitch_swap())
    app = click_key(open_page(deck_id), "mu_delete")
    click_dialog(app, "mu_del_cancel", rerun_spy)
    assert state.MATCHUP_DELETE not in app.session_state
    assert page_view(deck_id)


def test_matchup_delete_confirm_reruns_app(
    clean_app: None, clean_db: CardDatabase, rerun_spy: list[str]
) -> None:
    deck_id = matchup_with_swap(clean_db, *pitch_swap())
    app = click_key(open_page(deck_id), "mu_delete")
    click_dialog(app, "mu_del_confirm", rerun_spy)
    assert state.MATCHUP_DELETE not in app.session_state
    tab = services.matchups_tab(deck_id)
    assert tab is not None
    assert BRAVO_NAME in [e.hero for e in tab.not_started]


def test_matchup_note_escaped(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    note = "**x** <b>y</b> :fire:"
    app = open_page(deck_id)
    app.text_area(key="mu_note").set_value(note).run()
    assert page_view(deck_id).note == note
    assert app.text_area(key="mu_note").value == note
    click_key(app, "mu_back")
    texts = [m.value for m in app.markdown] + [c.value for c in app.caption]
    assert markup.label(note) in texts
    assert note not in texts


@pytest.mark.parametrize(
    ("note", "shown"),
    [
        ("", r"\-"),
        ("- x", r"\- x"),
        ("+ x", r"\+ x"),
        ("1. x", r"1\. x"),
        ("# x", r"\# x"),
        ("> x", r"\> x"),
    ],
)
def test_matchup_list_note_is_not_markdown_block(
    clean_app: None, clean_db: CardDatabase, note: str, shown: str
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    services.set_note(deck_id, pk(BRAVO_NAME), note)
    app = open_page(deck_id)
    click_key(app, "mu_back")
    assert shown in markdown_values(app)


def test_matchup_list_no_changes_is_a_literal_dash(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    services.set_note(deck_id, pk(BRAVO_NAME), "Race")
    app = open_page(deck_id)
    click_key(app, "mu_back")
    assert r"\-" in markdown_values(app)


def test_leaving_matchup_page_drops_error_and_dialog_flags(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = matchup_with_swap(clean_db, *pitch_swap())
    app = open_page(deck_id)
    app.session_state[state.MATCHUP_ERROR_KEY] = "A write was refused."
    app.session_state["mu_delete_open"] = True
    click_key(app, "mu_back")
    assert not app.exception, app.exception
    assert state.MATCHUP_ERROR_KEY not in app.session_state
    assert "mu_delete_open" not in app.session_state
    assert state.OPEN_MATCHUP not in app.session_state


# --- Matchup page: rules section (#20 plan 6) -------------------------------------------


def hero_rule_ids(deck_id: int) -> list[str]:
    """Return the ids of Bravo's rules in order."""
    return [
        r.rule_id for r in services.matchup_rules(deck_id, pk(BRAVO_NAME)).hero_rules
    ]


def general_for_bravo(deck_id: int, name: str = "Cut a filler") -> str:
    """Save a general rule that cuts ``FILLERS[0]`` and matches Bravo."""
    services.add_opponent_tag(deck_id, "aggro", [BRAVO_NAME])
    return draft_rule(deck_id, name, "aggro", FILLERS[0])


def add_hero_rule(
    deck_id: int, name: str, outs: list[CardKey], ins: list[CardKey]
) -> str:
    """Save a named hero swap for Bravo; return its id."""
    draft = swap_draft(outs, ins)
    draft = rule_views.RuleDraft(
        name=name, actions=draft.actions, next_uid=draft.next_uid
    )
    assert services.save_rule(deck_id, draft, None, plan=pk(BRAVO_NAME)) == ()
    return hero_rule_ids(deck_id)[-1]


def test_matchup_rules_section_lists_hero_and_general_rules(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    general_for_bravo(deck_id)
    draft_rule(deck_id, "Not for Bravo", "slow", FILLERS[1])
    mine = add_hero_rule(deck_id, "Mine", *pitch_swap())
    app = open_page(deck_id)
    headings = [s.value for s in app.subheader]
    assert any(h.endswith("rules (1)") for h in headings)
    assert any("General rules for" in h and "(1 of 2)" in h for h in headings)
    assert by_key(app, "mu_rule_new")
    assert app.toggle(key=f"mu_rule_on_{mine}").value
    assert any(m.value == "**Mine**" for m in app.markdown)
    assert any(m.value == "**Cut a filler**" for m in app.markdown)
    assert not any(m.value == "**Not for Bravo**" for m in app.markdown)


def test_toggle_general_rule_off_changes_result(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    rule = general_for_bravo(deck_id)
    app = open_page(deck_id)
    assert "**Out (1)**" in markdown_values(app)
    app.toggle(key=f"mu_rule_on_{rule}").set_value(False).run()
    assert not app.exception, app.exception
    assert "**Out (1)**" not in markdown_values(app)
    assert services.matchup_rules(deck_id, pk(BRAVO_NAME)).general[0].enabled is False
    app.toggle(key=f"mu_rule_on_{rule}").set_value(True).run()
    assert "**Out (1)**" in markdown_values(app)
    assert services.matchup_rules(deck_id, pk(BRAVO_NAME)).general[0].enabled


def test_toggle_of_a_rule_deleted_elsewhere(
    clean_app: None, clean_db: CardDatabase
) -> None:
    """Switching a rule deleted elsewhere: its row goes, no traceback (#107)."""
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    rule = general_for_bravo(deck_id)
    app = open_page(deck_id)
    services.delete_rule(deck_id, rule)
    app.toggle(key=f"mu_rule_on_{rule}").set_value(False).run()
    assert not app.exception, app.exception
    assert not any(t.key == f"mu_rule_on_{rule}" for t in app.toggle)


def test_new_hero_rule_from_matchup_page(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    app = click_key(open_page(deck_id), "mu_rule_new")
    assert not any(m.value == "**When**" for m in app.markdown)
    assert not [w for w in app.multiselect if w.key and w.key.endswith("_tags")]
    assert not any("Matches a hero" in c.value for c in app.caption)
    assert any(s.value == "New hero rule" for s in app.subheader)
    app = add_rule_action(app, rule_views.KIND_CONCRETE)
    for side in ("out", "in"):
        add = next(k for k in keys(app, "+ card") if k.endswith(f"_add_{side}"))
        click_key(app, add)
    cards = [w for w in app.selectbox if w.key and w.key.endswith("_card")]
    assert len(cards) == 2
    first = next(o for o in cards[0].options if FILLERS[0].name in o)
    cards[0].set_value(first).run()
    cards = [w for w in app.selectbox if w.key and w.key.endswith("_card")]
    second = next(o for o in cards[1].options if SIDE_FILLERS[1].name in o)
    cards[1].set_value(second).run()
    press(app, "Save rule")
    assert len(hero_rule_ids(deck_id)) == 1
    assert "mu_rule_new" in {b.key for b in app.main.button}
    assert state.RULE_EDITOR not in app.session_state
    assert "**Out (1)**" in markdown_values(app)


def test_edit_hero_rule_keeps_order(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    first = add_hero_rule(deck_id, "First", *pitch_swap())
    second = add_hero_rule(deck_id, "Second", [FILLERS[1]], [SIDE_FILLERS[0]])
    app = click_key(open_page(deck_id), f"mu_rule_edit_{first}")
    assert not any(m.value == "**When**" for m in app.markdown)
    assert rule_name(app).value == "First"
    rule_name(app).set_value("Renamed").run()
    press(app, "Save rule")
    view = services.matchup_rules(deck_id, pk(BRAVO_NAME))
    assert [r.rule_id for r in view.hero_rules] == [first, second]
    assert view.hero_rules[0].title == "Renamed"


def test_move_hero_rule(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    general_for_bravo(deck_id, "G1")
    draft_rule(deck_id, "G2", "aggro", FILLERS[1])
    general_before = [r.rule_id for r in services.rules_tab(deck_id)]
    first = add_hero_rule(deck_id, "First", *pitch_swap())
    second = add_hero_rule(deck_id, "Second", [FILLERS[1]], [SIDE_FILLERS[0]])
    app = open_page(deck_id)
    assert by_key(app, f"mu_rule_up_{first}").disabled
    click_key(app, f"mu_rule_down_{first}")
    assert hero_rule_ids(deck_id) == [second, first]
    assert [r.rule_id for r in services.rules_tab(deck_id)] == general_before
    click_key(app, f"mu_rule_up_{first}")
    assert hero_rule_ids(deck_id) == [first, second]


def test_delete_hero_rule_confirmed(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    rule = add_hero_rule(deck_id, "Mine", *pitch_swap())
    app = click_key(open_page(deck_id), f"mu_rule_del_{rule}")
    assert any("removed from this matchup" in m.value for m in app.markdown)
    next(b for b in app.button if b.key == "mu_rule_del_confirm").click().run()
    assert not app.exception, app.exception
    assert hero_rule_ids(deck_id) == []
    assert state.RULE_DELETE not in app.session_state
    assert "**Out (1)**" not in markdown_values(app)


def test_delete_hero_rule_dialog_dismissed(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    rule = add_hero_rule(deck_id, "Mine", *pitch_swap())
    app = click_key(open_page(deck_id), f"mu_rule_del_{rule}")
    next(b for b in app.button if b.key == "mu_rule_del_cancel").click().run()
    app.run()
    assert not app.exception, app.exception
    assert state.RULE_DELETE not in app.session_state
    assert "mu_rule_del_confirm" not in {b.key for b in app.button}
    assert hero_rule_ids(deck_id) == [rule]


def test_hero_rule_delete_cancel_reruns_app(
    clean_app: None, clean_db: CardDatabase, rerun_spy: list[str]
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    rule = add_hero_rule(deck_id, "Mine", *pitch_swap())
    app = click_key(open_page(deck_id), f"mu_rule_del_{rule}")
    click_dialog(app, "mu_rule_del_cancel", rerun_spy)
    assert state.RULE_DELETE not in app.session_state
    assert hero_rule_ids(deck_id) == [rule]


def test_hero_rule_delete_confirm_reruns_app(
    clean_app: None, clean_db: CardDatabase, rerun_spy: list[str]
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    rule = add_hero_rule(deck_id, "Mine", *pitch_swap())
    app = click_key(open_page(deck_id), f"mu_rule_del_{rule}")
    click_dialog(app, "mu_rule_del_confirm", rerun_spy)
    assert state.RULE_DELETE not in app.session_state
    assert hero_rule_ids(deck_id) == []


def test_rules_tab_ignores_open_hero_editor(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    general_for_bravo(deck_id)
    add_hero_rule(deck_id, "Mine", *pitch_swap())
    app = click_key(open_page(deck_id), "mu_rule_new")
    state_editor = app.session_state[state.RULE_EDITOR]
    assert state_editor.hero == BRAVO_NAME
    app = open_deck(deck_id)
    app.session_state[state.RULE_EDITOR] = state_editor
    app.session_state[state.RULE_DELETE] = hero_rule_ids(deck_id)[0]
    app.run()
    assert not app.exception, app.exception
    assert "rule_new" in {b.key for b in app.main.button}
    assert not any(w.key and w.key.startswith("redit_") for w in app.text_input)
    assert "rule_del_confirm" not in {b.key for b in app.button}


def test_hero_editor_dropped_on_back_to_deck(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    app = click_key(open_page(deck_id), "mu_rule_new")
    assert state.RULE_EDITOR in app.session_state
    click_key(app, "mu_back")
    assert state.RULE_EDITOR not in app.session_state
    assert not any(w.key and w.key.startswith("redit_") for w in app.text_input)


def test_toggle_hero_rule_off_changes_result(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    rule = add_hero_rule(deck_id, "Mine", *pitch_swap())
    app = open_page(deck_id)
    assert "**Out (1)**" in markdown_values(app)
    app.toggle(key=f"mu_rule_on_{rule}").set_value(False).run()
    assert not app.exception, app.exception
    assert "**Out (1)**" not in markdown_values(app)
    assert (
        services.matchup_rules(deck_id, pk(BRAVO_NAME)).hero_rules[0].enabled is False
    )


# --- PDF export page (#23) -------------------------------------------------------------


def export_deck(clean_db: CardDatabase) -> int:
    """Save the clean deck with a Ready and a Needs attention matchup."""
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    services.create_matchup(deck_id, GRAVY_NAME)
    warn(deck_id, GRAVY_NAME)
    return deck_id


def open_export(deck_id: int) -> AppTest:
    """Open the deck and then its export page."""
    return click_key(open_deck(deck_id), "mlist_export")


def open_export_page(deck_id: int) -> AppTest:
    """Start the app on the export page (the tab may not offer the button)."""
    app = AppTest.from_file(str(APP), default_timeout=TIMEOUT)
    app.session_state[state.OPEN_DECK] = deck_id
    app.session_state[state.PAGE] = state.Page.PDF_EXPORT
    app.run()
    assert not app.exception, app.exception
    return app


def fake_pdf(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the export's print step instant, without Pango."""
    monkeypatch.setattr(services, "load_weasyprint", lambda: None)
    monkeypatch.setattr(
        services, "fit_pdf", lambda *_args: FittedPdf(b"%PDF fake", 2, 8.75)
    )


def use_cards(monkeypatch: pytest.MonkeyPatch, cards: CardDatabase) -> None:
    """Switch the running app to other card data."""
    monkeypatch.setattr(
        services,
        "library",
        lambda: services.Library(get_engine(services.db_path()), cards),
    )


def downloads(app: AppTest) -> int:
    return len(app.get("download_button"))


def assert_only_info(app: AppTest, message: str) -> None:
    """Board F: "Back to deck" and one info box, no form."""
    assert [i.value for i in app.main.info] == [message]
    assert [b.key for b in app.main.button] == ["pdf_back"]
    assert not app.main.radio


def test_export_button_opens_export_page(
    clean_app: None, clean_db: CardDatabase
) -> None:
    app = open_export(export_deck(clean_db))
    assert app.session_state[state.PAGE] == state.Page.PDF_EXPORT
    assert [t.value for t in app.title] == ["Gravy · Export PDF"]
    assert by_key(app, "pdf_back").label == "Back to deck"


def test_export_button_disabled_without_matchups(
    clean_app: None, clean_db: CardDatabase
) -> None:
    app = open_deck(saved_clean_deck(clean_db))
    button = by_key(app, "mlist_export")
    assert button.disabled
    assert button.help == "Create a matchup first."


def test_export_page_shows_count_and_app_settings(
    clean_app: None, clean_db: CardDatabase
) -> None:
    app = open_export(export_deck(clean_db))
    captions = [c.value for c in app.main.caption]
    assert (
        "2 matchups print (1 Needs attention). Not started heroes are left out."
        in captions
    )
    assert (
        "Pitch: words · NEEDS ATTENTION marker: on. Change these under Settings "
        "in the sidebar." in captions
    )
    assert app.radio(key="pdf_page_size").options == ["Letter", "A4"]
    assert app.toggle(key="pdf_footer").value is True
    assert [e.label for e in app.main.expander] == ["Layout"]
    assert app.number_input(key="pdf_base_font").value == 9.0
    assert app.number_input(key="pdf_min_font").value == 6.0
    assert app.number_input(key="pdf_columns").value == 3
    assert app.number_input(key="pdf_margin").value == 10.0
    assert [c.label for c in app.main.checkbox] == list(
        export_views.FIELD_LABELS.values()
    )
    assert not by_key(app, "pdf_generate").disabled
    assert downloads(app) == 0


def test_export_page_has_one_layout(clean_app: None, clean_db: CardDatabase) -> None:
    app = open_export(export_deck(clean_db))
    assert "Version" not in [r.label for r in app.radio]
    assert app.number_input(key="pdf_columns").value == 3
    app.number_input(key="pdf_columns").set_value(2).run()
    app.run()
    assert not app.exception, app.exception
    assert app.number_input(key="pdf_columns").value == 2
    click_key(app, "pdf_reset")
    assert app.number_input(key="pdf_columns").value == 3


def test_export_setting_change_saved(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = export_deck(clean_db)
    app = open_export(deck_id)
    app.number_input(key="pdf_columns").set_value(4).run()
    app.number_input(key="pdf_margin").set_value(2.5).run()
    app.radio(key="pdf_page_size").set_value(PageSize.A4).run()
    app.toggle(key="pdf_footer").set_value(False).run()
    app.checkbox(key="pdf_field_note").uncheck().run()
    app = open_export(deck_id)
    assert not app.exception, app.exception
    assert app.number_input(key="pdf_columns").value == 4
    assert app.number_input(key="pdf_margin").value == 2.5
    assert app.radio(key="pdf_page_size").value is PageSize.A4
    assert app.toggle(key="pdf_footer").value is False
    assert app.checkbox(key="pdf_field_note").value is False
    saved = services.pdf_settings()
    assert saved.columns == 4
    assert saved.fields == frozenset(SheetField) - {SheetField.NOTE}


def test_export_refused_change_shows_error_and_keeps_saved(
    clean_app: None, clean_db: CardDatabase
) -> None:
    app = open_export(export_deck(clean_db))
    app.number_input(key="pdf_min_font").set_value(11.0).run()
    assert not app.exception, app.exception
    (error,) = app.main.expander[0].error
    assert "must not be larger than the base font size" in error.value
    assert "This change was not saved" in error.value
    assert app.session_state["pdf_layout"]
    assert app.number_input(key="pdf_min_font").value == 6.0
    assert services.pdf_settings().min_font_pt == 6
    app.number_input(key="pdf_columns").set_value(2).run()
    assert not app.error
    assert app.session_state["pdf_layout"]


def test_export_reset_to_defaults(clean_app: None, clean_db: CardDatabase) -> None:
    app = open_export(export_deck(clean_db))
    app.number_input(key="pdf_columns").set_value(4).run()
    click_key(app, "pdf_reset")
    assert app.number_input(key="pdf_columns").value == 3
    assert services.pdf_settings().columns == 3


def test_export_back_to_deck_drops_page_state(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    fake_pdf(monkeypatch)
    app = open_export(export_deck(clean_db))
    click_key(app, "pdf_generate")
    assert state.PDF_RESULT in app.session_state
    click_key(app, "pdf_back")
    assert [t.value for t in app.title] == ["Gravy"]
    assert state.PDF_RESULT not in app.session_state
    assert "pdf_columns" not in app.session_state
    click_key(app, "mlist_export")
    assert downloads(app) == 0


def test_export_generate_shows_summary_and_download(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    fake_pdf(monkeypatch)
    app = open_export(export_deck(clean_db))
    click_key(app, "pdf_generate")
    assert [s.value for s in app.main.success] == [
        markup.plain(
            "PDF ready: 2 pages, text at 8.75 pt (base 9 pt; shrunk to save a page)."
        )
    ]
    (button,) = app.get("download_button")
    assert button.proto.label == "Download PDF"
    assert "Gravy - matchup notes.pdf" in [c.value for c in app.main.caption]
    app.run()
    assert downloads(app) == 1


def test_export_result_stale_after_setting_change(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    fake_pdf(monkeypatch)
    app = open_export(export_deck(clean_db))
    click_key(app, "pdf_generate")
    app.sidebar.toggle(key="needs_attention_toggle").set_value(False).run()
    assert not app.exception, app.exception
    assert [i.value for i in app.main.info] == [export_views.STALE_MESSAGE]
    assert downloads(app) == 0
    assert not app.main.success
    app.sidebar.toggle(key="needs_attention_toggle").set_value(True).run()
    assert downloads(app) == 1
    app.number_input(key="pdf_columns").set_value(2).run()
    assert [i.value for i in app.main.info] == [export_views.STALE_MESSAGE]
    assert downloads(app) == 0


def stored_stats(deck_id: int) -> list[str]:
    view = services.stats_view(deck_id)
    assert view is not None
    return [row.tag for row in view.rows]


def add_stat(app: AppTest, tag: str) -> AppTest:
    app.selectbox(key="pdf_stat_add").set_value(tag).run()
    assert not app.exception, app.exception
    return app


def test_export_page_adds_moves_and_removes_stat_tags(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = export_deck(clean_db)
    app = open_export(deck_id)
    assert "Match deck statistics" in [s.value for s in app.main.subheader]
    add_stat(app, "type:action")
    assert stored_stats(deck_id) == ["type:action"]
    assert app.selectbox(key="pdf_stat_add").value is None
    add_stat(app, "pitch:1")
    assert stored_stats(deck_id) == ["type:action", "pitch:1"]
    assert by_key(app, "pdf_stat_up_type:action").disabled
    assert by_key(app, "pdf_stat_down_pitch:1").disabled
    click_key(app, "pdf_stat_up_pitch:1")
    assert stored_stats(deck_id) == ["pitch:1", "type:action"]
    click_key(app, "pdf_stat_del_type:action")
    assert stored_stats(deck_id) == ["pitch:1"]
    click_key(app, "pdf_reset")
    assert stored_stats(deck_id) == ["pitch:1"]


def test_stat_change_makes_generated_pdf_stale(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    fake_pdf(monkeypatch)
    app = open_export(export_deck(clean_db))
    click_key(app, "pdf_generate")
    assert downloads(app) == 1
    add_stat(app, "pitch:1")
    assert [i.value for i in app.main.info] == [export_views.STALE_MESSAGE]
    assert downloads(app) == 0
    click_key(app, "pdf_generate")
    assert downloads(app) == 1
    click_key(app, "pdf_stat_del_pitch:1")
    assert [i.value for i in app.main.info] == [export_views.STALE_MESSAGE]
    assert downloads(app) == 0


def test_refused_stat_change_shows_error_once(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    def refused(*_args: object) -> NoReturn:
        msg = "refused"
        raise ValueError(msg)

    monkeypatch.setattr(services, "add_stat_tag", refused)
    app = open_export(export_deck(clean_db))
    add_stat(app, "pitch:1")
    assert [e.value for e in app.main.error] == ["refused"]
    app.run()
    assert not app.error


def test_export_without_pango_shows_error(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    def missing() -> None:
        msg = "cannot load library"
        raise OSError(msg)

    monkeypatch.setattr(services, "load_weasyprint", missing)
    app = open_export(export_deck(clean_db))
    click_key(app, "pdf_generate")
    assert [e.value for e in app.main.error] == [services.PDF_UNAVAILABLE_MESSAGE]
    assert state.PDF_RESULT not in app.session_state
    assert downloads(app) == 0


def test_export_generate_value_error_shows_error(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    def refused(*_args: object) -> NoReturn:
        raise ValueError(export_views.NOTHING_TO_PRINT)

    monkeypatch.setattr(services, "export_pdf", refused)
    app = open_export(export_deck(clean_db))
    click_key(app, "pdf_generate")
    assert [e.value for e in app.main.error] == [
        markup.plain(export_views.NOTHING_TO_PRINT)
    ]
    assert state.PDF_RESULT not in app.session_state


def test_sage_export_page_shows_form(sage_app: None, sage_db: CardDatabase) -> None:
    deck_id = saved_clean_deck(sage_db, "Young", Format.SAGE)
    services.create_matchup(deck_id, KANO_NAME)
    app = open_export(deck_id)
    assert [t.value for t in app.title] == ["Young · Export PDF"]
    assert app.number_input(key="pdf_columns").value == 3
    assert not by_key(app, "pdf_generate").disabled
    assert not [m for m in app.main.markdown if "Left off" in m.value]


@pytest.mark.parametrize("left", [1, 2])
def test_export_page_lists_left_out_matchups(
    monkeypatch: pytest.MonkeyPatch,
    sage_app: None,
    sage_db: CardDatabase,
    left: int,
) -> None:
    deck_id = saved_clean_deck(sage_db, "Young", Format.SAGE)
    heroes = [KANO_NAME, SCURV_NAME]
    for hero in heroes:
        services.create_matchup(deck_id, hero)
    cards = {card.key: card for card in sage_db}
    for hero in heroes[:left]:
        key = CardKey(hero)
        banned = cards[key].banned | {Format.SAGE: True}
        cards[key] = cards[key].model_copy(update={"banned": banned})
    use_cards(monkeypatch, CardDatabase(cards, version=sage_db.version))
    app = open_export_page(deck_id)
    markdown = [m.value for m in app.main.markdown]
    assert f"**Left off the PDF ({left})**" in markdown
    lines = "\n".join(f"- {hero}: banned in SAGE" for hero in heroes[:left])
    assert lines in markdown
    captions = [c.value for c in app.main.caption]
    assert (
        "Matchups against a hero who is not legal or banned in Silver Age don't "
        "print." in captions
    )
    nothing = left == len(heroes)
    assert by_key(app, "pdf_generate").disabled == nothing
    infos = [i.value for i in app.main.info]
    assert infos == ([export_views.NOTHING_TO_PRINT] if nothing else [])


def test_export_page_choice_message(clean_app: None, clean_db: CardDatabase) -> None:
    # Two heads and one head slot: the default loadout needs a choice.
    services.open_library()
    base = clean_decklist(clean_db)
    crowded = DeckList(
        base.hero,
        clean_db,
        main=base.main,
        default_loadout={**base.default_loadout, SPARE_HEAD: 1},
    )
    with get_session(get_engine(services.db_path())) as session:
        deck = repo.create_deck(
            session,
            name="Crowded",
            deck_format=Format.CC,
            decklist=crowded,
            card_db_version="sample-1",
        )
        session.commit()
        deck_id = deck.id
    assert deck_id is not None
    app = open_export_page(deck_id)
    assert_only_info(app, markup.plain(matchup_views.CHOICE_MESSAGE))


def test_export_page_unreadable_decklist(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = export_deck(clean_db)
    fewer = CardDatabase(
        {c.key: c for c in clean_db if c.key != SAMPLE_HERO}, version=clean_db.version
    )
    use_cards(monkeypatch, fewer)
    app = open_export_page(deck_id)
    assert_only_info(app, export_views.UNREADABLE_MESSAGE)


def test_export_page_nothing_prints_disables_generate(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, DORI_NAME)
    # Dorinthea turns illegal, as with new card data: the matchup doesn't print.
    cards = {card.key: card for card in clean_db}
    key = CardKey(DORI_NAME)
    legality = cards[key].legality | {Format.CC: False}
    cards[key] = cards[key].model_copy(update={"legality": legality})
    use_cards(monkeypatch, CardDatabase(cards, version=clean_db.version))
    app = open_export(deck_id)
    assert [i.value for i in app.main.info] == [export_views.NOTHING_TO_PRINT]
    assert by_key(app, "pdf_generate").disabled
    assert app.number_input(key="pdf_columns").value == 3


def test_export_page_without_open_deck_falls_back(
    clean_app: None, clean_db: CardDatabase
) -> None:
    saved_clean_deck(clean_db)
    app = AppTest.from_file(str(APP), default_timeout=TIMEOUT)
    app.session_state[state.PAGE] = state.Page.PDF_EXPORT
    app.run()
    assert not app.exception, app.exception
    assert app.session_state[state.PAGE] == state.Page.HOME
    assert "pdf_back" not in {b.key for b in app.main.button}


def test_needs_attention_switch_saved(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = export_deck(clean_db)
    app = open_deck(deck_id)
    toggle = app.sidebar.toggle(key="needs_attention_toggle")
    assert toggle.label == "Print NEEDS ATTENTION on the PDF"
    assert toggle.value is True
    toggle.set_value(False).run()
    assert not app.exception, app.exception
    again = open_export(deck_id)
    assert again.sidebar.toggle(key="needs_attention_toggle").value is False
    assert any("NEEDS ATTENTION marker: off" in c.value for c in again.main.caption)


PITCH_WARN_COLOR_KEYS = ("red", "yellow", "blue")


def pitch_warn_toggle(app: AppTest, color: str = "on") -> Toggle:
    return app.sidebar.toggle(key=f"pitch_warn_{color}")


def pitch_warn_threshold(app: AppTest, color: str) -> NumberInput:
    return app.sidebar.number_input(key=f"pitch_warn_{color}_threshold")


def test_pitch_warning_settings_defaults(
    clean_app: None, clean_db: CardDatabase
) -> None:
    app = open_deck(saved_clean_deck(clean_db))
    assert pitch_warn_toggle(app).label == "Warn when pitch counts change"
    assert pitch_warn_toggle(app).value is True
    toggles = [pitch_warn_toggle(app, c) for c in PITCH_WARN_COLOR_KEYS]
    assert [t.label for t in toggles] == ["Red", "Yellow", "Blue"]
    assert [t.value for t in toggles] == [False, False, True]
    thresholds = [pitch_warn_threshold(app, c) for c in PITCH_WARN_COLOR_KEYS]
    assert [t.label for t in thresholds] == ["Threshold (cards)"] * 3
    assert [t.value for t in thresholds] == [1, 1, 1]


def test_pitch_warning_settings_saved(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = saved_clean_deck(clean_db)
    app = open_deck(deck_id)
    pitch_warn_toggle(app, "red").set_value(True).run()
    pitch_warn_threshold(app, "red").set_value(2).run()
    pitch_warn_threshold(app, "yellow").set_value(3).run()
    pitch_warn_threshold(app, "blue").set_value(4).run()
    pitch_warn_toggle(app).set_value(False).run()
    assert not app.exception, app.exception
    assert services.pitch_warning() == PitchWarningSettings(
        enabled=False,
        red=ColorWarning(enabled=True, threshold=2),
        yellow=ColorWarning(enabled=False, threshold=3),
        blue=ColorWarning(enabled=True, threshold=4),
    )
    again = open_deck(deck_id)
    assert pitch_warn_toggle(again).value is False
    assert [pitch_warn_toggle(again, c).value for c in PITCH_WARN_COLOR_KEYS] == [
        True,
        False,
        True,
    ]
    assert [pitch_warn_threshold(again, c).value for c in PITCH_WARN_COLOR_KEYS] == [
        2,
        3,
        4,
    ]


def test_pitch_warning_colors_disabled_when_off(
    clean_app: None, clean_db: CardDatabase
) -> None:
    app = open_deck(saved_clean_deck(clean_db))

    def disabled() -> list[bool]:
        return [
            widget.disabled
            for color in PITCH_WARN_COLOR_KEYS
            for widget in (
                pitch_warn_toggle(app, color),
                pitch_warn_threshold(app, color),
            )
        ]

    assert disabled() == [False] * 6
    pitch_warn_toggle(app).set_value(False).run()
    assert not app.exception, app.exception
    assert disabled() == [True] * 6
    assert not pitch_warn_toggle(app).disabled
    assert services.pitch_warning() == PitchWarningSettings(enabled=False)


def test_pitch_warning_setting_changes_status(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = matchup_with_swap(clean_db, *pitch_swap())
    fingerprint = page_view(deck_id).flags.open[0].fingerprint  # type: ignore[union-attr]
    app = open_deck(deck_id)
    needs_attention = "**Bravo** :orange-badge[Needs attention]"
    ready = "**Bravo** :green-badge[Ready]"
    assert needs_attention in markdown_values(app)
    pitch_warn_toggle(app).set_value(False).run()
    assert not app.exception, app.exception
    assert ready in markdown_values(app)
    pitch_warn_toggle(app).set_value(True).run()
    assert needs_attention in markdown_values(app)
    click_key(app, f"mlist_open_{BRAVO_NAME}")
    click_key(app, f"mu_ack_{fingerprint}")
    assert ":green-badge[Ready]" in markdown_values(app)


def test_export_stale_after_pitch_warning_change(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    fake_pdf(monkeypatch)
    app = open_export(export_deck(clean_db))
    click_key(app, "pdf_generate")
    assert downloads(app) == 1
    pitch_warn_threshold(app, "blue").set_value(2).run()
    assert not app.exception, app.exception
    assert [i.value for i in app.main.info] == [export_views.STALE_MESSAGE]
    assert downloads(app) == 0
    assert not app.main.success


def test_made_pdf_hidden_after_nickname_change(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    fake_pdf(monkeypatch)
    app = open_export(export_deck(clean_db))
    click_key(app, "pdf_generate")
    assert downloads(app) == 1
    with get_session(get_engine(services.db_path())) as session:
        repo.set_hero_nicknames(session, HeroNicknames({BRAVO_NAME: "Showman"}))
        session.commit()
    app.run()
    assert not app.exception, app.exception
    assert [i.value for i in app.main.info] == [export_views.STALE_MESSAGE]
    assert downloads(app) == 0


@pytest.mark.slow
def test_export_real_pdf_download(clean_app: None, clean_db: CardDatabase) -> None:
    """Real rendering (needs Pango)."""
    app = open_export(export_deck(clean_db))
    by_key(app, "pdf_generate").click().run(timeout=180)
    assert not app.exception, app.exception
    assert not app.error
    assert downloads(app) == 1
    made = app.session_state[state.PDF_RESULT]
    assert made.result.pdf.startswith(b"%PDF")
    assert made.result.file_name == "Gravy - matchup notes.pdf"


def test_open_matchup_of_a_gone_hero(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    bravo = CardKey(BRAVO_NAME)
    use_cards(
        monkeypatch,
        CardDatabase(
            {c.key: c for c in clean_db if c.key != bravo}, version=clean_db.version
        ),
    )
    app = open_page(deck_id)
    assert any("is not in the card data" in e.value for e in app.main.error)
    click_key(app, "mu_delete")
    next(b for b in app.button if b.key == "mu_del_confirm").click().run()
    assert not app.exception, app.exception
    assert state.OPEN_MATCHUP not in app.session_state
    tab = services.matchups_tab(deck_id)
    assert tab is not None
    assert tab.rows == ()


# --- Card data updates (#80) --------------------------------------------------


def versions_of(deck_id: int) -> str:
    """Return the card data version the saved deck is on."""
    with get_session(get_engine(resolve_db_path())) as session:
        return repo.get_deck(session, deck_id).card_db_version


def captions(app: AppTest) -> list[str]:
    return [c.value for c in app.caption]


def update_button(app: AppTest) -> AppTest:
    """Click the sidebar's "Update card data" and let the app finish."""
    app.sidebar.button(key=state.CARD_UPDATE).click().run()
    assert not app.exception, app.exception
    return app


def fake_fetch(
    monkeypatch: pytest.MonkeyPatch,
    code: int,
    stderr: str = "",
    install: Callable[[], object] | None = None,
) -> list[list[str]]:
    """Replace the fetch script: ``install`` the new data, exit with ``code``."""
    calls: list[list[str]] = []

    def run(command: list[str]) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        if install is not None:
            install()
        return subprocess.CompletedProcess(command, code, "", stderr)

    monkeypatch.setattr(services, "run_fetch", run)
    return calls


def box_shown(app: AppTest) -> bool:
    return "Card data updated" in [s.value for s in app.subheader]


def card_data_infos(app: AppTest) -> list[str]:
    """Return the info alerts about the card data (the home page has its own)."""
    return [i.value for i in app.info if "card data" in i.value]


def toasts(app: AppTest) -> list[tuple[str, int]]:
    """Return each toast's body and duration in seconds."""
    return [(t.value, t.proto.duration) for t in app.toast]


QUIET_TOAST = "**Card data updated**  \nnow sample-2  \nNo deck newly flagged."
"""The toast of an update to the unchanged "sample-2" cards."""


def locked() -> NoReturn:
    msg = "database is locked"
    raise OSError(msg)


def test_startup_applies_new_card_data(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    assert not box_shown(start())
    card_versions("sample-2", banned=(SINK_RED,))
    app = start()
    assert versions_of(deck_id) == "sample-2"
    assert box_shown(app)
    assert "Card data sample-2" in captions(app)
    assert any(c.startswith("sample-1 → sample-2") for c in captions(app))
    assert "#### Newly flagged decks" in [m.value for m in app.markdown]


def test_startup_apply_failure_shows_an_error(
    card_versions: Callable[..., CardDatabase],
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deck_id = saved_deck(text_export())
    card_versions("sample-2")
    monkeypatch.setattr(services, "apply_card_data", locked)
    app = start()
    assert app.error[0].value.startswith(
        "**Your decks can't be updated to the new card data.**"
    )
    assert "database is locked" in app.error[0].value
    assert len(app.sidebar.button) == 0
    assert versions_of(deck_id) == "sample-1"


def test_summary_box_dismiss(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    saved_deck(text_export())
    card_versions("sample-2", banned=(SINK_RED,))
    app = start()
    assert box_shown(app)
    app.main.button(key=state.CARD_UPDATE_DISMISS).click().run()
    assert not app.exception, app.exception
    assert not box_shown(app)
    assert not box_shown(start())  # every session


def test_card_update_without_flags_toasts_and_is_gone(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    assert not start().toast
    card_versions("sample-2")
    app = start()
    assert versions_of(deck_id) == "sample-2"
    assert toasts(app) == [(QUIET_TOAST, 10)]
    assert not box_shown(app)
    again = start()
    assert not again.toast
    assert not box_shown(again)


def test_card_update_with_flags_keeps_the_box_until_dismissed(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    saved_deck(text_export())
    start()
    card_versions("sample-2", banned=(SINK_RED,))
    app = start()
    assert box_shown(app)
    assert not app.toast
    app = start()
    assert box_shown(app)  # still there after a restart
    assert not app.toast
    app.main.button(key=state.CARD_UPDATE_DISMISS).click().run()
    assert not app.exception, app.exception
    assert not box_shown(app)
    assert not app.toast


def test_earlier_flagged_update_keeps_the_merged_box(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    saved_deck(text_export())
    card_versions("sample-2", banned=(SINK_RED,))
    assert box_shown(start())
    card_versions("sample-3", banned=(SINK_RED,))
    app = start()
    assert box_shown(app)
    assert not app.toast
    assert any(c.startswith("sample-1 → sample-3") for c in captions(app))
    assert "#### Newly flagged decks" in [m.value for m in app.markdown]


def test_summary_box_opens_a_flagged_deck(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export(name="Flagged"))
    card_versions("sample-2", banned=(SINK_RED,))
    app = start()
    assert "Flagged" not in [t.value for t in app.title]
    app.main.button(key=f"card_update_open_{deck_id}").click().run()
    assert not app.exception, app.exception
    assert [t.value for t in app.title] == ["Flagged"]
    assert box_shown(app)  # until dismissed


def test_summary_box_opens_a_deck_from_a_review_page(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export(name="Flagged"))
    card_versions("sample-2", banned=(SINK_RED,))
    app = start()
    app.sidebar.button[0].click().run()
    app = paste(app, text_export(name="Other"))
    assert state.PARSED in app.session_state
    assert app.session_state[state.PAGE] != state.Page.HOME
    app.main.button(key=f"card_update_open_{deck_id}").click().run()
    assert not app.exception, app.exception
    assert [t.value for t in app.title] == ["Flagged"]
    assert state.PARSED not in app.session_state


def test_update_button_success(
    card_versions: Callable[..., CardDatabase],
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deck_id = saved_deck(text_export())
    calls = fake_fetch(
        monkeypatch,
        0,
        install=lambda: card_versions("sample-2", banned=(SINK_RED,)),
    )
    app = update_button(start())
    assert len(calls) == 1
    assert "Card data sample-2" in captions(app)
    assert versions_of(deck_id) == "sample-2"
    assert box_shown(app)
    assert not app.error
    assert card_data_infos(app) == []
    assert not app.sidebar.button(key=state.CARD_UPDATE).disabled


def test_updated_without_summary_toasts(
    card_versions: Callable[..., CardDatabase], monkeypatch: pytest.MonkeyPatch
) -> None:
    app = start()
    fake_fetch(monkeypatch, 0, install=lambda: card_versions("sample-2"))
    monkeypatch.setattr(services, "apply_card_data", lambda: None)
    app = update_button(app)
    assert toasts(app) == [("The card data is now sample-2.", 10)]
    assert card_data_infos(app) == []


@pytest.mark.parametrize("preset", [False, True])
def test_button_update_toasts_once(
    card_versions: Callable[..., CardDatabase],
    monkeypatch: pytest.MonkeyPatch,
    *,
    preset: bool,
) -> None:
    """``preset``: a click during the fetch left the finished run to pick up."""
    app = start()
    fake_fetch(monkeypatch, 0, install=lambda: card_versions("sample-2"))
    if preset:
        card_versions("sample-2")
        app.session_state[state.CARD_UPDATE_RUN] = state.CardUpdateRun(
            FetchOutcome(FetchStatus.UPDATED, "sample-2")
        )
        app.run()
        assert not app.exception, app.exception
    else:
        app = update_button(app)
    assert toasts(app) == [(QUIET_TOAST, 10)]
    assert not box_shown(app)
    assert not app.run().toast


def test_update_button_is_disabled_while_running(
    card_versions: Callable[..., CardDatabase], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unexpected error stops the run mid-update, leaving that state to see."""

    def crash(command: list[str]) -> NoReturn:
        msg = "stopped mid-update"
        raise RuntimeError(msg)

    monkeypatch.setattr(services, "run_fetch", crash)
    app = start()
    assert not app.sidebar.button(key=state.CARD_UPDATE).disabled
    app.sidebar.button(key=state.CARD_UPDATE).click().run()
    assert app.exception
    assert app.sidebar.button(key=state.CARD_UPDATE).disabled


def test_a_finished_fetch_is_not_run_again(
    card_versions: Callable[..., CardDatabase], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A click during the fetch reruns the app after the outcome is kept."""
    calls = fake_fetch(monkeypatch, 0)
    app = AppTest.from_file(str(APP), default_timeout=TIMEOUT)
    app.session_state[state.CARD_UPDATE_RUN] = state.CardUpdateRun(
        FetchOutcome(FetchStatus.UP_TO_DATE, "sample-1", "Up to date")
    )
    app.run()
    assert not app.exception, app.exception
    assert not calls
    assert toasts(app) == [("Up to date", 10)]
    assert state.CARD_UPDATE_RUN not in app.session_state


def test_update_button_failure_keeps_decks(
    card_versions: Callable[..., CardDatabase],
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deck_id = saved_deck(text_export())
    fake_fetch(monkeypatch, 1, "fetch_cards: could not download it\n")
    app = update_button(start())
    expected = markup.plain(
        "The card data could not be updated: could not download it. The card "
        "data on disk and your decks are unchanged."
    )
    assert expected in [e.value for e in app.error]
    assert versions_of(deck_id) == "sample-1"
    assert "Card data sample-1" in captions(app)
    assert not box_shown(app)
    assert not app.sidebar.button(key=state.CARD_UPDATE).disabled
    assert expected not in [e.value for e in app.run().error]  # shown once


def test_up_to_date_toasts(
    card_versions: Callable[..., CardDatabase], monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_fetch(monkeypatch, 0)
    app = update_button(start())
    expected = markup.plain("The card data is already up to date (sample-1).")
    assert toasts(app) == [(expected, 10)]
    assert card_data_infos(app) == []
    assert expected not in [e.value for e in app.error]


def test_update_button_exit_3_then_rerun(
    card_versions: Callable[..., CardDatabase],
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deck_id = saved_deck(text_export())
    app = start()
    fake_fetch(
        monkeypatch,
        3,
        "fetch_cards: the decks were not updated\n",
        install=lambda: card_versions("sample-2", banned=(SINK_RED,)),
    )
    app = update_button(app)
    assert versions_of(deck_id) == "sample-2"
    assert box_shown(app)
    assert card_data_infos(app) == []
    assert not app.warning
    assert not any("could not be updated" in e.value for e in app.error)


def test_update_button_exit_3_apply_failure_shows_the_error_screen(
    card_versions: Callable[..., CardDatabase],
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deck_id = saved_deck(text_export())
    app = start()

    def install() -> None:
        card_versions("sample-2")
        monkeypatch.setattr(services, "apply_card_data", locked)

    fake_fetch(monkeypatch, 3, install=install)
    app = update_button(app)
    assert app.error[0].value.startswith(
        "**Your decks can't be updated to the new card data.**"
    )
    assert versions_of(deck_id) == "sample-1"
    assert not app.warning


def test_deck_with_a_missing_card_is_usable(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    services.create_matchup(deck_id, BRAVO_NAME)
    card_versions("sample-2", without=(CardKey("Blood on Her Hands", Pitch.YELLOW),))
    app = open_deck(deck_id)
    assert [t.label for t in app.tabs][:4] == ["Deck", "Tags", "Rules", "Matchups"]
    assert any("not in the card data sample-2" in e.value for e in app.error)
    assert app.button(key="rule_new")
    app.button(key=f"mlist_open_{BRAVO_NAME}").click().run()
    assert not app.exception, app.exception
    assert any("not in the card data sample-2" in e.value for e in app.error)


def test_suggestion_banner_creates_selected_heroes(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    with get_session(get_engine(resolve_db_path())) as session:
        deck = repo.get_deck(session, deck_id)
        plans.add_notices(
            session,
            deck,
            NoticeKind.SUGGESTED,
            [CardKey(DORI_NAME), CardKey(GRAVY_NAME)],
        )
        session.commit()
    app = open_deck(deck_id)
    assert "mlist_suggest_create" in {b.key for b in app.main.button}
    app.checkbox(key=f"mlist_suggest_{GRAVY_NAME}").set_value(False).run()
    click_key(app, "mlist_suggest_create")
    view = services.matchups_tab(deck_id)
    assert view is not None
    assert [row.plan.hero.name for row in view.rows] == [DORI_NAME]
    assert view.suggested == ()
    assert GRAVY_NAME in [
        e.hero for e in view.not_started
    ]  # unticked: still Not started


def test_archived_list_open_delete_and_notice_dismiss(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    key = CardKey(BRAVO_NAME)
    with get_session(get_engine(resolve_db_path())) as session:
        deck = repo.get_deck(session, deck_id)
        plans.set_archived(session, deck, key, archived=True)
        plans.add_notices(session, deck, NoticeKind.ARCHIVED, [key])
        session.commit()
    app = open_deck(deck_id)
    assert "mlist_notice_dismiss" in {b.key for b in app.main.button}
    assert any("Archived (1)" in e.label for e in app.tabs[3].expander)
    click_key(app, "mlist_notice_dismiss")
    assert "mlist_notice_dismiss" not in {b.key for b in app.main.button}
    click_key(app, f"mlist_archived_open_{BRAVO_NAME}")
    assert "Archived: archived." in [m.value for m in app.main.markdown]


# --- Forked decks (#35) -------------------------------------------------------------


def fork_source(text_export: Callable[..., str]) -> int:
    """Save a deck with a role tag and a matchup; return its id."""
    deck_id = saved_deck(text_export(name="Source").split("\nSee the full")[0])
    services.set_role_tags(deck_id, SINK_RED, ["slow"])
    services.create_matchup(deck_id, GRAVY_NAME)
    return deck_id


def fork_page(text_export: Callable[..., str]) -> AppTest:
    """Paste an export without a link: the target page lists the saved decks."""
    export = text_export(name="Fork").split("\nSee the full")[0]
    return paste(import_page(), export)


def copy_box(app: AppTest) -> Selectbox:
    return app.main.selectbox(key=state.CHOICE_COPY)


def stored_plan(name: str) -> tuple[frozenset[tuple[CardKey, str]], list[CardKey]]:
    """Return the role tags and matchup heroes stored for the deck ``name``."""
    with get_session(get_engine(resolve_db_path())) as session:
        deck = next(d for d in repo.list_decks(session) if d.name == name)
        tags = plans.load_tags(session, deck)
        heroes = [m.hero for m in plans.list_matchups(session, deck)]
    return tags.role, heroes


def start_fork(app: AppTest, source: int | None) -> AppTest:
    """Choose "Create a new deck" (with ``source`` to copy) and continue."""
    app.main.radio[0].set_value("Create a new deck").run()
    if source is not None:
        copy_box(app).set_value(source).run()
    return click(app, "Continue")


def test_fork_picker_lists_same_hero_decks_and_copies(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    source = fork_source(text_export)
    app = fork_page(text_export)
    box = copy_box(app)
    assert box.label == "Copy plan from"
    assert box.disabled  # no radio answer yet
    assert box.value is None
    app.main.radio[0].set_value("Create a new deck").run()
    box = copy_box(app)
    assert not box.disabled
    assert len(box.options) == 1
    assert box.options[0].startswith("Source (Classic Constructed)")
    app = start_fork(app, source)
    assert any(
        "Plan copied from Source" in i.value and "matchups: 1" in i.value
        for i in app.info
    )
    roles, heroes = stored_plan("Fork")
    assert roles == {(SINK_RED, "slow")}
    assert heroes == [CardKey(GRAVY_NAME)]


def test_fork_without_a_pick_copies_nothing(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    fork_source(text_export)
    app = start_fork(fork_page(text_export), None)
    assert not any("Plan copied" in i.value for i in app.info)
    assert stored_plan("Fork") == (frozenset(), [])


def test_picker_is_disabled_and_ignored_for_a_sync(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    source = fork_source(text_export)
    app = fork_page(text_export)
    app.main.radio[0].set_value("Create a new deck").run()
    copy_box(app).set_value(source).run()
    app.main.radio[0].set_value("Sync into an existing deck").run()
    assert copy_box(app).disabled
    app.main.selectbox(key=state.CHOICE_DECK).set_value(source).run()
    app = click(app, "Continue")
    assert app.session_state[state.COPY_CHOICE] is None
    assert not any("Plan copied" in i.value for i in app.info)


def test_no_picker_without_a_same_hero_deck(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app = paste(import_page(), text_export(name="First"))
    assert state.CHOICE_COPY not in {s.key for s in app.main.selectbox}


def test_fork_from_another_format(
    sample_app: None, text_export: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    ll_text = text_export(name="Source").replace("Classic Constructed", "Living Legend")
    unlinked = ll_text.split("\nSee the full")[0]
    source = saved_deck(unlinked)
    services.create_matchup(source, GRAVY_NAME)
    pdf_only(monkeypatch)
    app = paste(import_page(), "pdf")
    app.main.radio[0].set_value("Create a new deck").run()
    pick_format(app, Format.CC)
    box = copy_box(app)
    assert box.options[0].startswith("Source (Living Legend)")  # any format is listed
    box.set_value(source).run()
    app = click(app, "Continue")
    assert any("Plan copied from Source" in i.value for i in app.info)
    assert stored_plan("Dorinthea Ironsong")[1] == [CardKey(GRAVY_NAME)]


def test_builtin_turn_tags_listed(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app = open_deck(saved_deck(text_export()))
    keys = {m.key for m in app.multiselect}
    assert {"opp_heroes_Go first", "opp_heroes_Go second"} <= keys
    assert "opp_rnbtn_Go first" not in {b.key for b in app.button}
    assert any("sets turn order" in c.value for c in app.caption)


def test_turn_tag_move_toast(sample_app: None, text_export: Callable[..., str]) -> None:
    deck_id = saved_deck(text_export())
    app = open_deck(deck_id)
    app.multiselect(key="opp_heroes_Go first").set_value([KAYO_NAME]).run()
    app.multiselect(key="opp_heroes_Go second").set_value([KAYO_NAME]).run()
    assert not app.exception, app.exception
    assert any("moved from" in t.value for t in app.toast)
    assert app.multiselect(key="opp_heroes_Go first").value == []


def test_matchup_turn_labels(sample_app: None, text_export: Callable[..., str]) -> None:
    deck_id = saved_deck(text_export())
    services.create_matchup(deck_id, BRAVO_NAME)
    services.add_opponent_tag(deck_id, "Go first", [BRAVO_NAME])
    app = open_deck(deck_id)
    assert any("First (tag)" in m.value for m in app.markdown)
    app = click_key(app, f"mlist_open_{BRAVO_NAME}")
    assert "Automatic: Go first (opponent tag)" in app.radio(key="mu_turn").options
    app.radio(key="mu_turn").set_value("second").run()
    assert any("tagged" in w.value for w in app.warning)
    app.radio(key="mu_turn").set_value("no_preference").run()
    assert not app.exception, app.exception
    assert "No preference" in app.radio(key="mu_turn").options
    assert not any("tagged" in w.value for w in app.warning)
    assert any("No preference" in c.value for c in app.caption)


# --- Rule suggestions (#38) -------------------------------------------------------------


def bring_in(count: int) -> rule_views.RuleDraft:
    """Return a hero draft swapping ``count`` copies of a filler for a side filler."""
    action = rule_views.ConcreteSwapDraft(
        1,
        outs=(rule_views.SwapRow(10, FILLERS[0], count),),
        ins=(rule_views.SwapRow(20, SIDE_FILLERS[1], count),),
    )
    return rule_views.RuleDraft(actions=(action,), next_uid=2)


def suggesting_deck(
    clean_db: CardDatabase, decklist: DeckList | None = None
) -> tuple[int, int]:
    """Save Bravo (one copy swapped) and Dorinthea (two), both tagged "aggro".

    Return the deck id and the list position of the opponent tag suggestion.
    """
    deck_id = saved_clean_deck(clean_db)
    if decklist is not None:
        with get_session(get_engine(services.db_path())) as session:
            deck = repo.create_deck(
                session,
                name="Heads",
                deck_format=Format.CC,
                decklist=decklist,
                card_db_version="sample-1",
            )
            session.commit()
            assert deck.id is not None
            deck_id = deck.id
    for hero, count in ((BRAVO_NAME, 1), (DORI_NAME, 2)):
        services.create_matchup(deck_id, hero)
        assert services.save_rule(deck_id, bring_in(count), None, plan=pk(hero)) == ()
    services.add_opponent_tag(deck_id, "aggro", [BRAVO_NAME, DORI_NAME])
    return deck_id, tag_row(deck_id)


def tag_row(deck_id: int) -> int:
    """Return the list position of the shared opponent tag suggestion."""
    return next(
        index
        for index, row in enumerate(services.suggestions(deck_id))
        if isinstance(row.suggestion, SharedOpponentTag)
    )


def suggestion_count(app: AppTest) -> str:
    """Return the label of the Rules tab's suggestions list ("" without one)."""
    found = [e.label for e in app.expander if e.label.startswith("Suggestions")]
    return found[0] if found else ""


@pytest.mark.parametrize("choice", ["keep", "accept"])
def test_suggestion_preview_apply(
    clean_app: None, clean_db: CardDatabase, choice: str
) -> None:
    deck_id, row = suggesting_deck(clean_db)
    app = click_key(open_deck(deck_id), f"sg_preview_{row}")
    assert app.session_state[state.PAGE] == state.Page.SUGGESTION
    assert app.subheader[0].value.startswith("New general rule: vs aggro")
    assert "1 moves its swaps into the rule" in app.caption[0].value
    radio = app.radio(key=f"sg_keep_{DORI_NAME}")
    assert radio.value == "keep"  # two copies there, the rule has one
    radio.set_value(choice).run()
    assert services.rules_tab(deck_id) == []  # nothing saved before Apply
    assert any("59" in e.value for e in app.error)  # a new Error, not a warning
    app = click_key(app, "sg_apply")
    assert app.session_state[state.PAGE] == state.Page.HOME
    assert len(services.rules_tab(deck_id)) == 1
    dori = services.matchup_page(deck_id, pk(DORI_NAME))
    assert dori is not None
    assert dori.result is not None
    assert dori.result.match_deck_count == (60 if choice == "keep" else 59)


def test_suggestion_cancel_writes_nothing(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id, row = suggesting_deck(clean_db)
    before = services.matchup_page(deck_id, pk(DORI_NAME))
    app = click_key(open_deck(deck_id), f"sg_preview_{row}")
    app = click_key(app, "sg_cancel")
    assert app.session_state[state.PAGE] == state.Page.HOME
    assert services.rules_tab(deck_id) == []
    assert services.matchup_page(deck_id, pk(DORI_NAME)) == before


def test_suggestion_dismiss_until_pattern_changes(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id, row = suggesting_deck(clean_db)
    total = len(services.suggestions(deck_id))
    app = open_deck(deck_id)
    assert suggestion_count(app) == f"Suggestions ({total})"
    app = click_key(app, f"sg_dismiss_{row}")
    assert suggestion_count(app) == (f"Suggestions ({total - 1})" if total > 1 else "")
    section = services.matchup_rules(deck_id, pk(BRAVO_NAME))
    assert section is not None
    [rule] = [r.rule_id for r in section.hero_rules]
    assert services.save_rule(deck_id, bring_in(2), rule, plan=pk(BRAVO_NAME)) == ()
    app.run()
    assert (
        suggestion_count(app) == f"Suggestions ({len(services.suggestions(deck_id))})"
    )


def test_suggestion_needs_loadout_choice(
    clean_app: None, clean_db: CardDatabase
) -> None:
    base = clean_decklist(clean_db)
    two_heads = DeckList(
        SAMPLE_HERO,
        clean_db,
        main=dict(base.main),
        side_cards=dict(base.side_cards),
        default_loadout={**base.default_loadout, SPARE_HEAD: 1},
    )
    deck_id, row = suggesting_deck(clean_db, two_heads)
    app = click_key(open_deck(deck_id), f"sg_preview_{row}")
    assert any("Pick the default loadout" in i.value for i in app.info)
    assert "sg_apply" not in {b.key for b in app.main.button}


@pytest.mark.parametrize("button", ["sg_offer_review", "sg_offer_dismiss"])
def test_suggestions_offered_after_matchup_import(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
    button: str,
) -> None:
    deck_id = sideboard_deck(db)
    services.create_matchup(deck_id, DORI_NAME)
    action = rule_views.ConcreteSwapDraft(
        1,
        outs=(rule_views.SwapRow(10, BLOOD_YELLOW, 1),),
        ins=(rule_views.SwapRow(20, SINK_RED, 1),),
    )
    draft = rule_views.RuleDraft(actions=(action,), next_uid=2)
    assert services.save_rule(deck_id, draft, None, plan=pk(DORI_NAME)) == ()
    services.add_opponent_tag(deck_id, "aggro", [BRAVO_NAME, DORI_NAME])
    assert services.suggestions(deck_id) == ()  # one matchup is no pattern
    app = import_screen(open_deck(deck_id), monkeypatch, matchup_block("Bravo", *SWAP))
    app = click(app, "Import 1 matchup")
    assert any("found in your matchups" in m.value for m in app.markdown)
    app = click_key(app, button)
    assert not any("found in your matchups" in m.value for m in app.markdown)
    opened = next(e for e in app.expander if e.label.startswith("Suggestions"))
    assert opened.proto.expanded is (button == "sg_offer_review")


def matchup_flags(app: AppTest) -> list[str]:
    """Return the texts of the matchup page's rule suggestion flags."""
    return [i.value for i in app.info if i.value.startswith("Rule suggestion:")]


def on_matchup(deck_id: int, hero: str) -> AppTest:
    """Open the matchup page against ``hero``."""
    return click_key(open_deck(deck_id), f"mlist_open_{hero}")


def test_matchup_page_flags_only_its_suggestions(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id, _ = suggesting_deck(clean_db)
    services.create_matchup(deck_id, GRAVY_NAME)  # in no pattern
    services.set_pitch_warning(PitchWarningSettings(enabled=False))  # only suggestions
    app = on_matchup(deck_id, BRAVO_NAME)
    assert len(matchup_flags(app)) == len(services.suggestions(deck_id)) > 0
    assert any("heroes tagged **aggro**" in text for text in matchup_flags(app))
    assert any(s.value == "Flags" for s in app.subheader)
    page = services.matchup_page(deck_id, pk(BRAVO_NAME))
    assert page is not None
    assert page.status is MatchupStatus.READY  # info only
    app = click_key(click_key(app, "mu_back"), f"mlist_open_{GRAVY_NAME}")
    assert matchup_flags(app) == []


def test_matchup_flags_hidden_while_editing_a_hero_rule(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id, _ = suggesting_deck(clean_db)
    app = click_key(on_matchup(deck_id, BRAVO_NAME), "mu_rule_new")
    assert matchup_flags(app) == []


def test_matchup_suggestion_dismiss_hides_it_on_the_rules_tab(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id, _ = suggesting_deck(clean_db)
    total = len(services.suggestions(deck_id))
    app = click_key(on_matchup(deck_id, BRAVO_NAME), "mu_sg_dismiss_0")
    assert len(matchup_flags(app)) == total - 1
    app = click_key(app, "mu_back")
    assert suggestion_count(app) == (f"Suggestions ({total - 1})" if total > 1 else "")


@pytest.mark.parametrize("button", ["sg_back", "sg_cancel", "sg_apply"])
def test_matchup_suggestion_preview_returns_to_the_matchup(
    clean_app: None, clean_db: CardDatabase, button: str
) -> None:
    deck_id, _ = suggesting_deck(clean_db)
    app = on_matchup(deck_id, DORI_NAME)
    index = next(
        i for i, text in enumerate(matchup_flags(app)) if "heroes tagged" in text
    )
    app = click_key(app, f"mu_sg_preview_{index}")
    assert app.session_state[state.PAGE] == state.Page.SUGGESTION
    assert app.button(key="sg_back").label == "Back to matchup"
    app = click_key(app, button)
    assert app.session_state[state.PAGE] == state.Page.MATCHUP
    assert app.session_state[state.OPEN_MATCHUP] == pk(DORI_NAME)
    assert len(services.rules_tab(deck_id)) == (1 if button == "sg_apply" else 0)


def untagged_deck(clean_db: CardDatabase) -> int:
    """Save three matchups bringing in the same card, with no shared tag."""
    deck_id = saved_clean_deck(clean_db)
    for hero in (BRAVO_NAME, DORI_NAME, GRAVY_NAME):
        services.create_matchup(deck_id, hero)
        assert services.save_rule(deck_id, bring_in(1), None, plan=pk(hero)) == ()
    return deck_id


def test_missing_tag_preview_applies_the_shown_name(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = untagged_deck(clean_db)
    app = click_key(open_deck(deck_id), "sg_preview_0")
    assert "sg_apply" not in {b.key for b in app.main.button}
    assert app.subheader[0].value.startswith("Tag 3 heroes together, then:")
    app.text_input(key="sg_tag").set_value(GO_FIRST).run()
    assert any("built-in" in w.value for w in app.warning)
    assert "sg_apply" not in {b.key for b in app.main.button}
    app.text_input(key="sg_tag").set_value("wide").run()
    assert app.subheader[0].value.startswith("Tag 3 heroes together, then:")
    app.text_input(key="sg_tag").set_value("narrow")
    app = click_key(app, "sg_apply")  # the name changed with the click
    assert services.rules_tab(deck_id) == []
    assert any("tag name changed" in w.value for w in app.warning)
    app = click_key(app, "sg_apply")
    assert len(services.rules_tab(deck_id)) == 1
    view = services.tags_view(deck_id)
    assert view is not None
    assert [t.tag for t in view.opponent.tags if not t.builtin] == ["narrow"]


def test_suggestion_choice_follows_a_new_default(
    clean_app: None, clean_db: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    deck_id, row = suggesting_deck(clean_db)
    real = services.preview_suggestion
    surplus = [False]

    def shown(
        deck: int, suggestion: Suggestion, rule: str, name: str | None
    ) -> suggestion_views.PreviewView:
        view = real(deck, suggestion, rule, name)
        assert view is not None
        entries = tuple(
            dataclasses.replace(e, default_keep=surplus[0]) for e in view.entries
        )
        return dataclasses.replace(view, entries=entries)

    monkeypatch.setattr(services, "preview_suggestion", shown)
    app = click_key(open_deck(deck_id), f"sg_preview_{row}")
    assert app.radio(key=f"sg_keep_{DORI_NAME}").value == "accept"
    surplus[0] = True
    app.run()
    assert app.radio(key=f"sg_keep_{DORI_NAME}").value == "keep"


# --- New sideboard card suggestions (#130) -------------------------------------------


def new_card_deck(clean_db: CardDatabase) -> int:
    """Save two matchups bringing in the twin of the new card ``SIDE_FILLERS[0]``."""
    deck_id = saved_clean_deck(clean_db)
    new, twin = SIDE_FILLERS[0], SIDE_FILLERS[1]
    services.set_role_tags(deck_id, new, ["wall"])
    services.set_role_tags(deck_id, twin, ["wall"])
    for hero in (BRAVO_NAME, DORI_NAME):
        services.create_matchup(deck_id, hero)
        draft = swap_draft([FILLERS[0]], [twin])
        assert services.save_rule(deck_id, draft, None, plan=pk(hero)) == ()
    with get_session(get_engine(services.db_path())) as session:
        new_cards.add_new_cards(session, repo.get_deck(session, deck_id), [new])
        session.commit()
    return deck_id


def suggested_heroes(deck_id: int) -> list[str]:
    found = services.new_card_suggestions(deck_id)
    return sorted(m.plan.hero.name for card in found for m in card.matchups)


def new_card_keys(app: AppTest) -> set[str]:
    keys = (b.key or "" for b in app.main.button)
    return {key for key in keys if key.startswith(("nc_", "mu_nc_"))}


def test_new_card_box_and_dismiss(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = new_card_deck(clean_db)
    new = SIDE_FILLERS[0]
    app = open_deck(deck_id)
    assert "**New sideboard cards (1)**" in [m.value for m in app.markdown]
    assert f"nc_add_{new}_{BRAVO_NAME}" in new_card_keys(app)
    app = click_key(app, f"nc_dismiss_{new}")
    assert new_card_keys(app) == set()
    assert suggested_heroes(deck_id) == []


def test_new_card_flag_dismisses_one_matchup(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = new_card_deck(clean_db)
    new = SIDE_FILLERS[0]
    app = open_page(deck_id)
    assert any("New sideboard card" in i.value for i in app.info)
    app = click_key(app, f"mu_nc_dismiss_{new}")
    assert not any("New sideboard card" in i.value for i in app.info)
    assert suggested_heroes(deck_id) == [DORI_NAME]


@pytest.mark.parametrize("button", ["Save rule", "Cancel"])
def test_new_card_add_rule(
    clean_app: None, clean_db: CardDatabase, button: str
) -> None:
    deck_id = new_card_deck(clean_db)
    new = SIDE_FILLERS[0]
    app = click_key(open_deck(deck_id), f"nc_add_{new}_{BRAVO_NAME}")
    assert app.session_state[state.OPEN_MATCHUP] == pk(BRAVO_NAME)
    editor = app.session_state[state.RULE_EDITOR]
    (action,) = editor.draft.actions
    assert [(row.key, row.count) for row in action.ins] == [(new, 1)]
    assert action.outs == ()
    # No flag while the hero rule is edited.
    assert f"mu_nc_add_{new}" not in new_card_keys(app)
    assert len(services.matchup_rules(deck_id, pk(BRAVO_NAME)).hero_rules) == 1
    app = click(app, button)
    saved = button == "Save rule"
    assert len(services.matchup_rules(deck_id, pk(BRAVO_NAME)).hero_rules) == 1 + saved
    assert (f"mu_nc_add_{new}" in new_card_keys(app)) is not saved
    assert suggested_heroes(deck_id) == sorted(
        [DORI_NAME] if saved else [BRAVO_NAME, DORI_NAME]
    )


@pytest.mark.parametrize("page", ["deck", "matchup"])
def test_new_card_dismiss_after_the_deck_is_deleted(
    clean_app: None, clean_db: CardDatabase, page: str
) -> None:
    deck_id = new_card_deck(clean_db)
    new = SIDE_FILLERS[0]
    on_page = page == "matchup"
    app = open_page(deck_id) if on_page else open_deck(deck_id)
    services.delete_deck(deck_id)
    key = f"mu_nc_dismiss_{new}" if on_page else f"nc_dismiss_{new}"
    click_key(app, key)  # asserts there is no exception


FIRST_BRAVO = PlanKey(CardKey(BRAVO_NAME), PlanKind.FIRST)


def variant_deck(clean_db: CardDatabase) -> int:
    """Save the clean deck: Bravo with one hero rule, on in both of two plans."""
    deck_id = matchup_with_swap(clean_db, *pitch_swap())
    shared = services.matchup_rules(deck_id, pk(BRAVO_NAME)).hero_rules[0]
    services.create_variant(deck_id, FIRST_BRAVO, [shared.rule_id])
    return deck_id


def test_variant_pages_and_list(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = variant_deck(clean_db)
    app = open_deck(deck_id)
    keys = {b.key for b in app.main.button}
    assert {f"mlist_open_{BRAVO_NAME}", f"mlist_open_{FIRST_BRAVO}"} <= keys
    app = click_key(app, f"mlist_open_{FIRST_BRAVO}")
    assert app.session_state[state.OPEN_MATCHUP] == FIRST_BRAVO
    assert [t.value for t in app.title] == ["Gravy vs. Bravo — Going first"]
    assert "mu_turn" not in {r.key for r in app.radio}
    assert any("Use this plan when you go first." in i.value for i in app.info)
    assert "Also on in: Matchup" in [c.value for c in app.caption]
    app = click_key(app, "mu_plan_0")
    assert app.session_state[state.OPEN_MATCHUP] == pk(BRAVO_NAME)
    assert app.radio(key="mu_turn").value == "default"
    assert "Also on in: Going first" in [c.value for c in app.caption]


def test_add_and_rename_a_variant(
    clean_app: None, clean_db: CardDatabase, rerun_spy: list[str]
) -> None:
    deck_id = variant_deck(clean_db)
    app = click_key(open_page(deck_id), "mu_variant")
    app.radio(key="var_kind").set_value(PlanKind.CUSTOM).run()
    app.text_input(key="var_name").set_value("Fatigue").run()
    click_dialog(app, "var_create", rerun_spy)
    custom = PlanKey(CardKey(BRAVO_NAME), PlanKind.CUSTOM, "Fatigue")
    assert app.session_state[state.OPEN_MATCHUP] == custom
    app.text_input(key="mu_variant_name").set_value("Grind").run()
    assert not app.exception, app.exception
    renamed = PlanKey(CardKey(BRAVO_NAME), PlanKind.CUSTOM, "Grind")
    assert app.session_state[state.OPEN_MATCHUP] == renamed
    app.text_input(key="mu_variant_name").set_value("Going first").run()
    assert app.session_state[state.OPEN_MATCHUP] == renamed
    assert app.error
    app = click_key(app, "mu_delete")
    assert not any("used by no other plan" in m.value for m in app.markdown)
    click_dialog(app, "mu_del_confirm", rerun_spy)
    tab = services.matchups_tab(deck_id)
    assert tab is not None
    assert [r.plan for r in tab.rows] == [pk(BRAVO_NAME), FIRST_BRAVO]


def test_variant_from_the_not_started_list(
    clean_app: None, clean_db: CardDatabase, rerun_spy: list[str]
) -> None:
    deck_id = saved_clean_deck(clean_db)
    app = click_key(open_deck(deck_id), f"mlist_variant_{BRAVO_NAME}")
    app.radio(key="var_kind").set_value(PlanKind.SECOND).run()
    click_dialog(app, "var_create", rerun_spy)
    second = PlanKey(CardKey(BRAVO_NAME), PlanKind.SECOND)
    assert app.session_state[state.OPEN_MATCHUP] == second


def test_archived_plans_of_one_hero_are_listed(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = variant_deck(clean_db)
    with get_session(get_engine(services.db_path())) as session:
        deck = repo.get_deck(session, deck_id)
        plans.set_archived(session, deck, CardKey(BRAVO_NAME), archived=True)
        session.commit()
    app = open_deck(deck_id)
    keys = {b.key for b in app.main.button}
    assert {
        f"mlist_archived_open_{BRAVO_NAME}",
        f"mlist_archived_open_{FIRST_BRAVO}",
    } <= keys
    app = click_key(app, f"mlist_archived_open_{BRAVO_NAME}")
    assert by_key(app, "mu_variant").disabled


def test_import_plan_pick_survives_the_nicknames_page(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(
        open_deck(deck_id), monkeypatch, matchup_block("Bravo fatigue", *SWAP)
    )
    (plan_box,) = (s for s in app.selectbox if str(s.key).startswith("mi_plan_"))
    assert plan_box.value is PlanKind.CUSTOM
    (name,) = (t for t in app.text_input if str(t.key).startswith("mi_name_"))
    assert name.value == "fatigue"
    name.set_value("Grind").run()
    app.sidebar.button(key="nickname_open").click().run()
    app = click_key(app, "nick_back")
    (name,) = (t for t in app.text_input if str(t.key).startswith("mi_name_"))
    assert name.value == "Grind"
    app = click(app, "Import 1 matchup")
    tab = services.matchups_tab(deck_id)
    assert tab is not None
    assert [r.plan.name for r in tab.rows] == ["Grind"]


def test_rename_closes_the_rule_editor(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = saved_clean_deck(clean_db)
    custom = PlanKey(CardKey(BRAVO_NAME), PlanKind.CUSTOM, "Grind")
    services.create_variant(deck_id, custom, [])
    app = click_key(open_deck(deck_id), f"mlist_open_{custom}")
    app = click_key(app, "mu_rule_new")
    assert state.RULE_EDITOR in app.session_state
    app.text_input(key="mu_variant_name").set_value("Slow").run()
    assert not app.exception, app.exception
    assert state.RULE_EDITOR not in app.session_state


def test_add_variant_without_a_settled_loadout(
    clean_app: None, clean_db: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    deck_id = variant_deck(clean_db)
    page = services.matchup_page

    def unsettled(deck: int, plan: PlanKey) -> object:
        view = page(deck, plan)
        assert view is not None
        return dataclasses.replace(view, message="Choose a loadout first.")

    monkeypatch.setattr(services, "matchup_page", unsettled)
    app = click_key(open_page(deck_id), "mu_variant")
    assert "var_create" in {b.key for b in app.button}


def test_two_plans_in_new_card_box_and_suggestion_preview(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = new_card_deck(clean_db)
    shared = services.matchup_rules(deck_id, pk(BRAVO_NAME)).hero_rules[0]
    services.create_variant(deck_id, FIRST_BRAVO, [shared.rule_id])
    services.add_opponent_tag(deck_id, "aggro", [BRAVO_NAME, DORI_NAME])
    app = open_deck(deck_id)
    new = SIDE_FILLERS[0]
    assert {f"nc_add_{new}_{BRAVO_NAME}", f"nc_add_{new}_{FIRST_BRAVO}"} <= (
        new_card_keys(app)
    )
    app = click_key(app, f"sg_preview_{tag_row(deck_id)}")
    assert app.session_state[state.PAGE] == state.Page.SUGGESTION
    shown = [str(m.value) for m in (*app.markdown, *app.caption)]
    shown += [e.label for e in app.expander]
    assert any("Going first" in text for text in shown), shown
    app = click_key(app, "sg_apply")
    assert app.session_state[state.PAGE] == state.Page.HOME
    plain = services.matchup_page(deck_id, pk(BRAVO_NAME))
    first = services.matchup_page(deck_id, FIRST_BRAVO)
    assert plain is not None
    assert first is not None
    assert plain.result is not None
    assert first.result is not None
    assert plain.result.match_deck_count == first.result.match_deck_count


def test_sync_review_draws_two_plans_of_one_hero(
    sample_app: None, db: CardDatabase
) -> None:
    services.open_library()
    with get_session(get_engine(services.db_path())) as session:
        deck_id = three_plans(session, db)
        submit_moved(session, db, deck_id)
    app = AppTest.from_file(str(APP), default_timeout=TIMEOUT)
    app.session_state[state.OPEN_DECK] = deck_id
    app.session_state[state.PAGE] = state.Page.CHANGE_REVIEW
    app.run()
    assert not app.exception, app.exception
    shown = " ".join(str(m.value) for m in app.markdown)
    assert "Going first" in shown
    assert "Third" in shown
    app = click_key(app, "cr_apply")
    assert app.session_state[state.PAGE] == state.Page.HOME


def test_delete_dialog_counts_the_plans_own_rules(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = variant_deck(clean_db)
    draft = swap_draft(*pitch_swap())
    assert services.save_rule(deck_id, draft, None, plan=FIRST_BRAVO) == ()
    app = click_key(open_deck(deck_id), f"mlist_open_{FIRST_BRAVO}")
    app = click_key(app, "mu_delete")
    expected = "1 hero rule used by no other plan is deleted too."
    assert any(expected in m.value for m in app.markdown), [
        m.value for m in app.markdown
    ]


def test_sibling_plan_caption_in_suggestion_preview(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id, _ = suggesting_deck(clean_db)
    services.create_variant(deck_id, FIRST_BRAVO, [])
    app = click_key(open_deck(deck_id), f"sg_preview_{tag_row(deck_id)}")
    captions = [c.value for c in app.caption]
    assert "This plan doesn't have the whole swap, so it starts on keep." in captions
    assert app.radio(key=f"sg_keep_{FIRST_BRAVO}").value == "keep"


def test_variant_pages_word_no_preference(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = variant_deck(clean_db)
    services.set_turn_order_default(deck_id, TurnOrder.NO_PREFERENCE)
    app = open_deck(deck_id)
    assert any(
        "Preferred: no preference" in m.value for m in [*app.markdown, *app.caption]
    )
    app = click_key(app, f"mlist_open_{FIRST_BRAVO}")
    assert any(
        "against Bravo: no preference (deck default)" in i.value for i in app.info
    )
    assert any(
        "When going first · preferred: no preference" in c.value for c in app.caption
    )


def test_fork_keeps_a_copied_no_preference(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    source = fork_source(text_export)
    services.set_turn_order_default(source, TurnOrder.NO_PREFERENCE)
    start_fork(fork_page(text_export), source)
    with get_session(get_engine(resolve_db_path())) as session:
        deck = next(d for d in repo.list_decks(session) if d.name == "Fork")
        assert deck.turn_order_default is TurnOrder.NO_PREFERENCE


# --- Deck page edits and open loadout picks (#127) ----------------------------------

OVERFLOW_ARENA = "1x Talishar, the Lost Prince\n1x Parry Blade\n1x Teklo Base Head"


def pending_pick_app(text_export: Callable[..., str]) -> tuple[AppTest, int]:
    """Sync an export that leaves the hands open into a saved deck and confirm."""
    deck_id = saved_deck(text_export(arena=FIT_ARENA))
    app = open_deck(deck_id)
    app.sidebar.button[0].click().run()
    app = paste(app, text_export(arena=OVERFLOW_ARENA))
    assert "Default loadout" not in subheaders(app)
    app = click(app, "Confirm sync")
    assert app.success[0].value.startswith("Saved for review: pick Test deck's")
    return app, deck_id


def test_open_slot_waits_on_the_deck_tab(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app, deck_id = pending_pick_app(text_export)
    assert not has_key(app, "cr_open")
    assert any("until you save" in w.value for w in app.warning)
    assert by_key(app, "cr_pick_save").disabled
    app = wear(app, "Hands", "Parry Blade")
    assert not any("until you save" in w.value for w in app.warning)
    app = click_key(app, "cr_pick_save")
    assert app.success[0].value == "Loadout picked: Test deck is up to date."
    assert not services.deck_view(deck_id).review_pending
    assert not has_key(app, "cr_pick_save")
    assert worn(app, "Hands") == ["Parry Blade"]


def test_discarded_pick_leaves_no_state(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app, deck_id = pending_pick_app(text_export)
    app = wear(app, "Hands", "Parry Blade")
    app = click_key(app, "cr_pick_discard")
    app = click_key(app, "cr_discard_yes")
    assert not services.deck_view(deck_id).review_pending
    assert state.WORN not in app.session_state
    assert worn(app, "Hands") == ["Arcane Lantern", "Parry Blade"]


def test_stale_pending_pick_leads_to_the_review_page(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app, deck_id = pending_pick_app(text_export)
    with get_session(get_engine(services.db_path())) as session:
        repo.set_loadout_choice(session, repo.get_deck(session, deck_id), {PARRY: 1})
        session.commit()
    app.run()
    assert not app.exception, app.exception
    assert "cr_pick_save" not in {b.key for b in app.main.button}
    assert "cr_open" in {b.key for b in app.main.button}


def test_matchup_offer_waits_for_the_pick(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    parsed = pdf_with(matchup_block("Bravo", *SWAP))
    assert parsed.pdf is not None
    arena = PdfCardLine(
        name="Parry Blade", count=1, column=SheetColumn.EQUIPMENT, page=1, line=99
    )
    pdf = parsed.pdf.model_copy(update={"lines": (*parsed.pdf.lines, arena)})
    more = PdfCardLine(
        name="Teklo Base Head", count=1, column=SheetColumn.EQUIPMENT, page=1, line=98
    )
    pdf = pdf.model_copy(update={"lines": (*pdf.lines, more)})
    read_pdf(monkeypatch, dataclasses.replace(parsed, pdf=pdf))
    app = new_deck_as_cc(paste(start(), "pdf"))
    assert by_key(app, "mi_offer_import").disabled
    app = pick_loadout(app)
    assert not by_key(app, "mi_offer_import").disabled


def test_edit_is_stale_when_the_deck_changed(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app = edit_new_deck(text_export())
    app = click_key(app, sink(app, "side"))
    deck_id = int(str(app.session_state[state.OPEN_DECK]))
    with get_session(get_engine(services.db_path())) as session:
        repo.set_loadout_choice(session, repo.get_deck(session, deck_id), {TALISHAR: 1})
        session.commit()
    app = click_key(app, "deck_edit_save")
    assert app.error
    app = click_key(app, "deck_edit_cancel")
    assert not edits(app)
    assert not has_key(app, "deck_edit_save")


def test_new_deck_failure_page(
    sample_app: None, text_export: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_args: object) -> None:
        msg = "the disk is full"
        raise SyncError(msg)

    monkeypatch.setattr(services, "confirm_sync", refuse)
    app = paste(start(), text_export())
    assert [t.value for t in app.title] == ["Can't create the deck"]
    assert [e.value for e in app.error] == ["the disk is full"]
    app = click(app, "Back to Import Deck")
    assert [t.value for t in app.title] == ["Import Deck"]


def test_pick_takes_a_second_item_of_the_group(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    app = open_deck(deck_id)
    app.sidebar.button[0].click().run()
    arena = "1x Talishar, the Lost Prince\n1x Parry Blade\n1x Arcane Lantern"
    app = click(paste(app, text_export(arena=arena)), "Confirm sync")
    app = wear(app, "Hands", "Parry Blade")
    app = wear(app, "Hands", "Arcane Lantern")
    assert worn(app, "Hands") == ["Arcane Lantern", "Parry Blade"]
    click_key(app, "cr_pick_save")
    assert stored_choice(deck_id) == Counter({PARRY: 1, LANTERN: 1})


def stored_choice(deck_id: int) -> Counter[CardKey] | None:
    """Return the deck's stored default-loadout choice."""
    with get_session(get_engine(services.db_path())) as session:
        return decode_choice(repo.get_deck(session, deck_id).default_loadout_choice)


CHOSEN_ARENA = "1x Talishar, the Lost Prince\n1x Parry Blade\n1x Arcane Lantern"


@pytest.mark.parametrize(
    ("arena", "expected"),
    [
        (CHOSEN_ARENA, {PARRY: 1, LANTERN: 1}),
        ("1x Talishar, the Lost Prince\n1x Arcane Lantern", {LANTERN: 1}),
    ],
)
def test_sync_confirm_saves_the_worn_set(
    sample_app: None,
    text_export: Callable[..., str],
    arena: str,
    expected: dict[CardKey, int],
) -> None:
    """The stored choice follows what the synced deck wears."""
    services.open_library()
    parsed = services.parse_inputs(text_export(arena=CHOSEN_ARENA), None)
    staged = services.stage_sync(parsed, NEW_DECK)
    deck_id = services.confirm_sync(staged, None, {PARRY: 1, LANTERN: 1}).deck_id
    app = open_deck(deck_id)
    app.sidebar.button[0].click().run()
    app = paste(app, text_export(name="Renamed", arena=arena))
    click(app, "Confirm sync")
    assert stored_choice(deck_id) == Counter(expected)


def test_edit_lists_and_drops_left_out_cards(
    sample_app: None,
    db: CardDatabase,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deck_id = saved_deck(text_export(arena=FIT_ARENA))
    fewer = CardDatabase({c.key: c for c in db if c.key != LANTERN}, version=db.version)
    monkeypatch.setattr(
        services,
        "library",
        lambda: services.Library(get_engine(services.db_path()), fewer),
    )
    app = open_deck(deck_id)
    assert any("will be dropped on save" in w.value for w in app.warning)
    app = click_key(app, "deck_edit_save")
    assert app.success[0].value == "Saved Test deck: a new version."
    assert not any("will be dropped" in w.value for w in app.warning)


def test_a_pending_change_drops_unsaved_edits(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export(arena=FIT_ARENA))
    app = open_deck(deck_id)
    app = click_key(app, sink(app, "side"))
    parsed = services.parse_inputs(text_export(arena=OVERFLOW_ARENA), None)
    services.confirm_sync(services.stage_sync(parsed, SyncTarget(deck_id)))
    app.run()
    assert not app.exception, app.exception
    assert not edits(app)
    assert not has_key(app, "deck_edit_save")
    assert has_key(app, "cr_pick_save")


def test_about_this_import_stays_after_the_matchup_import(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    read_pdf(monkeypatch, pdf_with(matchup_block("Bravo", *SWAP)))
    app = new_deck_as_cc(paste(start(), "pdf"))
    app = click(click(app, "Import matchups…"), "Import 1 matchup")
    assert "ai_dismiss" in {b.key for b in app.main.button}


# --- Class and tag matchups (#134) ----------------------------------------------


def test_new_target_matchup_dialog(
    sample_app: None, monkeypatch: pytest.MonkeyPatch, db: CardDatabase
) -> None:
    deck_id = sideboard_deck(db)
    services.add_opponent_tag(deck_id, "Wall", [BRAVO.name])
    app = click_key(open_deck(deck_id), "mlist_target")
    next(b for b in app.button if b.key == "tgt_create").click().run()
    assert "Pick a class, talent or tag." in [e.value for e in app.error]
    app.selectbox(key="tgt_target").set_value("@tag:Wall").run()
    assert any(c.value.startswith("Covers 1 hero: ") for c in app.caption)
    next(b for b in app.button if b.key == "tgt_create").click().run()
    assert not app.exception, app.exception
    assert [t.value for t in app.title] == ["Dori vs. Wall"]
    assert "Covers 1 hero" in [e.label for e in app.expander]
    assert "This matchup's rules (0)" in [s.value for s in app.subheader]
    assert 'General rules naming "Wall" (0 of 0)' in [s.value for s in app.subheader]
    app = click_key(app, "mu_delete")
    assert not any("goes back to" in m.value for m in app.markdown)
    app = click_key(open_deck(deck_id), "mlist_target")
    assert "Wall (tag)" not in app.selectbox(key="tgt_target").options
    assert "Covered (1)" in [e.label for e in app.expander]


def test_import_preselects_a_tag_target(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(
        open_deck(deck_id), monkeypatch, matchup_block("Aggro???", *SWAP)
    )
    (target,) = (s for s in app.selectbox if str(s.key).startswith("mi_target_"))
    assert str(target.value) == "Aggro (tag)"
    assert "Aggro (new tag)" in target.options
    assert not app.multiselect
    app = click(app, "Import 1 matchup")
    assert matchup_names(deck_id) == ["Aggro???"]
    view = services.tags_view(deck_id)
    assert view is not None
    assert "Aggro" in [t.tag for t in view.opponent.tags]


def test_import_target_switched_to_heroes(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(open_deck(deck_id), monkeypatch, matchup_block("Aggro", *SWAP))
    (use,) = (r for r in app.radio if str(r.key).startswith("mi_use_"))
    use.set_value(state.USE_HEROES).run()
    assert not app.exception, app.exception
    assert app.multiselect[0].value == []
    assert next(b for b in app.main.button if b.key == "mi_import").label == (
        "Import 0 matchups"
    )


def test_import_use_as_toggle_keeps_the_picks(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(open_deck(deck_id), monkeypatch, matchup_block("Aggro", *SWAP))
    (use,) = (r for r in app.radio if str(r.key).startswith("mi_use_"))
    use.set_value(state.USE_HEROES).run()
    app.multiselect[0].select(GRAVY).run()
    picked = app.multiselect[0].value
    for _ in range(2):
        (use,) = (r for r in app.radio if str(r.key).startswith("mi_use_"))
        use.set_value(state.USE_TARGET).run()
        (target,) = (s for s in app.selectbox if str(s.key).startswith("mi_target_"))
        assert str(target.value) == "Aggro (tag)"
        (use,) = (r for r in app.radio if str(r.key).startswith("mi_use_"))
        use.set_value(state.USE_HEROES).run()
        assert app.multiselect[0].value == picked


@pytest.mark.parametrize(
    "plan",
    [
        PlanKey(CardKey(BRAVO_NAME)),
        FIRST_BRAVO,
        PlanKey(CardKey(BRAVO_NAME), PlanKind.CUSTOM, "Grind"),
        PlanKey(CardKey("@class:guardian")),
        PlanKey(CardKey("@tag:Wall")),
    ],
    ids=str,
)
def test_save_new_rule_of_a_matchup_deleted_elsewhere(
    clean_app: None, clean_db: CardDatabase, plan: PlanKey
) -> None:
    """Nothing is saved, no toast, back to the deck (#110)."""
    deck_id = saved_clean_deck(clean_db)
    if plan.hero.name == "@tag:Wall":
        services.add_opponent_tag(deck_id, "Wall", [BRAVO_NAME])
    if plan.hero.name.startswith("@"):
        services.create_target(deck_id, plan.hero.name)
    else:
        services.create_matchup(deck_id, plan.hero.name)
    if plan.kind is not PlanKind.PLAIN:
        services.create_variant(deck_id, plan, [])
    app = click_key(open_deck(deck_id), f"mlist_open_{plan}")
    app = add_rule_action(click_key(app, "mu_rule_new"), "add_cut")
    card = rule_select(app, "_card")
    card.set_value(next(o for o in card.options if FILLERS[0].name in o)).run()
    services.delete_matchup(deck_id, plan)
    press(app, "Save rule")
    assert not app.exception, app.exception
    assert "Saved the rule" not in [t.value for t in app.toast]
    assert state.RULE_EDITOR not in app.session_state
    assert state.OPEN_MATCHUP not in app.session_state
    with get_session(get_engine(services.db_path())) as session:
        assert plans.list_rules(session, repo.get_deck(session, deck_id)) == ()


def test_pending_review_disables_the_editor(sample_app: None, db: CardDatabase) -> None:
    services.open_library()
    with get_session(get_engine(services.db_path())) as session:
        deck_id = three_plans(session, db)
        submit_moved(session, db, deck_id)
    app = open_deck(deck_id)
    assert any("Apply or discard it before editing" in i.value for i in app.info)
    editors = [
        b for b in app.main.button if (b.key or "").startswith(("eq__", "split_"))
    ]
    assert editors
    assert all(b.disabled for b in editors)
    assert not has_key(app, "deck_edit_save")


def test_a_refused_save_error_goes_with_the_undone_edit(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app = edit_new_deck(text_export())
    app = click_key(app, sink(app, "side"))
    deck_id = int(str(app.session_state[state.OPEN_DECK]))
    with get_session(get_engine(services.db_path())) as session:
        repo.set_loadout_choice(session, repo.get_deck(session, deck_id), {TALISHAR: 1})
        session.commit()
    shown = len(app.error)  # deck checks
    app = click_key(app, "deck_edit_save")
    assert len(app.error) == shown + 1
    app = click_key(app, sink(app, "main"))
    assert not has_key(app, "deck_edit_save")
    assert len(app.error) == shown


def test_a_matchup_pdf_in_deck_settings_drops_the_edit(
    sample_app: None,
    db: CardDatabase,
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    app = open_deck(sideboard_deck(db))
    app = click_key(app, sink(app, "side"))
    assert edits(app)
    drop_in_settings(monkeypatch, pdf_with(matchup_block("Bravo", *SWAP)))
    app.run()
    assert not app.exception, app.exception
    assert app.session_state[state.PAGE] == state.Page.MATCHUP_IMPORT
    assert not edits(app)
