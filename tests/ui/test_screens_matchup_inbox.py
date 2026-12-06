"""``AppTest`` tests of the Fabrary matchups that import by themselves."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import PdfSplitMode
from fab_sideboard_companion.ui import services, state
from tests.ui.app_helpers import (
    ANOTHOS,
    BALL_BREAKER,
    BRAVO,
    GRAVY,
    SWAP,
    by_key,
    click,
    click_key,
    heroes_of,
    inbox_screen,
    matchup_names,
    new_deck_as_cc,
    open_deck,
    paste,
    pdf_with,
    read_pdf,
    receive_matchups,
    saved_deck,
    sideboard_deck,
    start,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest
    from streamlit.testing.v1 import AppTest

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup


def heading(app: AppTest) -> list[str]:
    """Return the "Needs your input" heading, if drawn."""
    return [m.value for m in app.markdown if m.value.startswith("**Needs your input")]


def enabled(app: AppTest, key: str) -> bool:
    return not by_key(app, key).disabled


def on_matchups(app: AppTest) -> AppTest:
    app.session_state[state.DECK_TABS] = "Matchups"
    return app.run()


def test_new_deck_imports_clear_matchups_and_lists_the_rest(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    read_pdf(
        monkeypatch,
        pdf_with(matchup_block("Bravo", *SWAP), matchup_block("Wide", *SWAP)),
    )
    app = new_deck_as_cc(paste(start(), "pdf"))
    (message,) = (s.value for s in app.success)
    assert "Fabrary matchups: 1 imported, 0 skipped, 1 need your input" in message
    deck_id = int(app.session_state[state.OPEN_DECK])
    assert matchup_names(deck_id) == ["Bravo"]
    assert heading(on_matchups(app)) == ["**Needs your input (1)**"]


def test_no_section_without_waiting_matchups(
    sample_app: None, db: CardDatabase, matchup_block: Callable[..., FabraryMatchup]
) -> None:
    deck_id = sideboard_deck(db)
    receive_matchups(deck_id, matchup_block("Bravo", *SWAP))
    assert heading(on_matchups(open_deck(deck_id))) == []


def test_keep_mode_sync_imports_nothing(
    sample_app: None,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = saved_deck(text_export())
    app = open_deck(deck_id)
    read_pdf(monkeypatch, pdf_with(matchup_block("Bravo", *SWAP)))
    app.sidebar.button[0].click().run()
    app = click(click(paste(app, "pdf"), "Continue"), "Confirm sync")
    assert matchup_names(deck_id) == []


def test_infer_mode_sync_imports_missing_matchups(
    sample_app: None,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = saved_deck(text_export())
    services.set_pdf_split_mode(deck_id, PdfSplitMode.INFER)
    app = open_deck(deck_id)
    read_pdf(monkeypatch, pdf_with(matchup_block("Bravo", *SWAP)))
    app.sidebar.button[0].click().run()
    app = click(click(paste(app, "pdf"), "Continue"), "Confirm sync")
    assert matchup_names(deck_id) == ["Bravo"]


def test_hero_pick_and_create(
    sample_app: None, db: CardDatabase, matchup_block: Callable[..., FabraryMatchup]
) -> None:
    deck_id = sideboard_deck(db)
    app = inbox_screen(deck_id, matchup_block("Wide", *SWAP))
    assert heading(app) == ["**Needs your input (1)**"]
    heroes = heroes_of(app, "Wide")
    assert heroes.value == []
    assert not enabled(app, "mi_create_Wide")
    heroes.select(GRAVY).run()
    app = click_key(app, "mi_create_Wide")
    assert matchup_names(deck_id) == ["Wide"]
    assert heading(app) == []
    assert any(
        "Created 1 matchup from Fabrary matchup Wide" in i.value for i in app.info
    )


def test_skip_never_comes_back(
    sample_app: None, db: CardDatabase, matchup_block: Callable[..., FabraryMatchup]
) -> None:
    deck_id = sideboard_deck(db)
    app = click_key(inbox_screen(deck_id, matchup_block("Wide", *SWAP)), "mi_skip_Wide")
    assert heading(app) == []
    assert matchup_names(deck_id) == []
    receive_matchups(deck_id, matchup_block("Wide", *SWAP))
    assert heading(on_matchups(open_deck(deck_id))) == []


def test_entries_survive_a_restart(
    sample_app: None, db: CardDatabase, matchup_block: Callable[..., FabraryMatchup]
) -> None:
    deck_id = sideboard_deck(db)
    inbox_screen(deck_id, matchup_block("Wide", *SWAP))
    assert heading(on_matchups(open_deck(deck_id))) == ["**Needs your input (1)**"]


def test_listed_heroes_are_preselected_and_left_out_ones_named(
    sample_app: None, db: CardDatabase, matchup_block: Callable[..., FabraryMatchup]
) -> None:
    app = inbox_screen(
        sideboard_deck(db),
        matchup_block("Bravo", *SWAP),
        matchup_block("Bravo and Gravy", *SWAP),
    )
    assert heroes_of(app, "Bravo and Gravy").value == [GRAVY]
    assert any(
        i.value.startswith("Left out of the heroes this name lists") for i in app.info
    )


def test_a_taken_plan_disables_create(
    sample_app: None, db: CardDatabase, matchup_block: Callable[..., FabraryMatchup]
) -> None:
    deck_id = sideboard_deck(db)
    app = inbox_screen(
        deck_id, matchup_block("Wide", *SWAP), matchup_block("Fast", *SWAP)
    )
    for name in ("Wide", "Fast"):
        heroes_of(app, name).select(GRAVY)
    app.run()
    assert enabled(app, "mi_create_Wide")
    assert enabled(app, "mi_create_Fast")
    app = click_key(app, "mi_create_Wide")
    assert not enabled(app, "mi_create_Fast")
    assert any("already exists" in w.value for w in app.warning)


def test_equipment_pick(
    sample_app: None, db: CardDatabase, matchup_block: Callable[..., FabraryMatchup]
) -> None:
    deck_id = sideboard_deck(db)
    app = inbox_screen(
        deck_id, matchup_block("Bravo", (+1, ANOTHOS), (+1, BALL_BREAKER))
    )
    assert heroes_of(app, "Bravo").value == [BRAVO]
    assert not enabled(app, "mi_create_Bravo")
    pick = next(
        b
        for b in app.main.button
        if b.key and b.key.startswith("mi_pick_Bravo_") and b.label == "Ball Breaker"
    )
    pick.click().run()
    assert not app.exception, app.exception
    click_key(app, "mi_create_Bravo")
    assert matchup_names(deck_id) == ["Bravo"]


def test_unreadable_entry_offers_skip_only(
    sample_app: None, db: CardDatabase, matchup_block: Callable[..., FabraryMatchup]
) -> None:
    deck_id = sideboard_deck(db)
    broken = matchup_block("Odd", (+1, CardKey("Not In This Deck")))
    app = inbox_screen(deck_id, broken)
    assert any("This matchup can't be read" in w.value for w in app.warning)
    assert not [b for b in app.main.button if b.key == "mi_create_Odd"]
    app = click_key(app, "mi_skip_Odd")
    assert heading(app) == []


def test_an_entry_with_a_taken_plan_can_still_be_skipped(
    sample_app: None, db: CardDatabase, matchup_block: Callable[..., FabraryMatchup]
) -> None:
    deck_id = sideboard_deck(db)
    app = inbox_screen(
        deck_id,
        matchup_block("Bravo", *SWAP),
        matchup_block("Bravo, Star of the Show", *SWAP),
    )
    heroes_of(app, "Bravo, Star of the Show").select(BRAVO).run()
    app = click_key(app, "mi_create_Bravo")
    assert not enabled(app, "mi_create_Bravo, Star of the Show")
    app = click_key(app, "mi_skip_Bravo, Star of the Show")
    assert heading(app) == []
