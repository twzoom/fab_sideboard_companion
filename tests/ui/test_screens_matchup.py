"""``AppTest`` tests of the matchup page: settings, flags and rules."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import PlanKind, TurnOrder
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.rules import Side
from fab_sideboard_companion.domain.targets import name_target
from fab_sideboard_companion.services.views import matchup_views, rule_views
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.db import get_engine, get_session
from fab_sideboard_companion.ui import markup, state
from fab_sideboard_companion.ui.screens import matchup as matchup_screen
from tests.factories import FILLERS, SIDE_FILLERS
from tests.ui.app_helpers import (
    BRAVO_NAME,
    add_rule_line,
    by_key,
    click_dialog,
    click_key,
    draft_rule,
    markdown_values,
    matchup_with_swap,
    open_deck,
    open_page,
    page_view,
    pitch_swap,
    pk,
    press,
    rule_name,
    rule_select,
    saved_clean_deck,
    saved_deck,
    swap_draft,
    use_cards,
)

if TYPE_CHECKING:
    from collections.abc import Callable


# --- Matchup page: settings, result, flags, delete ------------------------------------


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


# --- Matchup page: rules section --------------------------------------------------------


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
    """Save a named swap rule of Bravo; return its id."""
    draft = swap_draft(outs, ins)
    draft = rule_views.RuleDraft(name=name, lines=draft.lines, next_uid=draft.next_uid)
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
    """Switching a rule deleted elsewhere: its row goes, no traceback."""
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
    app = add_rule_line(app, Side.REMOVE)
    app = add_rule_line(app, Side.ADD)
    rule_select(app, "_card_remove").set_value(FILLERS[0]).run()
    rule_select(app, "_card_add").set_value(SIDE_FILLERS[1]).run()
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


# --- Turn order labels ---------------------------------------------------------------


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


def test_matchup_without_a_hero_opens(clean_app: None, clean_db: CardDatabase) -> None:
    """An imported matchup with an unclear name lists and opens like any other."""
    deck_id = saved_clean_deck(clean_db)
    key = CardKey(name_target("Fatigue: slow").name)
    with get_session(get_engine(services.db_path())) as session:
        deck = repo.get_deck(session, deck_id)
        plans.create_matchup(
            session, deck, Matchup(hero=key, fabrary_name="Fatigue: slow")
        )
        session.commit()
    app = open_deck(deck_id)
    app = click_key(app, f"mlist_open_{PlanKey(key)}")
    assert not app.exception, app.exception
    texts = [
        *markdown_values(app),
        *(t.value for t in app.title),
        *(h.value for h in app.header),
        *(s.value for s in app.subheader),
    ]
    assert any("Fatigue: slow" in text for text in texts), texts


def test_impact_md_escapes_plan_names() -> None:
    plan = PlanKey(CardKey(BRAVO_NAME), PlanKind.CUSTOM, "fast_one")
    impact = services.DeleteImpact((), 0, (plan,))
    assert "(on in: fast\\_one)" in matchup_screen.impact_md(impact)
