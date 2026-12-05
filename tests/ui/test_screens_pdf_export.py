"""``AppTest`` tests of the PDF export page and the sidebar's print settings."""

from typing import TYPE_CHECKING

import pytest
from streamlit.testing.v1 import AppTest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Format
from fab_sideboard_companion.domain.hero_names import HeroNicknames
from fab_sideboard_companion.domain.pitch_warning import (
    ColorWarning,
    PitchWarningSettings,
)
from fab_sideboard_companion.pdf.render import FittedPdf
from fab_sideboard_companion.pdf.settings import PageSize, SheetField
from fab_sideboard_companion.store import repo
from fab_sideboard_companion.store.db import get_engine, get_session
from fab_sideboard_companion.ui import (
    export_views,
    markup,
    matchup_views,
    services,
    state,
)
from tests.factories import SAMPLE_HERO, SPARE_HEAD, clean_decklist
from tests.ui.app_helpers import (
    APP,
    BRAVO_NAME,
    DORI_NAME,
    GRAVY_NAME,
    KANO_NAME,
    SCURV_NAME,
    TIMEOUT,
    by_key,
    click_key,
    markdown_values,
    matchup_with_swap,
    open_deck,
    open_page,
    page_view,
    pitch_swap,
    saved_clean_deck,
    use_cards,
    warn,
)

if TYPE_CHECKING:
    from typing import NoReturn

    from streamlit.testing.v1.element_tree import NumberInput, Toggle


# --- PDF export page (#23) -------------------------------------------------------------


def export_deck(clean_db: CardDatabase) -> int:
    """Save the clean deck with a Ready and a Needs attention matchup."""
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    services.create_matchup(deck_id, GRAVY_NAME)
    warn(deck_id, GRAVY_NAME)
    return deck_id


def open_export(deck_id: int) -> AppTest:
    """Open the deck and then its export page."""
    return click_key(open_deck(deck_id), "mlist_export")


def open_export_page(deck_id: int) -> AppTest:
    """Start the app on the export page (the tab may not offer the button)."""
    app = AppTest.from_file(str(APP), default_timeout=TIMEOUT)
    app.session_state[state.OPEN_DECK] = deck_id
    app.session_state[state.PAGE] = state.Page.PDF_EXPORT
    app.run()
    assert not app.exception, app.exception
    return app


def fake_pdf(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the export's print step instant, without Pango."""
    monkeypatch.setattr(services, "load_weasyprint", lambda: None)
    monkeypatch.setattr(
        services, "fit_pdf", lambda *_args: FittedPdf(b"%PDF fake", 2, 8.75)
    )


def downloads(app: AppTest) -> int:
    return len(app.get("download_button"))


def assert_only_info(app: AppTest, message: str) -> None:
    """Board F: "Back to deck" and one info box, no form."""
    assert [i.value for i in app.main.info] == [message]
    assert [b.key for b in app.main.button] == ["pdf_back"]
    assert not app.main.radio


def test_export_button_opens_export_page(
    clean_app: None, clean_db: CardDatabase
) -> None:
    app = open_export(export_deck(clean_db))
    assert app.session_state[state.PAGE] == state.Page.PDF_EXPORT
    assert [t.value for t in app.title] == ["Gravy · Export PDF"]
    assert by_key(app, "pdf_back").label == "Back to deck"


def test_export_button_disabled_without_matchups(
    clean_app: None, clean_db: CardDatabase
) -> None:
    app = open_deck(saved_clean_deck(clean_db))
    button = by_key(app, "mlist_export")
    assert button.disabled
    assert button.help == "Create a matchup first."


def test_export_page_shows_count_and_app_settings(
    clean_app: None, clean_db: CardDatabase
) -> None:
    app = open_export(export_deck(clean_db))
    captions = [c.value for c in app.main.caption]
    assert (
        "2 matchups print (1 Needs attention). Not started heroes are left out."
        in captions
    )
    assert (
        "Pitch: words · NEEDS ATTENTION marker: on. Change these under Settings "
        "in the sidebar." in captions
    )
    assert app.radio(key="pdf_page_size").options == ["Letter", "A4"]
    assert app.toggle(key="pdf_footer").value is True
    assert [e.label for e in app.main.expander] == ["Layout"]
    assert app.number_input(key="pdf_base_font").value == 9.0
    assert app.number_input(key="pdf_min_font").value == 6.0
    assert app.number_input(key="pdf_columns").value == 3
    assert app.number_input(key="pdf_margin").value == 10.0
    assert [c.label for c in app.main.checkbox] == list(
        export_views.FIELD_LABELS.values()
    )
    assert not by_key(app, "pdf_generate").disabled
    assert downloads(app) == 0


def test_export_page_has_one_layout(clean_app: None, clean_db: CardDatabase) -> None:
    app = open_export(export_deck(clean_db))
    assert "Version" not in [r.label for r in app.radio]
    assert app.number_input(key="pdf_columns").value == 3
    app.number_input(key="pdf_columns").set_value(2).run()
    app.run()
    assert not app.exception, app.exception
    assert app.number_input(key="pdf_columns").value == 2
    click_key(app, "pdf_reset")
    assert app.number_input(key="pdf_columns").value == 3


def test_export_setting_change_saved(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = export_deck(clean_db)
    app = open_export(deck_id)
    app.number_input(key="pdf_columns").set_value(4).run()
    app.number_input(key="pdf_margin").set_value(2.5).run()
    app.radio(key="pdf_page_size").set_value(PageSize.A4).run()
    app.toggle(key="pdf_footer").set_value(False).run()
    app.checkbox(key="pdf_field_note").uncheck().run()
    app = open_export(deck_id)
    assert not app.exception, app.exception
    assert app.number_input(key="pdf_columns").value == 4
    assert app.number_input(key="pdf_margin").value == 2.5
    assert app.radio(key="pdf_page_size").value is PageSize.A4
    assert app.toggle(key="pdf_footer").value is False
    assert app.checkbox(key="pdf_field_note").value is False
    saved = services.pdf_settings()
    assert saved.columns == 4
    assert saved.fields == frozenset(SheetField) - {SheetField.NOTE}


def test_export_refused_change_shows_error_and_keeps_saved(
    clean_app: None, clean_db: CardDatabase
) -> None:
    app = open_export(export_deck(clean_db))
    app.number_input(key="pdf_min_font").set_value(11.0).run()
    assert not app.exception, app.exception
    (error,) = app.main.expander[0].error
    assert "must not be larger than the base font size" in error.value
    assert "This change was not saved" in error.value
    assert app.session_state["pdf_layout"]
    assert app.number_input(key="pdf_min_font").value == 6.0
    assert services.pdf_settings().min_font_pt == 6
    app.number_input(key="pdf_columns").set_value(2).run()
    assert not app.error
    assert app.session_state["pdf_layout"]


def test_export_reset_to_defaults(clean_app: None, clean_db: CardDatabase) -> None:
    app = open_export(export_deck(clean_db))
    app.number_input(key="pdf_columns").set_value(4).run()
    click_key(app, "pdf_reset")
    assert app.number_input(key="pdf_columns").value == 3
    assert services.pdf_settings().columns == 3


def test_export_back_to_deck_drops_page_state(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    fake_pdf(monkeypatch)
    app = open_export(export_deck(clean_db))
    click_key(app, "pdf_generate")
    assert state.PDF_RESULT in app.session_state
    click_key(app, "pdf_back")
    assert [t.value for t in app.title] == ["Gravy"]
    assert state.PDF_RESULT not in app.session_state
    assert "pdf_columns" not in app.session_state
    click_key(app, "mlist_export")
    assert downloads(app) == 0


def test_export_generate_shows_summary_and_download(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    fake_pdf(monkeypatch)
    app = open_export(export_deck(clean_db))
    click_key(app, "pdf_generate")
    assert [s.value for s in app.main.success] == [
        markup.plain(
            "PDF ready: 2 pages, text at 8.75 pt (base 9 pt; shrunk to save a page)."
        )
    ]
    (button,) = app.get("download_button")
    assert button.proto.label == "Download PDF"
    assert "Gravy - matchup notes.pdf" in [c.value for c in app.main.caption]
    app.run()
    assert downloads(app) == 1


def test_export_result_stale_after_setting_change(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    fake_pdf(monkeypatch)
    app = open_export(export_deck(clean_db))
    click_key(app, "pdf_generate")
    app.sidebar.toggle(key="needs_attention_toggle").set_value(False).run()
    assert not app.exception, app.exception
    assert [i.value for i in app.main.info] == [export_views.STALE_MESSAGE]
    assert downloads(app) == 0
    assert not app.main.success
    app.sidebar.toggle(key="needs_attention_toggle").set_value(True).run()
    assert downloads(app) == 1
    app.number_input(key="pdf_columns").set_value(2).run()
    assert [i.value for i in app.main.info] == [export_views.STALE_MESSAGE]
    assert downloads(app) == 0


def stored_stats(deck_id: int) -> list[str]:
    view = services.stats_view(deck_id)
    assert view is not None
    return [row.tag for row in view.rows]


def add_stat(app: AppTest, tag: str) -> AppTest:
    app.selectbox(key="pdf_stat_add").set_value(tag).run()
    assert not app.exception, app.exception
    return app


def test_export_page_adds_moves_and_removes_stat_tags(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = export_deck(clean_db)
    app = open_export(deck_id)
    assert "Match deck statistics" in [s.value for s in app.main.subheader]
    add_stat(app, "type:action")
    assert stored_stats(deck_id) == ["type:action"]
    assert app.selectbox(key="pdf_stat_add").value is None
    add_stat(app, "pitch:1")
    assert stored_stats(deck_id) == ["type:action", "pitch:1"]
    assert by_key(app, "pdf_stat_up_type:action").disabled
    assert by_key(app, "pdf_stat_down_pitch:1").disabled
    click_key(app, "pdf_stat_up_pitch:1")
    assert stored_stats(deck_id) == ["pitch:1", "type:action"]
    click_key(app, "pdf_stat_del_type:action")
    assert stored_stats(deck_id) == ["pitch:1"]
    click_key(app, "pdf_reset")
    assert stored_stats(deck_id) == ["pitch:1"]


def test_stat_change_makes_generated_pdf_stale(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    fake_pdf(monkeypatch)
    app = open_export(export_deck(clean_db))
    click_key(app, "pdf_generate")
    assert downloads(app) == 1
    add_stat(app, "pitch:1")
    assert [i.value for i in app.main.info] == [export_views.STALE_MESSAGE]
    assert downloads(app) == 0
    click_key(app, "pdf_generate")
    assert downloads(app) == 1
    click_key(app, "pdf_stat_del_pitch:1")
    assert [i.value for i in app.main.info] == [export_views.STALE_MESSAGE]
    assert downloads(app) == 0


def test_refused_stat_change_shows_error_once(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    def refused(*_args: object) -> NoReturn:
        msg = "refused"
        raise ValueError(msg)

    monkeypatch.setattr(services, "add_stat_tag", refused)
    app = open_export(export_deck(clean_db))
    add_stat(app, "pitch:1")
    assert [e.value for e in app.main.error] == ["refused"]
    app.run()
    assert not app.error


def test_export_without_pango_shows_error(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    def missing() -> None:
        msg = "cannot load library"
        raise OSError(msg)

    monkeypatch.setattr(services, "load_weasyprint", missing)
    app = open_export(export_deck(clean_db))
    click_key(app, "pdf_generate")
    assert [e.value for e in app.main.error] == [services.PDF_UNAVAILABLE_MESSAGE]
    assert state.PDF_RESULT not in app.session_state
    assert downloads(app) == 0


def test_export_generate_value_error_shows_error(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    def refused(*_args: object) -> NoReturn:
        raise ValueError(export_views.NOTHING_TO_PRINT)

    monkeypatch.setattr(services, "export_pdf", refused)
    app = open_export(export_deck(clean_db))
    click_key(app, "pdf_generate")
    assert [e.value for e in app.main.error] == [
        markup.plain(export_views.NOTHING_TO_PRINT)
    ]
    assert state.PDF_RESULT not in app.session_state


def test_sage_export_page_shows_form(sage_app: None, sage_db: CardDatabase) -> None:
    deck_id = saved_clean_deck(sage_db, "Young", Format.SAGE)
    services.create_matchup(deck_id, KANO_NAME)
    app = open_export(deck_id)
    assert [t.value for t in app.title] == ["Young · Export PDF"]
    assert app.number_input(key="pdf_columns").value == 3
    assert not by_key(app, "pdf_generate").disabled
    assert not [m for m in app.main.markdown if "Left off" in m.value]


@pytest.mark.parametrize("left", [1, 2])
def test_export_page_lists_left_out_matchups(
    monkeypatch: pytest.MonkeyPatch,
    sage_app: None,
    sage_db: CardDatabase,
    left: int,
) -> None:
    deck_id = saved_clean_deck(sage_db, "Young", Format.SAGE)
    heroes = [KANO_NAME, SCURV_NAME]
    for hero in heroes:
        services.create_matchup(deck_id, hero)
    cards = {card.key: card for card in sage_db}
    for hero in heroes[:left]:
        key = CardKey(hero)
        banned = cards[key].banned | {Format.SAGE: True}
        cards[key] = cards[key].model_copy(update={"banned": banned})
    use_cards(monkeypatch, CardDatabase(cards, version=sage_db.version))
    app = open_export_page(deck_id)
    markdown = [m.value for m in app.main.markdown]
    assert f"**Left off the PDF ({left})**" in markdown
    lines = "\n".join(f"- {hero}: banned in SAGE" for hero in heroes[:left])
    assert lines in markdown
    captions = [c.value for c in app.main.caption]
    assert (
        "Matchups against a hero who is not legal or banned in Silver Age don't "
        "print." in captions
    )
    nothing = left == len(heroes)
    assert by_key(app, "pdf_generate").disabled == nothing
    infos = [i.value for i in app.main.info]
    assert infos == ([export_views.NOTHING_TO_PRINT] if nothing else [])


def test_export_page_choice_message(clean_app: None, clean_db: CardDatabase) -> None:
    # Two heads and one head slot: the default loadout needs a choice.
    services.open_library()
    base = clean_decklist(clean_db)
    crowded = DeckList(
        base.hero,
        clean_db,
        main=base.main,
        default_loadout={**base.default_loadout, SPARE_HEAD: 1},
    )
    with get_session(get_engine(services.db_path())) as session:
        deck = repo.create_deck(
            session,
            name="Crowded",
            deck_format=Format.CC,
            decklist=crowded,
            card_db_version="sample-1",
        )
        session.commit()
        deck_id = deck.id
    assert deck_id is not None
    app = open_export_page(deck_id)
    assert_only_info(app, markup.plain(matchup_views.CHOICE_MESSAGE))


def test_export_page_unreadable_decklist(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = export_deck(clean_db)
    fewer = CardDatabase(
        {c.key: c for c in clean_db if c.key != SAMPLE_HERO}, version=clean_db.version
    )
    use_cards(monkeypatch, fewer)
    app = open_export_page(deck_id)
    assert_only_info(app, export_views.UNREADABLE_MESSAGE)


def test_export_page_nothing_prints_disables_generate(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, DORI_NAME)
    # Dorinthea turns illegal, as with new card data: the matchup doesn't print.
    cards = {card.key: card for card in clean_db}
    key = CardKey(DORI_NAME)
    legality = cards[key].legality | {Format.CC: False}
    cards[key] = cards[key].model_copy(update={"legality": legality})
    use_cards(monkeypatch, CardDatabase(cards, version=clean_db.version))
    app = open_export(deck_id)
    assert [i.value for i in app.main.info] == [export_views.NOTHING_TO_PRINT]
    assert by_key(app, "pdf_generate").disabled
    assert app.number_input(key="pdf_columns").value == 3


def test_export_page_without_open_deck_falls_back(
    clean_app: None, clean_db: CardDatabase
) -> None:
    saved_clean_deck(clean_db)
    app = AppTest.from_file(str(APP), default_timeout=TIMEOUT)
    app.session_state[state.PAGE] = state.Page.PDF_EXPORT
    app.run()
    assert not app.exception, app.exception
    assert app.session_state[state.PAGE] == state.Page.HOME
    assert "pdf_back" not in {b.key for b in app.main.button}


def test_needs_attention_switch_saved(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = export_deck(clean_db)
    app = open_deck(deck_id)
    toggle = app.sidebar.toggle(key="needs_attention_toggle")
    assert toggle.label == "Print NEEDS ATTENTION on the PDF"
    assert toggle.value is True
    toggle.set_value(False).run()
    assert not app.exception, app.exception
    again = open_export(deck_id)
    assert again.sidebar.toggle(key="needs_attention_toggle").value is False
    assert any("NEEDS ATTENTION marker: off" in c.value for c in again.main.caption)


PITCH_WARN_COLOR_KEYS = ("red", "yellow", "blue")


def pitch_warn_toggle(app: AppTest, color: str = "on") -> Toggle:
    return app.sidebar.toggle(key=f"pitch_warn_{color}")


def pitch_warn_threshold(app: AppTest, color: str) -> NumberInput:
    return app.sidebar.number_input(key=f"pitch_warn_{color}_threshold")


def test_pitch_warning_settings_defaults(
    clean_app: None, clean_db: CardDatabase
) -> None:
    app = open_deck(saved_clean_deck(clean_db))
    assert pitch_warn_toggle(app).label == "Warn when pitch counts change"
    assert pitch_warn_toggle(app).value is True
    toggles = [pitch_warn_toggle(app, c) for c in PITCH_WARN_COLOR_KEYS]
    assert [t.label for t in toggles] == ["Red", "Yellow", "Blue"]
    assert [t.value for t in toggles] == [False, False, True]
    thresholds = [pitch_warn_threshold(app, c) for c in PITCH_WARN_COLOR_KEYS]
    assert [t.label for t in thresholds] == ["Threshold (cards)"] * 3
    assert [t.value for t in thresholds] == [1, 1, 1]


def test_pitch_warning_settings_saved(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = saved_clean_deck(clean_db)
    app = open_deck(deck_id)
    pitch_warn_toggle(app, "red").set_value(True).run()
    pitch_warn_threshold(app, "red").set_value(2).run()
    pitch_warn_threshold(app, "yellow").set_value(3).run()
    pitch_warn_threshold(app, "blue").set_value(4).run()
    pitch_warn_toggle(app).set_value(False).run()
    assert not app.exception, app.exception
    assert services.pitch_warning() == PitchWarningSettings(
        enabled=False,
        red=ColorWarning(enabled=True, threshold=2),
        yellow=ColorWarning(enabled=False, threshold=3),
        blue=ColorWarning(enabled=True, threshold=4),
    )
    again = open_deck(deck_id)
    assert pitch_warn_toggle(again).value is False
    assert [pitch_warn_toggle(again, c).value for c in PITCH_WARN_COLOR_KEYS] == [
        True,
        False,
        True,
    ]
    assert [pitch_warn_threshold(again, c).value for c in PITCH_WARN_COLOR_KEYS] == [
        2,
        3,
        4,
    ]


def test_pitch_warning_colors_disabled_when_off(
    clean_app: None, clean_db: CardDatabase
) -> None:
    app = open_deck(saved_clean_deck(clean_db))

    def disabled() -> list[bool]:
        return [
            widget.disabled
            for color in PITCH_WARN_COLOR_KEYS
            for widget in (
                pitch_warn_toggle(app, color),
                pitch_warn_threshold(app, color),
            )
        ]

    assert disabled() == [False] * 6
    pitch_warn_toggle(app).set_value(False).run()
    assert not app.exception, app.exception
    assert disabled() == [True] * 6
    assert not pitch_warn_toggle(app).disabled
    assert services.pitch_warning() == PitchWarningSettings(enabled=False)


def test_pitch_warning_setting_changes_status(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = matchup_with_swap(clean_db, *pitch_swap())
    fingerprint = page_view(deck_id).flags.open[0].fingerprint  # type: ignore[union-attr]
    app = open_deck(deck_id)
    needs_attention = "**Bravo** :orange-badge[Needs attention]"
    ready = "**Bravo** :green-badge[Ready]"
    assert needs_attention in markdown_values(app)
    pitch_warn_toggle(app).set_value(False).run()
    assert not app.exception, app.exception
    assert ready in markdown_values(app)
    pitch_warn_toggle(app).set_value(True).run()
    assert needs_attention in markdown_values(app)
    click_key(app, f"mlist_open_{BRAVO_NAME}")
    click_key(app, f"mu_ack_{fingerprint}")
    assert ":green-badge[Ready]" in markdown_values(app)


def test_export_stale_after_pitch_warning_change(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    fake_pdf(monkeypatch)
    app = open_export(export_deck(clean_db))
    click_key(app, "pdf_generate")
    assert downloads(app) == 1
    pitch_warn_threshold(app, "blue").set_value(2).run()
    assert not app.exception, app.exception
    assert [i.value for i in app.main.info] == [export_views.STALE_MESSAGE]
    assert downloads(app) == 0
    assert not app.main.success


def test_made_pdf_hidden_after_nickname_change(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    fake_pdf(monkeypatch)
    app = open_export(export_deck(clean_db))
    click_key(app, "pdf_generate")
    assert downloads(app) == 1
    with get_session(get_engine(services.db_path())) as session:
        repo.set_hero_nicknames(session, HeroNicknames({BRAVO_NAME: "Showman"}))
        session.commit()
    app.run()
    assert not app.exception, app.exception
    assert [i.value for i in app.main.info] == [export_views.STALE_MESSAGE]
    assert downloads(app) == 0


@pytest.mark.slow
def test_export_real_pdf_download(clean_app: None, clean_db: CardDatabase) -> None:
    """Real rendering (needs Pango)."""
    app = open_export(export_deck(clean_db))
    by_key(app, "pdf_generate").click().run(timeout=180)
    assert not app.exception, app.exception
    assert not app.error
    assert downloads(app) == 1
    made = app.session_state[state.PDF_RESULT]
    assert made.result.pdf.startswith(b"%PDF")
    assert made.result.file_name == "Gravy - matchup notes.pdf"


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
