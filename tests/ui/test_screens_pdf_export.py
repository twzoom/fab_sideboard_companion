"""``AppTest`` tests of the PDF export page and the sidebar's print settings."""

from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

import pytest
from streamlit.testing.v1 import AppTest

from fab_sideboard_companion import services
from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Format
from fab_sideboard_companion.domain.pitch_warning import (
    ColorWarning,
    PitchWarningSettings,
)
from fab_sideboard_companion.pdf.render import SheetPdf
from fab_sideboard_companion.pdf.settings import PageSize, PdfSettings, SheetField
from fab_sideboard_companion.services.views import export_views, matchup_views
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.db import get_engine, get_session
from fab_sideboard_companion.ui import markup, state
from fab_sideboard_companion.ui.screens import pdf_export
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
    page_view,
    pitch_swap,
    saved_clean_deck,
    use_cards,
    warn,
)

if TYPE_CHECKING:
    from typing import NoReturn

    from streamlit.testing.v1.element_tree import NumberInput, Toggle


# --- PDF export page -------------------------------------------------------------------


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
    monkeypatch.setattr(services.pdf_export, "load_weasyprint", lambda: None)
    monkeypatch.setattr(
        services.pdf_export, "make_pdf", lambda *_args: SheetPdf(b"%PDF fake", 2)
    )


def downloads(app: AppTest) -> int:
    return len(app.get("download_button"))


def download_disabled(app: AppTest) -> bool:
    (button,) = app.get("download_button")
    return button.proto.disabled


def assert_only_info(app: AppTest, message: str) -> None:
    """One info box and the "Back to deck" button, no form."""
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
    assert app.number_input(key="pdf_font").value == 8.0
    assert app.number_input(key="pdf_columns").value == 3
    assert app.number_input(key="pdf_margin").value == 10.0
    assert [c.label for c in app.main.checkbox] == list(
        export_views.FIELD_LABELS.values()
    )
    assert not download_disabled(app)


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
    app.number_input(key="pdf_font").set_value(9.5).run()
    app.number_input(key="pdf_columns").set_value(4).run()
    app.number_input(key="pdf_margin").set_value(2.5).run()
    app.radio(key="pdf_page_size").set_value(PageSize.A4).run()
    app.toggle(key="pdf_footer").set_value(False).run()
    app.checkbox(key="pdf_field_note").uncheck().run()
    app = open_export(deck_id)
    assert not app.exception, app.exception
    assert app.number_input(key="pdf_font").value == 9.5
    assert app.number_input(key="pdf_columns").value == 4
    assert app.number_input(key="pdf_margin").value == 2.5
    assert app.radio(key="pdf_page_size").value is PageSize.A4
    assert app.toggle(key="pdf_footer").value is False
    assert app.checkbox(key="pdf_field_note").value is False
    saved = services.pdf_settings()
    assert (saved.font_pt, saved.columns) == (9.5, 4)
    assert saved.fields == frozenset(SheetField) - {SheetField.NOTE}


def test_export_refused_change_shows_error_and_keeps_saved(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    # The inputs' bounds keep every value valid: the refusal is forced.
    change = export_views.change_setting

    def refuse_font(settings: PdfSettings, name: str, value: object) -> PdfSettings:
        if name == "font_pt":
            msg = "This value is not valid. This change was not saved."
            raise ValueError(msg)
        return change(settings, name, value)

    monkeypatch.setattr(export_views, "change_setting", refuse_font)
    app = open_export(export_deck(clean_db))
    app.number_input(key="pdf_font").set_value(11.0).run()
    assert not app.exception, app.exception
    (error,) = app.main.expander[0].error
    assert "This change was not saved" in error.value
    assert app.session_state["pdf_layout"]
    assert app.number_input(key="pdf_font").value == 8.0
    assert services.pdf_settings().font_pt == 8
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
    click_key(app, "pdf_back")
    assert [t.value for t in app.title] == ["Gravy"]
    assert "pdf_columns" not in app.session_state
    click_key(app, "mlist_export")
    assert app.number_input(key="pdf_columns").value == 3


def test_export_has_one_download_button(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    fake_pdf(monkeypatch)

    def built(*_args: object) -> NoReturn:
        msg = "built before the click"
        raise AssertionError(msg)

    monkeypatch.setattr(services.pdf_export, "make_pdf", built)
    app = open_export(export_deck(clean_db))
    (button,) = app.get("download_button")
    assert button.proto.label == "Download PDF"
    assert not button.proto.disabled
    assert not [b for b in app.main.button if b.key == "pdf_generate"]
    assert not app.main.success


def test_download_makes_the_pdf_from_the_current_settings(
    monkeypatch: pytest.MonkeyPatch, clean_app: None, clean_db: CardDatabase
) -> None:
    made = []

    def fake_make(sheets: object, settings: object, info: object) -> SheetPdf:
        made.append((settings, info))
        return SheetPdf(b"%PDF fake", 2)

    monkeypatch.setattr(services.pdf_export, "load_weasyprint", lambda: None)
    monkeypatch.setattr(services.pdf_export, "make_pdf", fake_make)
    deck_id = export_deck(clean_db)
    two = services.pdf_settings().model_copy(update={"columns": 2})
    services.save_pdf_settings(two)
    assert pdf_export.make_pdf(deck_id) == b"%PDF fake"
    assert made[0][0] == two
    four = two.model_copy(update={"columns": 4})
    services.save_pdf_settings(four)
    pdf_export.make_pdf(deck_id)
    assert made[1][0] == four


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

    monkeypatch.setattr(services.pdf_export, "load_weasyprint", missing)
    app = open_export(export_deck(clean_db))
    assert [e.value for e in app.main.error] == [services.core.PDF_UNAVAILABLE_MESSAGE]
    assert download_disabled(app)


def test_sage_export_page_shows_form(sage_app: None, sage_db: CardDatabase) -> None:
    deck_id = saved_clean_deck(sage_db, "Young", Format.SAGE)
    services.create_matchup(deck_id, KANO_NAME)
    app = open_export(deck_id)
    assert [t.value for t in app.title] == ["Young · Export PDF"]
    assert app.number_input(key="pdf_columns").value == 3
    assert not download_disabled(app)
    assert not [m for m in app.main.markdown if "Left off" in m.value]


@pytest.mark.parametrize("left", [1, 2])
def test_export_page_prints_banned_heroes(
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
    assert not [m for m in app.main.markdown if "Left off" in m.value]
    assert not download_disabled(app)
    assert not [i.value for i in app.main.info]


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
    # The only matchup is archived: nothing prints.
    with get_session(get_engine(services.db_path())) as session:
        deck = repo.get_deck(session, deck_id)
        plans.set_archived(session, deck, CardKey(DORI_NAME), archived=True)
        session.commit()
    app = open_export_page(deck_id)
    assert [i.value for i in app.main.info] == [export_views.NOTHING_TO_PRINT]
    assert download_disabled(app)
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


@pytest.mark.slow
def test_export_real_pdf_download(clean_app: None, clean_db: CardDatabase) -> None:
    """Real rendering (needs Pango)."""
    deck_id = export_deck(clean_db)
    app = open_export(deck_id)
    assert not app.exception, app.exception
    assert not app.error
    assert downloads(app) == 1
    assert not download_disabled(app)
    # Streamlit calls the button's data callable on a server thread.
    with ThreadPoolExecutor(1) as pool:
        pdf = pool.submit(pdf_export.make_pdf, deck_id).result()
    assert pdf.startswith(b"%PDF")
