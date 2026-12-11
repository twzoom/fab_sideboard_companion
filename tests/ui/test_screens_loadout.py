"""``AppTest`` tests of the Default loadout section."""

from typing import TYPE_CHECKING

from fab_sideboard_companion import services
from fab_sideboard_companion.changes.sync_target import NEW_DECK
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import PdfSplitMode, Pitch
from fab_sideboard_companion.domain.icons import ICONS
from fab_sideboard_companion.services.views import deck_views
from fab_sideboard_companion.services.views.models import ItemChip
from fab_sideboard_companion.ui import state
from fab_sideboard_companion.ui.screens import loadout
from tests.ui.app_helpers import (
    FIT_ARENA,
    LANTERN,
    PARRY,
    _slot,
    by_key,
    click,
    click_key,
    edit_new_deck,
    has_key,
    open_deck,
    sink,
    subheaders,
    wear,
    worn,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from streamlit.testing.v1 import AppTest


def test_leave_empty_hands_enables_save(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    """Owner decision: a group can be left empty (here: no weapon at all)."""
    arena = "1x Talishar, the Lost Prince\n1x Parry Blade\n1x Teklo Base Head"
    app = edit_new_deck(text_export(arena=arena))
    app = click(app, "Leave empty")
    app = click_key(app, "deck_edit_save")
    assert app.success[0].value.startswith("Saved Test deck")
    assert worn(app, "Hands") == []
    assert not has_key(app, "deck_edit_save")


# --- The Default loadout section ------------------------------------------------------


def chips(app: AppTest, group: str) -> list[str]:
    """Return the item names of the slot row ``group``, as drawn."""
    return [name for name, _ in _slot(app, group)]


def lantern_in_sideboard(text: str) -> AppTest:
    """Save a deck with the Arcane Lantern in the sideboard and open it."""
    services.open_library()
    staged = services.stage_sync(services.importing.parse_inputs(text, None), NEW_DECK)
    moved = deck_views.with_side(
        staged.decklist, services.core.library().cards, 1, {LANTERN: 1}
    )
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
    assert deck_views.NOTHING_EQUIPPED in [e.value for e in app.error]
    app = wear(app, "Hands", "Talishar, the Lost Prince")
    assert deck_views.NOTHING_EQUIPPED not in [e.value for e in app.error]
    assert not has_key(app, "deck_edit_save")  # back to the saved loadout


def test_deck_page_order_and_sideboard_equipment(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    services.open_library()
    parsed = services.importing.parse_inputs(
        text_export(arena="1x Talishar, the Lost Prince\n1x Parry Blade"), None
    )
    staged = services.stage_sync(parsed, NEW_DECK)
    edited = deck_views.with_side(
        staged.decklist, services.core.library().cards, 1, {PARRY: 1}
    )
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
    assert deck_views.NOTHING_EQUIPPED in [e.value for e in app.error]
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


def test_icon_css_covers_icons() -> None:
    css = loadout.icon_css()
    for name in ICONS:
        assert f"__i_{name}__" in css
    assert "<path" not in css  # the SVG is percent-encoded into the url


def test_icon_css_keeps_locked_worn_items_recognizable() -> None:
    assert 'button[kind="primary"]:disabled' in loadout.icon_css()
