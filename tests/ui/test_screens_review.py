"""``AppTest`` tests of the sync review."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.enums import PdfSplitMode
from fab_sideboard_companion.store import repo
from fab_sideboard_companion.store.db import get_engine, get_session
from fab_sideboard_companion.ui import services, state
from tests.ui.app_helpers import (
    FIT_ARENA,
    PDF_SHEET,
    SWAP,
    TALISHAR,
    click,
    import_page,
    open_deck,
    paste,
    pdf_only,
    pdf_with,
    read_pdf,
    saved_deck,
    subheaders,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from streamlit.testing.v1 import AppTest

    from fab_sideboard_companion.importers.fabrary.pdf import (
        FabraryMatchup,
        SheetColumn,
    )


# --- Fast app tests on the sample card data ------------------------------------------


def test_review_shows_fabrary_name_change(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = saved_deck(text_export())
    services.rename_deck(deck_id, "My list")
    app = paste(import_page(), text_export(name="Renamed on Fabrary"))
    assert [t.value for t in app.title] == ["Review the sync into My list"]
    lines = [m.value for m in app.markdown]
    assert any(
        "Fabrary name changed from Test deck to Renamed on Fabrary" in v for v in lines
    )
    assert 'Your deck keeps its name "My list".' in [c.value for c in app.main.caption]
    app = click(app, "Confirm sync")
    view = services.deck_view(deck_id)
    assert (view.name, view.fabrary_name) == ("My list", "Renamed on Fabrary")


# --- The Default loadout section (#62) ------------------------------------------------


def test_no_changes_review_has_no_loadout(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    text = text_export(arena=FIT_ARENA)
    app = open_deck(saved_deck(text))
    app.sidebar.button[0].click().run()
    app = paste(app, text)
    assert app.success[0].value.startswith("No changes.")
    assert "Default loadout" not in subheaders(app)
    app = click(app, "Done")
    assert app.success[0].value.startswith("Synced Test deck: no new version")


# --- Review: Deck settings, split mode, Import log (#63) -------------------------------

SPLIT_RADIO = "review_split_mode"


def sync_pdf_review(
    monkeypatch: pytest.MonkeyPatch,
    text: str,
    sheet: list[tuple[int, str, SheetColumn]] | None = None,
) -> tuple[AppTest, int]:
    deck_id = saved_deck(text)
    app = open_deck(deck_id)
    pdf_only(monkeypatch, sheet)
    app.sidebar.button[0].click().run()
    app = paste(app, "pdf")
    app = click(app, "Continue")
    assert [t.value for t in app.title] == ["Review the sync into Test deck"]
    return app, deck_id


def pick_split_mode(app: AppTest, mode: PdfSplitMode) -> AppTest:
    app.radio(key=SPLIT_RADIO).set_value(mode).run()
    assert not app.exception, app.exception
    return app


# --- The format of a registration-pdf-only new deck (#40) ---------------------------


def split_review(
    monkeypatch: pytest.MonkeyPatch, text: str, block: Callable[..., FabraryMatchup]
) -> tuple[AppTest, int]:
    """Sync a pdf whose matchups split a saved deck differently from its own split."""
    deck_id = saved_deck(text)
    app = open_deck(deck_id)
    read_pdf(monkeypatch, pdf_with(block("Bravo", *SWAP)))
    app.sidebar.button[0].click().run()
    app = click(paste(app, "pdf"), "Continue")
    assert [t.value for t in app.title] == ["Review the sync into Test deck"]
    return app, deck_id


def test_split_is_asked_when_it_differs(
    sample_app: None,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    """The saved split gives no changes here, but Fabrary's would: still asked."""
    app, deck_id = split_review(monkeypatch, text_export(), matchup_block)
    assert not app.success  # not the "No changes" page
    assert app.radio(key=SPLIT_RADIO).value is PdfSplitMode.KEEP
    assert "Main and sideboard split" in subheaders(app)
    assert not {"Default loadout", "Main and sideboard"} & set(subheaders(app))
    assert not app.tabs
    assert not [b for b in app.main.button if (b.key or "").startswith("split_")]
    assert any(
        m.value.startswith("**Differences between the two") for m in app.markdown
    )
    assert any("Fabrary" in m.value and "saved" in m.value for m in app.markdown)
    app = pick_split_mode(app, PdfSplitMode.INFER)
    assert services.deck_view(deck_id).split_mode is PdfSplitMode.KEEP  # not yet
    app = click(app, "Confirm sync")
    saved = services.deck_view(deck_id)
    assert saved.split_mode is PdfSplitMode.INFER
    metrics = {m.label: m.value for m in saved.metrics}
    assert metrics["Sideboard Cards"] > 0


def test_split_cancel_keeps_the_saved_mode(
    sample_app: None,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    app, deck_id = split_review(monkeypatch, text_export(), matchup_block)
    app = click(pick_split_mode(app, PdfSplitMode.INFER), "Cancel")
    assert services.deck_view(deck_id).split_mode is PdfSplitMode.KEEP
    assert state.SPLIT_CHOICE not in app.session_state


def test_split_is_not_asked_without_matchups(
    sample_app: None, text_export: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    sync, _ = sync_pdf_review(monkeypatch, text_export())
    assert "Main and sideboard split" not in subheaders(sync)
    assert not [r for r in sync.radio if r.key == SPLIT_RADIO]


def test_sync_review_import_log(
    sample_app: None, text_export: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    sync, _ = sync_pdf_review(monkeypatch, text_export())
    log = next(e for e in sync.expander if e.label.startswith("Import log"))
    assert "every card of the export" in log.label
    # A card the sync does not change is listed too.
    assert any("Blood on Her Hands" in m.value for m in log.markdown)


def test_no_changes_review_import_log_not_empty(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    text = text_export()
    app = open_deck(saved_deck(text))
    app.sidebar.button[0].click().run()
    app = paste(app, text)
    assert app.success[0].value.startswith("No changes.")
    log = next(e for e in app.expander if e.label.startswith("Import log"))
    assert not log.label.startswith("Import log · 0 lines")
    assert any("Sink Below" in m.value for m in log.markdown)


@pytest.mark.parametrize("mode", list(PdfSplitMode))
def test_sync_review_no_matchups_caption(
    sample_app: None,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
    mode: PdfSplitMode,
) -> None:
    fewer = [
        (2, name, col) if name == "Sink Below" else (n, name, col)
        for n, name, col in PDF_SHEET
    ]
    deck_id = saved_deck(text_export())
    services.set_pdf_split_mode(deck_id, mode)
    app = open_deck(deck_id)
    pdf_only(monkeypatch, fewer)
    app.sidebar.button[0].click().run()
    app = click(paste(app, "pdf"), "Continue")
    assert any(
        c.value.startswith("The PDF has no matchups, so your saved split is kept.")
        for c in app.caption
    )


def test_stage_again_keeps_the_chosen_split_mode(
    sample_app: None,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    app, deck_id = split_review(monkeypatch, text_export(), matchup_block)
    app = pick_split_mode(app, PdfSplitMode.INFER)
    with get_session(get_engine(services.db_path())) as session:
        repo.set_loadout_choice(session, repo.get_deck(session, deck_id), {TALISHAR: 1})
        session.commit()
    app = click(app, "Confirm sync")
    assert "changed since this sync was staged" in app.error[0].value
    app = click(app, "Stage again")
    assert app.session_state[state.SPLIT_CHOICE] is PdfSplitMode.INFER
    assert app.session_state[state.STAGED].split_mode is PdfSplitMode.INFER


def test_choice_screen_staging_clears_the_chosen_split_mode(
    sample_app: None,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    app, _ = split_review(monkeypatch, text_export(), matchup_block)
    app = click(pick_split_mode(app, PdfSplitMode.INFER), "Cancel")
    app.session_state[state.SPLIT_CHOICE] = PdfSplitMode.INFER  # a leftover
    app.sidebar.button[0].click().run()
    app = click(paste(app, "pdf"), "Continue")
    assert app.session_state[state.SPLIT_CHOICE] is None
    assert app.session_state[state.STAGED].split_mode is PdfSplitMode.KEEP
