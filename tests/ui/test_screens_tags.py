"""``AppTest`` tests of the Tags tab."""

from typing import TYPE_CHECKING

from fab_sideboard_companion import services
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.rules import GENERAL, Condition, Rule
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.db import get_engine, get_session
from fab_sideboard_companion.ui import state
from tests.factories import put
from tests.ui.app_helpers import (
    GRAVY_NAME,
    SINK_RED,
    STEELBLADE,
    add_opp_tag,
    by_key,
    click,
    click_key,
    open_deck,
    saved_deck,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest
    from streamlit.testing.v1 import AppTest


# --- Tags tab -----------------------------------------------------------------------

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
        lines=(put(SINK_RED),),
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


# --- Built-in turn tags --------------------------------------------------------------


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
