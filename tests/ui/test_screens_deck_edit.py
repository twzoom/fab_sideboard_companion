"""``AppTest`` tests of deck page edits and open loadout picks."""

import dataclasses
from collections import Counter
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes.sync_stage import SyncError
from fab_sideboard_companion.changes.sync_target import NEW_DECK, SyncTarget
from fab_sideboard_companion.importers.fabrary.pdf import PdfCardLine, SheetColumn
from fab_sideboard_companion.store import repo
from fab_sideboard_companion.store.db import get_engine, get_session
from fab_sideboard_companion.store.models import decode_choice
from fab_sideboard_companion.ui import state
from tests.services.services_helpers import SWAP, hold_matchups, matchup_names, pdf_with
from tests.ui.app_helpers import (
    FIT_ARENA,
    LANTERN,
    PARRY,
    TALISHAR,
    by_key,
    click,
    click_key,
    edit_new_deck,
    edits,
    has_key,
    new_deck_as_cc,
    open_deck,
    paste,
    read_pdf,
    saved_deck,
    sink,
    start,
    wear,
    worn,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from streamlit.testing.v1 import AppTest

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup


# --- Deck page edits and open loadout picks -----------------------------------------

OVERFLOW_ARENA = "1x Talishar, the Lost Prince\n1x Parry Blade\n1x Teklo Base Head"


def sync_open(deck_id: int, text: str) -> None:
    """Sync ``text`` into the deck without exports: an open pick is held back.

    An import with exports would pick the loadout itself (owner decision).
    """
    parsed = services.importing.parse_inputs(text, None)
    assert services.confirm_sync(
        services.stage_sync(parsed, SyncTarget(deck_id))
    ).pending


def pending_pick_app(text_export: Callable[..., str]) -> tuple[AppTest, int]:
    """Hold a sync that leaves the hands open for a saved deck; open the deck."""
    deck_id = saved_deck(text_export(arena=FIT_ARENA))
    sync_open(deck_id, text_export(arena=OVERFLOW_ARENA))
    return open_deck(deck_id), deck_id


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
    keys = [b.key or "" for b in app.main.button]
    last_editor = max(i for i, k in enumerate(keys) if k.startswith(("eq__", "split_")))
    assert keys.index("cr_pick_save") > last_editor
    assert keys.index("cr_pick_discard") > last_editor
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


def test_import_picks_the_loadout_and_imports_the_matchups(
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
    deck_id = int(str(app.session_state[state.OPEN_DECK]))
    assert matchup_names(deck_id) == ["Bravo"]
    assert any("The default loadout was picked for you" in s.value for s in app.success)
    assert services.deck_view(deck_id).loadout_pick is None


def test_save_bar_is_below_every_editor_control(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app = edit_new_deck(text_export())
    app = click_key(app, sink(app, "side"))
    keys = [b.key or "" for b in app.main.button]
    editor = [i for i, key in enumerate(keys) if key.startswith(("eq__", "split_"))]
    # Drawn after the editor: nothing sits under it to shift when it appears.
    assert editor
    assert keys.index("deck_edit_save") > max(editor)
    assert keys.index("deck_edit_cancel") > max(editor)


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
    def refuse(*_args: object, **_kwargs: object) -> None:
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
    arena = "1x Talishar, the Lost Prince\n1x Parry Blade\n1x Arcane Lantern"
    sync_open(deck_id, text_export(arena=arena))
    app = open_deck(deck_id)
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
    parsed = services.importing.parse_inputs(text_export(arena=CHOSEN_ARENA), None)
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
        services.core,
        "library",
        lambda: services.core.Library(get_engine(services.db_path()), fewer),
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
    parsed = services.importing.parse_inputs(text_export(arena=OVERFLOW_ARENA), None)
    services.confirm_sync(services.stage_sync(parsed, SyncTarget(deck_id)))
    app.run()
    assert not app.exception, app.exception
    assert not edits(app)
    assert not has_key(app, "deck_edit_save")
    assert has_key(app, "cr_pick_save")


def test_about_this_import_tells_what_the_matchup_import_did(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    read_pdf(monkeypatch, pdf_with(matchup_block("Bravo", *SWAP)))
    app = new_deck_as_cc(paste(start(), "pdf"))
    assert "ai_dismiss" in {b.key for b in app.main.button}
    assert any(m.value.startswith("Fabrary matchups: 1 imported") for m in app.markdown)


def test_matchups_held_for_a_pending_pick_import_when_it_is_saved(
    sample_app: None,
    text_export: Callable[..., str],
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    app, deck_id = pending_pick_app(text_export)
    hold_matchups(deck_id, matchup_block("Bravo", *SWAP))
    assert matchup_names(deck_id) == []
    app = wear(app, "Hands", "Parry Blade")
    app = click_key(app, "cr_pick_save")
    assert matchup_names(deck_id) == ["Bravo"]
    assert any("imported" in s.value for s in app.success)
