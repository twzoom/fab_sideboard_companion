"""``AppTest`` tests of class and tag matchups."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import PlanKind
from fab_sideboard_companion.domain.matchup import PlanKey
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.db import get_engine, get_session
from fab_sideboard_companion.ui import services, state
from tests.changes.review_helpers import submit_moved, three_plans
from tests.factories import FILLERS
from tests.ui.app_helpers import (
    BRAVO,
    BRAVO_NAME,
    FIRST_BRAVO,
    GRAVY,
    SWAP,
    TALISHAR,
    add_rule_action,
    click,
    click_key,
    drop_in_settings,
    edit_new_deck,
    edits,
    has_key,
    import_screen,
    matchup_names,
    open_deck,
    pdf_with,
    press,
    rule_select,
    saved_clean_deck,
    sideboard_deck,
    sink,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup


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
