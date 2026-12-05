"""``AppTest`` tests of the Rules tab."""

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.store import plans, repo, resolution
from fab_sideboard_companion.store.db import get_engine, get_session
from fab_sideboard_companion.ui import rule_views, services, state
from tests.ui.app_helpers import (
    BLOOD_YELLOW,
    GRAVY_NAME,
    SINK_RED,
    add_opp_tag,
    add_rule_action,
    by_key,
    click_dialog,
    click_key,
    draft_rule,
    open_deck,
    press,
    rule_name,
    rule_select,
    saved_deck,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest
    from streamlit.testing.v1 import AppTest
    from streamlit.testing.v1.element_tree import Multiselect


# --- Rules tab (#19) ----------------------------------------------------------------


def rule_multi(app: AppTest, suffix: str) -> Multiselect:
    """Return the editor's one multiselect whose key ends in ``suffix``."""
    found = [
        w
        for w in app.multiselect
        if w.key and w.key.startswith("redit_") and w.key.endswith(suffix)
    ]
    assert len(found) == 1, (suffix, [w.key for w in app.multiselect])
    return found[0]


def open_editor(deck_id: int, rule_id: str | None = None) -> AppTest:
    """Open the deck and the rule editor ("New rule" or Edit of ``rule_id``)."""
    app = open_deck(deck_id)
    return click_key(app, "rule_new" if rule_id is None else f"rule_edit_{rule_id}")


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
            services.core.library().cards,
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
