"""``AppTest`` tests of the deck page."""

import time
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.domain.enums import PdfSplitMode, PitchDisplay, TurnOrder
from fab_sideboard_companion.domain.flags import Flag, FlagLevel
from fab_sideboard_companion.store import repo
from fab_sideboard_companion.ui import state
from tests.ui.app_helpers import (
    click,
    click_dialog,
    click_key,
    edit_new_deck,
    edits,
    fork_page,
    has_key,
    open_deck,
    paste,
    saved_deck,
    sink,
    start,
    start_fork,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from streamlit.testing.v1 import AppTest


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
    monkeypatch.setattr(services.decks, "deck_flags", lambda *_args: ())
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
    monkeypatch.setattr(services.decks, "deck_flags", lambda *_args: (flag,))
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
    """Changing a Deck setting after another tab deleted the deck: no crash."""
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


# --- About this import and Deck settings ---------------------------------------------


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


def test_picked_loadout_shows_in_message_and_notes(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    """An import that picks the default loadout says so twice."""
    overflow = "1x Talishar, the Lost Prince\n1x Parry Blade"
    app = paste(start(), text_export(arena=overflow))
    (message,) = [s.value for s in app.success]
    assert "Parry Blade" in message
    notes = app.session_state[state.IMPORT_NOTES]
    assert any("Parry Blade" in w for w in notes.warnings)


def test_about_this_import_goes_with_another_deck(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    other = saved_deck(text_export(name="Other").split("\nSee the full")[0])
    app = start_fork(fork_page(text_export), None)
    assert state.IMPORT_NOTES in app.session_state
    app.sidebar.radio(key=state.DECK_RADIO).set_value(other).run()
    assert state.IMPORT_NOTES not in app.session_state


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
