"""``AppTest`` tests of the split editor."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.services.views.models import WornState
from fab_sideboard_companion.ui import state
from tests.ui.app_helpers import (
    SINK_RED,
    TALISHAR,
    by_key,
    click,
    click_key,
    edit_new_deck,
    edits,
    sink,
)

if TYPE_CHECKING:
    from collections.abc import Callable


# --- Split editor --------------------------------------------------------------------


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
