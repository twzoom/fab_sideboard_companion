"""``AppTest`` tests of the matchup import."""

import dataclasses
from typing import TYPE_CHECKING

from fab_sideboard_companion.changes.matchup_import import (
    MatchupImportError,
    StaleMatchupImportError,
)
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.ui import services, state
from fab_sideboard_companion.ui.models import DroppedFile
from fab_sideboard_companion.ui.screens import deck as deck_screen
from tests.ui.app_helpers import (
    ANOTHOS,
    BALL_BREAKER,
    BRAVO,
    GRAVY,
    SWAP,
    click,
    drop_in_settings,
    import_screen,
    matchup_names,
    new_deck_as_cc,
    open_deck,
    paste,
    pdf_with,
    read_pdf,
    saved_deck,
    sideboard_deck,
    start,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import NoReturn

    import pytest
    from streamlit.testing.v1 import AppTest

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup


# --- Matchup import (#18) ------------------------------------------------------------


def offer_buttons(app: AppTest) -> list[str]:
    """Return the labels of the offer's Import button, if shown."""
    return [b.label for b in app.main.button if b.key == "mi_offer_import"]


def test_offer_after_first_import(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    read_pdf(monkeypatch, pdf_with(matchup_block("Bravo", *SWAP)))
    app = new_deck_as_cc(paste(start(), "pdf"))
    assert offer_buttons(app) == ["Import matchups…"]
    assert any("Import the PDF's 1 Fabrary matchups?" in m.value for m in app.markdown)
    app = click(app, "Not now")
    assert offer_buttons(app) == []


def test_no_offer_without_matchups(
    sample_app: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    read_pdf(monkeypatch, pdf_with())
    app = new_deck_as_cc(paste(start(), "pdf"))
    assert offer_buttons(app) == []


def test_no_offer_on_a_sync(
    sample_app: None,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    app = open_deck(saved_deck(text_export()))
    read_pdf(monkeypatch, pdf_with(matchup_block("Bravo", *SWAP)))
    app.sidebar.button[0].click().run()
    app = click(paste(app, "pdf"), "Continue")
    app = click(app, "Confirm sync")
    assert offer_buttons(app) == []


def test_offer_goes_when_a_new_import_starts(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    read_pdf(monkeypatch, pdf_with(matchup_block("Bravo", *SWAP)))
    app = new_deck_as_cc(paste(start(), "pdf"))
    assert state.MATCHUP_OFFER in app.session_state
    app.sidebar.button[0].click().run()
    assert state.MATCHUP_OFFER not in app.session_state


def test_offer_opens_the_import_screen(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    read_pdf(monkeypatch, pdf_with(matchup_block("Bravo", *SWAP)))
    app = new_deck_as_cc(paste(start(), "pdf"))
    app = click(app, "Import matchups…")
    assert next(t.value for t in app.title).startswith("Import Fabrary matchups")


def test_matchup_import_from_settings(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = open_deck(deck_id)
    assert any(
        "Only heroes without a matchup are filled" in c.value for c in app.caption
    )
    app = import_screen(app, monkeypatch, matchup_block("Bravo", *SWAP))
    assert app.caption[0].value == "1 Fabrary matchup: 1 ready"
    assert len(app.dataframe) == 1
    app = click(app, "Import 1 matchup")
    assert matchup_names(deck_id) == ["Bravo"]
    assert [t.value for t in app.title] == ["Dori"]
    assert any(i.value.startswith("Imported 1 matchup from Fabrary.") for i in app.info)
    app.run()
    assert not any(i.value.startswith("Imported 1 matchup") for i in app.info)


def test_non_pdf_drop_is_refused(
    sample_app: None, monkeypatch: pytest.MonkeyPatch, db: CardDatabase
) -> None:
    deck_id = sideboard_deck(db)
    files = [DroppedFile("deck.txt", 10, b"1x Sink Below")]
    monkeypatch.setattr(
        deck_screen, "settings_dropped", lambda: files.pop() if files else None
    )
    app = open_deck(deck_id)
    assert any("Drop the decklist registration pdf" in e.value for e in app.error)


def test_matchup_pdf_of_another_hero_is_an_error(
    sample_app: None, monkeypatch: pytest.MonkeyPatch, db: CardDatabase
) -> None:
    deck_id = sideboard_deck(db)
    other = CardKey("Kayo, Armed and Dangerous")
    drop_in_settings(monkeypatch, dataclasses.replace(pdf_with(), hero_key=other))
    app = open_deck(deck_id)
    assert any("can't be imported" in e.value for e in app.error)


def test_hero_pick_and_import(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(
        open_deck(deck_id),
        monkeypatch,
        matchup_block("Bravo", *SWAP),
        matchup_block("Wide", *SWAP),
    )
    assert (
        app.caption[0].value == "2 Fabrary matchups: 1 ready · 1 need a hero or target"
    )
    (heroes,) = app.multiselect
    assert heroes.value == []
    heroes.select(GRAVY).run()
    assert not app.exception, app.exception
    app = click(app, "Import 2 matchups")
    assert matchup_names(deck_id) == ["Bravo", "Wide"]


def test_listed_heroes_are_preselected_and_left_out_ones_named(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    app = import_screen(
        open_deck(sideboard_deck(db)),
        monkeypatch,
        matchup_block("Bravo", *SWAP),
        matchup_block("Bravo and Gravy", *SWAP),
    )
    (heroes,) = app.multiselect
    assert heroes.value == [GRAVY]
    (note,) = (i.value for i in app.info)
    assert note.startswith("Left out of the heroes this name lists")
    assert "filled by the name" in note


def test_empty_hero_pick_skips_the_name(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(
        open_deck(deck_id),
        monkeypatch,
        matchup_block("Bravo", *SWAP),
        matchup_block("Wide", *SWAP),
    )
    app = click(app, "Import 1 matchup")
    assert matchup_names(deck_id) == ["Bravo"]
    assert any("Skipped: Wide." in i.value for i in app.info)


def test_hero_picked_twice_blocks_import(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(
        open_deck(deck_id),
        monkeypatch,
        matchup_block("Wide", *SWAP),
        matchup_block("Fast", *SWAP),
    )
    for heroes in app.multiselect:
        heroes.select(GRAVY)
    app.run()
    assert not app.exception, app.exception
    assert any("Gravy" in w.value and "keep it on one" in w.value for w in app.warning)
    assert next(b for b in app.main.button if b.key == "mi_import").disabled
    app.multiselect[1].unselect(GRAVY).run()
    assert not next(b for b in app.main.button if b.key == "mi_import").disabled


def test_equipment_pick(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(
        open_deck(deck_id),
        monkeypatch,
        matchup_block("Bravo", (+1, ANOTHOS), (+1, BALL_BREAKER)),
    )
    assert any("Pick equipment (1)" in s.value for s in app.subheader)
    assert next(b for b in app.main.button if b.key == "mi_import").disabled
    next(b for b in app.main.button if b.label == "Ball Breaker").click().run()
    assert not app.exception, app.exception
    app = click(app, "Import 1 matchup")
    assert matchup_names(deck_id) == ["Bravo"]


def test_nothing_new_to_import(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    pdf = (matchup_block("Bravo", *SWAP),)
    app = click(
        import_screen(open_deck(deck_id), monkeypatch, *pdf), "Import 1 matchup"
    )
    drop_in_settings(monkeypatch, pdf_with(*pdf, spares=True))
    app = app.run()
    assert any(i.value == "Nothing new to import." for i in app.info)
    app = click(app, "Back")
    assert [t.value for t in app.title] == ["Dori"]


def test_cancel_drops_stage(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(open_deck(deck_id), monkeypatch, matchup_block("Bravo", *SWAP))
    assert state.MATCHUP_STAGE in app.session_state
    app = click(app, "Cancel")
    assert state.MATCHUP_STAGE not in app.session_state
    assert not [k for k in app.session_state if k.startswith(("mi_pick", "mi_heroes"))]
    assert matchup_names(deck_id) == []


def test_stale_stage_offers_stage_again_or_cancel(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(open_deck(deck_id), monkeypatch, matchup_block("Bravo", *SWAP))

    def stale(*_args: object) -> NoReturn:
        raise StaleMatchupImportError(["The deck changed since the stage."])

    real = services.confirm_matchup_import
    monkeypatch.setattr(services, "confirm_matchup_import", stale)
    app = click(app, "Import 1 matchup")
    assert any("The deck changed since the stage." in w.value for w in app.warning)
    assert not [b for b in app.main.button if b.key == "mi_import"]
    monkeypatch.setattr(services, "confirm_matchup_import", real)
    app = click(app, "Stage again")
    assert not app.warning
    app = click(app, "Import 1 matchup")
    assert matchup_names(deck_id) == ["Bravo"]


def test_stale_stage_cancel(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(open_deck(deck_id), monkeypatch, matchup_block("Bravo", *SWAP))

    def stale(*_args: object) -> NoReturn:
        raise StaleMatchupImportError(["The deck changed since the stage."])

    monkeypatch.setattr(services, "confirm_matchup_import", stale)
    app = click(app, "Import 1 matchup")
    app = click(app, "Cancel")
    assert [t.value for t in app.title] == ["Dori"]
    assert state.MATCHUP_STAGE not in app.session_state


def test_confirm_error_is_shown_and_keeps_the_screen(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    deck_id = sideboard_deck(db)
    app = import_screen(open_deck(deck_id), monkeypatch, matchup_block("Bravo", *SWAP))

    def refuse(*_args: object) -> NoReturn:
        raise MatchupImportError(["the service refuses this"])

    monkeypatch.setattr(services, "confirm_matchup_import", refuse)
    app = click(app, "Import 1 matchup")
    assert any("the service refuses this" in e.value for e in app.error)
    assert any(b.key == "mi_import" for b in app.main.button)
    assert matchup_names(deck_id) == []


def test_preselected_hero_reaches_the_multiselect(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    """Two names on one hero preselect it for both: Import waits for one to go."""
    deck_id = sideboard_deck(db)
    app = import_screen(
        open_deck(deck_id),
        monkeypatch,
        matchup_block("Bravo", *SWAP),
        matchup_block("bravo", *SWAP),
    )
    assert [m.value for m in app.multiselect] == [[BRAVO], [BRAVO]]
    assert next(b for b in app.main.button if b.key == "mi_import").disabled
    app.multiselect[1].unselect(BRAVO).run()
    assert not next(b for b in app.main.button if b.key == "mi_import").disabled


def test_ready_matchup_with_changes_is_marked(
    sample_app: None,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    """A line that no longer fits imports with a warning, shown in an expander."""
    app = open_deck(saved_deck(text_export()))
    drop_in_settings(
        monkeypatch,
        pdf_with(matchup_block("Bravo", *SWAP, (+1, ANOTHOS)), spares=True),
    )
    app = app.run()
    assert not app.exception, app.exception
    (table,) = app.dataframe
    assert table.value["Changes"][0].endswith("with changes")
    assert any(
        "imported with changes" in e.label and "left out" in e.markdown[0].value
        for e in app.expander
    )
