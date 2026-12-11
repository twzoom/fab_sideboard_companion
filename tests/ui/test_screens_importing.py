"""``AppTest`` tests of the Import Deck page, from import to delete."""

import time
from typing import TYPE_CHECKING

import pytest
import streamlit as st

from fab_sideboard_companion import services
from fab_sideboard_companion.domain.enums import PdfSplitMode, PitchDisplay
from fab_sideboard_companion.importers import InputKind
from fab_sideboard_companion.services.import_box import ImportItem
from fab_sideboard_companion.store import repo
from fab_sideboard_companion.store.db import get_engine, get_session, resolve_db_path
from fab_sideboard_companion.ui import state
from fab_sideboard_companion.ui.markup import label, line_label
from fab_sideboard_companion.ui.screens import drop_box
from tests.ui.app_helpers import (
    FABRARY,
    click,
    click_key,
    dropped_pdf,
    fill_box,
    has_key,
    import_page,
    paste,
    paste_text,
    pasted,
    pick_loadout,
    saved_deck,
    start,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from streamlit.testing.v1 import AppTest

    from fab_sideboard_companion.cards.database import CardDatabase


def read_text(app: AppTest, name: str) -> AppTest:
    """Paste a fixture card list txt into the Import Deck box and import it."""
    return paste_text(app, (FABRARY / name).read_text(encoding="utf-8"))


# --- Import, sync, delete (pinned card data) ----------------------------------------


@pytest.mark.slow
def test_text_import_picks_the_loadout_resync_and_delete(
    pinned_card_db: CardDatabase,
) -> None:
    app = read_text(start(), "cindra_overflow.txt")
    # A new deck is created at once; the import picks its loadout (owner decision).
    (created,) = [s.value for s in app.success]
    assert created.startswith(
        "Created Finalizing Deck. The default loadout was picked for you, by name: "
    )
    assert [t.value for t in app.title] == ["Finalizing Deck"]
    assert [(m.label, m.value) for m in app.metric] == [
        ("Decklist", "80"),
        ("Main Cards", "80"),
        ("Sideboard Cards", "0"),
    ]
    assert "Default loadout" in [s.value for s in app.subheader]
    assert not has_key(app, "deck_edit_save")  # nothing changed, nothing to pick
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
    app = fill_box(start(), pasted(text), dropped_pdf("Test Deck deck list.pdf", data))
    app = click(app, "Import")
    (created,) = (s.value for s in app.success)
    assert created.startswith("Created Test Deck.")
    assert any(
        "Split: inferred from Fabrary's matchups" in m.value for m in app.markdown
    )
    # Zyggy's main-deck equipment overflows the head and the hands: answer.
    app = pick_loadout(app)
    metrics = {m.label: int(m.value) for m in app.metric}
    assert metrics["Sideboard Cards"] > 0
    assert metrics["Main Cards"] + metrics["Sideboard Cards"] == metrics["Decklist"]


def create_cindra() -> AppTest:
    """Start the app and create the Cindra deck from its txt; the import picks its loadout."""
    app = read_text(start(), "cindra_overflow.txt")
    assert app.success[0].value.startswith(
        "Created Finalizing Deck. The default loadout was picked for you, by name: "
    )
    return app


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
    monkeypatch.setattr(services.core, "_card_database", lambda _version: pdf_card_db)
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


# --- The Import Deck box -------------------------------------------------------------


def drive_box(monkeypatch: pytest.MonkeyPatch, *sent: object) -> None:
    """Replace the drop box: each click on "Send" delivers the next payload."""
    payloads = iter(sent)

    def mount(*, filled: bool, on_added: Callable[[], None]) -> None:
        st.button("Send", key="fake_box", on_click=on_added, help=str(filled))

    monkeypatch.setattr(drop_box, "mount", mount)
    monkeypatch.setattr(drop_box, "added", lambda: next(payloads))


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


def test_import_button_is_disabled_on_the_import_page(sample_app: None) -> None:
    app = start()  # no deck saved: the home page is the Import Deck page
    assert app.sidebar.button[0].label == "Import Deck"
    assert app.sidebar.button[0].disabled
    app.session_state[state.PAGE] = state.Page.IMPORT
    assert app.run().sidebar.button[0].disabled


@pytest.mark.slow
def test_import_button_is_enabled_elsewhere(pinned_card_db: CardDatabase) -> None:
    app = read_text(start(), "cindra_overflow.txt")  # a deck page
    assert not app.sidebar.button[0].disabled
    app = app.sidebar.button[0].click().run()  # opens the import page
    assert app.sidebar.button[0].disabled
    app.session_state[state.PAGE] = state.Page.HOME
    assert not app.run().sidebar.button[0].disabled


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
    for leave in ("Cancel", "open", "confirm"):
        app = fill_box(import_page(), pasted(unlinked))
        if leave == "Cancel":
            app = click(app, "Cancel")
        elif leave == "open":
            app.sidebar.radio(key=state.DECK_RADIO).set_value(deck_id).run()
        else:
            app = click(app, "Import")
            app.main.radio[0].set_value("Create a new deck").run()
            app = click(app, "Continue")
        assert state.IMPORT_ITEMS not in app.session_state, leave
