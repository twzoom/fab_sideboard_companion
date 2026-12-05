"""Tests of the PDF export services."""

import datetime as dt
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Format, MatchupStatus, PitchDisplay
from fab_sideboard_companion.domain.hero_names import HeroNicknames
from fab_sideboard_companion.domain.pitch_warning import (
    ColorWarning,
    PitchWarningSettings,
)
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    AddCut,
    Condition,
    HeroScope,
    Rule,
)
from fab_sideboard_companion.pdf.render import FittedPdf, PrintInfo
from fab_sideboard_companion.pdf.settings import PdfSettings
from fab_sideboard_companion.pdf.sheet import LeftOut
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.db import get_session
from fab_sideboard_companion.ui import export_views, services
from tests.factories import FILLERS, SPARE_HEAD, clean_decklist
from tests.ui.services_helpers import (
    BRAVO_NAME,
    DORI_NAME,
    DORINTHEA,
    KANO_NAME,
    SCURV_NAME,
    SINK,
    _banned,
    _sage_deck,
    _warn,
    import_new,
    pk,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlmodel import Session

    from fab_sideboard_companion.pdf.sheet import MatchupSheet


# --- PDF export --------------------------------------------------------------------


def test_print_needs_attention_round_trip(library: services.Library) -> None:
    assert services.print_needs_attention() is True
    services.set_print_needs_attention(on=False)
    assert services.print_needs_attention() is False
    services.set_print_needs_attention(on=True)
    assert services.print_needs_attention() is True


def test_pitch_warning_round_trip(library: services.Library) -> None:
    assert services.pitch_warning() == PitchWarningSettings()
    saved = PitchWarningSettings(
        enabled=False, red=ColorWarning(enabled=True, threshold=3)
    )
    services.set_pitch_warning(saved)
    assert services.pitch_warning() == saved


def test_pdf_settings_default(library: services.Library) -> None:
    assert services.pdf_settings() == PdfSettings.defaults()


def test_pdf_settings_saved(library: services.Library) -> None:
    changed = export_views.change_setting(services.pdf_settings(), "columns", 1)
    services.save_pdf_settings(changed)
    assert services.pdf_settings() == changed


def test_pdf_settings_follow_app_settings(library: services.Library) -> None:
    services.save_pdf_settings(services.pdf_settings())
    services.set_pitch_display(PitchDisplay.DOTS)
    services.set_print_needs_attention(on=False)
    found = services.pdf_settings()
    assert found.pitch_display is PitchDisplay.DOTS
    assert found.needs_attention is False


def test_reset_pdf_settings(library: services.Library) -> None:
    changed = export_views.change_setting(services.pdf_settings(), "columns", 1)
    services.save_pdf_settings(changed)
    services.set_print_needs_attention(on=False)
    reset = services.reset_pdf_settings()
    assert reset.columns == PdfSettings.defaults().columns
    assert reset.needs_attention is False
    assert services.pdf_settings() == reset


def _illegal_in_cc(
    monkeypatch: pytest.MonkeyPatch, library: services.Library, hero: str
) -> None:
    """Make ``hero`` illegal in CC, as new card data could."""
    cards = {card.key: card for card in library.cards}
    key = CardKey(hero)
    legality = cards[key].legality | {Format.CC: False}
    cards[key] = cards[key].model_copy(update={"legality": legality})
    changed = CardDatabase(cards, version=library.cards.version)
    found = services.Library(library.engine, changed)
    monkeypatch.setattr(services, "library", lambda: found)


def test_export_view_counts_printed_matchups(
    clean_library: services.Library, clean_deck: int
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    services.create_matchup(clean_deck, DORI_NAME)
    _warn(clean_library, clean_deck, DORI_NAME)
    assert services.export_view(clean_deck) == export_views.ExportView("Gravy", 2, 1)


def test_export_view_leaves_out_archived(
    monkeypatch: pytest.MonkeyPatch,
    clean_library: services.Library,
    clean_deck: int,
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    services.create_matchup(clean_deck, DORI_NAME)
    _illegal_in_cc(monkeypatch, clean_library, DORI_NAME)
    view = services.export_view(clean_deck)
    assert view is not None
    assert view.matchups == 1


def test_export_view_no_matchups(library: services.Library, matchup_deck: int) -> None:
    assert services.export_view(matchup_deck) == export_views.ExportView("Dori")


def test_sage_export_view_counts(
    monkeypatch: pytest.MonkeyPatch, sage_library: services.Library
) -> None:
    deck_id = _sage_deck(sage_library)
    services.create_matchup(deck_id, KANO_NAME)
    services.set_note(deck_id, pk(KANO_NAME), "Block early.")
    assert services.export_view(deck_id) == export_views.ExportView(
        "Young", 1, format=Format.SAGE
    )
    printed: list[tuple[MatchupSheet, ...]] = []

    def fit(sheets: tuple[MatchupSheet, ...], *_args: object) -> FittedPdf:
        printed.append(sheets)
        return FittedPdf(b"%PDF fake", 1, 10.0)

    monkeypatch.setattr(services, "load_weasyprint", lambda: None)
    monkeypatch.setattr(services, "fit_pdf", fit)
    services.export_pdf(deck_id, PdfSettings.defaults())
    assert [[sheet.hero for sheet in sheets] for sheets in printed] == [[KANO_NAME]]


@pytest.mark.parametrize("left", [1, 2])
def test_export_view_lists_left_out_matchups(
    monkeypatch: pytest.MonkeyPatch, sage_library: services.Library, left: int
) -> None:
    deck_id = _sage_deck(sage_library)
    heroes = [KANO_NAME, SCURV_NAME]
    for hero in heroes:
        services.create_matchup(deck_id, hero)
    for hero in heroes[:left]:
        _banned(monkeypatch, services.library(), hero, Format.SAGE)
    view = services.export_view(deck_id)
    assert view is not None
    assert view.matchups == len(heroes) - left
    assert view.format is Format.SAGE
    assert view.left_out == tuple(
        LeftOut(hero, "banned in SAGE") for hero in heroes[:left]
    )


def test_export_view_choice_message(
    clean_library: services.Library, clean_db: CardDatabase
) -> None:
    # Two heads and one head slot: the default loadout needs a choice.
    with get_session(clean_library.engine) as session:
        base = clean_decklist(clean_db)
        crowded = DeckList(
            base.hero,
            clean_db,
            main=base.main,
            default_loadout={**base.default_loadout, SPARE_HEAD: 1},
        )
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
    message = "Pick the default loadout on the Deck tab first."
    view = services.export_view(deck_id)
    assert view == export_views.ExportView("Crowded", message=message)
    with pytest.raises(ValueError, match=message):
        services.export_pdf(deck_id, PdfSettings.defaults())


def test_export_view_unreadable_decklist(
    monkeypatch: pytest.MonkeyPatch,
    library: services.Library,
    text_export: Callable[..., str],
    db: CardDatabase,
) -> None:
    deck_id = import_new(text_export())
    fewer = CardDatabase(
        {c.key: c for c in db if c.key != DORINTHEA}, version=db.version
    )
    monkeypatch.setattr(
        services, "library", lambda: services.Library(library.engine, fewer)
    )
    assert services.export_view(deck_id) is None
    with pytest.raises(ValueError, match="the decklist can't be read"):
        services.export_pdf(deck_id, PdfSettings.defaults())


def test_export_view_of_a_deleted_deck(library: services.Library) -> None:
    with pytest.raises(repo.DeckNotFoundError):
        services.export_view(1)


@pytest.mark.slow
def test_export_pdf_renders(clean_library: services.Library, clean_deck: int) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    services.set_note(clean_deck, pk(BRAVO_NAME), "Block early.")
    settings = services.pdf_settings()
    result = services.export_pdf(clean_deck, settings)
    assert result.pdf.startswith(b"%PDF")
    assert result.file_name == "Gravy - matchup notes.pdf"
    assert result.summary.startswith("PDF ready: ")


def test_export_pdf_passes_sheets_settings_and_footer(
    monkeypatch: pytest.MonkeyPatch,
    clean_library: services.Library,
    clean_deck: int,
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    services.create_matchup(clean_deck, DORI_NAME)
    _illegal_in_cc(monkeypatch, clean_library, DORI_NAME)
    services.set_print_needs_attention(on=False)
    calls: list[tuple[list[str], PdfSettings, PrintInfo]] = []

    def fake_fit(
        sheets: tuple[MatchupSheet, ...], settings: PdfSettings, info: PrintInfo
    ) -> FittedPdf:
        calls.append(([sheet.hero for sheet in sheets], settings, info))
        return FittedPdf(b"%PDF fake", 2, 9)

    monkeypatch.setattr(services, "load_weasyprint", lambda: None)
    monkeypatch.setattr(services, "fit_pdf", fake_fit)
    monkeypatch.setattr(services, "today", lambda: dt.date(2026, 11, 25))
    settings = services.pdf_settings()
    result = services.export_pdf(clean_deck, settings)
    info = PrintInfo("Gravy", "Gravy Bones", dt.date(2026, 11, 25))
    assert calls == [(["Bravo"], settings, info)]
    assert settings.needs_attention is False
    assert result == export_views.ExportResult(
        pdf=b"%PDF fake",
        file_name="Gravy - matchup notes.pdf",
        summary="PDF ready: 2 pages, text at 9 pt (base size).",
    )


def test_export_pdf_prints_labels(
    monkeypatch: pytest.MonkeyPatch,
    clean_library: services.Library,
    clean_deck: int,
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    services.create_matchup(clean_deck, DORI_NAME)
    own = clean_decklist(clean_library.cards).hero.name
    with get_session(clean_library.engine) as session:
        repo.set_hero_nicknames(
            session, HeroNicknames({BRAVO_NAME: "Showman", own: "Captain"})
        )
        session.commit()
    calls: list[tuple[list[str], str]] = []

    def fake_fit(
        sheets: tuple[MatchupSheet, ...], _settings: PdfSettings, info: PrintInfo
    ) -> FittedPdf:
        calls.append(([sheet.hero for sheet in sheets], info.hero))
        return FittedPdf(b"%PDF fake", 1, 10)

    monkeypatch.setattr(services, "load_weasyprint", lambda: None)
    monkeypatch.setattr(services, "fit_pdf", fake_fit)
    services.export_pdf(clean_deck, services.pdf_settings())
    assert calls == [(["Dorinthea", "Showman"], "Captain")]


def test_export_pdf_prints_stat_tags(
    monkeypatch: pytest.MonkeyPatch,
    clean_library: services.Library,
    clean_deck: int,
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    with get_session(clean_library.engine) as session:
        deck = repo.get_deck(session, clean_deck)
        plans.save_stat_tags(session, deck, ("type:action", "kw:arcane-barrier"))
        session.commit()
    printed: list[tuple[MatchupSheet, ...]] = []

    def fake_fit(sheets: tuple[MatchupSheet, ...], *_args: object) -> FittedPdf:
        printed.append(sheets)
        return FittedPdf(b"%PDF fake", 1, 10)

    monkeypatch.setattr(services, "load_weasyprint", lambda: None)
    monkeypatch.setattr(services, "fit_pdf", fake_fit)
    result = services.export_pdf(clean_deck, services.pdf_settings())
    assert result.stat_tags == ("type:action", "kw:arcane-barrier")
    ((sheet,),) = printed
    assert [(s.label, s.count, s.percent) for s in sheet.stats] == [
        ("action", 60, 100),
        ("arcane barrier", 0, None),
    ]


def _picked(deck_id: int) -> list[str]:
    view = services.stats_view(deck_id)
    assert view is not None
    return [row.tag for row in view.rows]


def test_add_move_remove_stat_tag_saves_order(
    clean_library: services.Library, clean_deck: int
) -> None:
    for tag in ("type:action", "pitch:1", "kw:arcane-barrier"):
        services.add_stat_tag(clean_deck, tag)
    assert _picked(clean_deck) == ["type:action", "pitch:1", "kw:arcane-barrier"]
    services.move_stat_tag(clean_deck, "kw:arcane-barrier", 0)
    assert _picked(clean_deck) == ["kw:arcane-barrier", "type:action", "pitch:1"]
    services.remove_stat_tag(clean_deck, "type:action")
    assert _picked(clean_deck) == ["kw:arcane-barrier", "pitch:1"]


def test_add_stat_tag_refuses_duplicate(
    clean_library: services.Library, clean_deck: int
) -> None:
    services.add_stat_tag(clean_deck, "pitch:1")
    with pytest.raises(ValueError, match="listed twice"):
        services.add_stat_tag(clean_deck, "pitch:1")
    assert _picked(clean_deck) == ["pitch:1"]


def test_add_stat_tag_refuses_numbered_total_form(
    clean_library: services.Library, clean_deck: int
) -> None:
    with pytest.raises(ValueError, match="not offered"):
        services.add_stat_tag(clean_deck, "kw:arcane-barrier-1")
    assert _picked(clean_deck) == []


def test_stats_view_none_for_unreadable_decklist(
    monkeypatch: pytest.MonkeyPatch,
    library: services.Library,
    text_export: Callable[..., str],
    db: CardDatabase,
) -> None:
    deck_id = import_new(text_export())
    assert services.stats_view(deck_id) is not None
    fewer = CardDatabase(
        {c.key: c for c in db if c.key != DORINTHEA}, version=db.version
    )
    monkeypatch.setattr(
        services, "library", lambda: services.Library(library.engine, fewer)
    )
    assert services.stats_view(deck_id) is None


def test_export_pdf_nothing_to_print(
    library: services.Library, matchup_deck: int
) -> None:
    with pytest.raises(ValueError, match="No matchups to print yet"):
        services.export_pdf(matchup_deck, PdfSettings.defaults())


def test_export_pdf_without_pango_raises_readable_error(
    monkeypatch: pytest.MonkeyPatch,
    library: services.Library,
    matchup_deck: int,
) -> None:
    def missing() -> None:
        msg = "cannot load library"
        raise OSError(msg)

    services.create_matchup(matchup_deck, BRAVO_NAME)
    monkeypatch.setattr(services, "load_weasyprint", missing)
    with pytest.raises(services.PdfUnavailableError) as raised:
        services.export_pdf(matchup_deck, PdfSettings.defaults())
    assert str(raised.value) == services.PDF_UNAVAILABLE_MESSAGE
    assert isinstance(raised.value.__cause__, OSError)


def test_export_pdf_other_oserror_not_wrapped(
    monkeypatch: pytest.MonkeyPatch,
    library: services.Library,
    matchup_deck: int,
) -> None:
    error = OSError("no font")

    def failing(*_args: object) -> FittedPdf:
        raise error

    services.create_matchup(matchup_deck, BRAVO_NAME)
    monkeypatch.setattr(services, "load_weasyprint", lambda: None)
    monkeypatch.setattr(services, "fit_pdf", failing)
    with pytest.raises(OSError, match="no font") as raised:
        services.export_pdf(matchup_deck, PdfSettings.defaults())
    assert raised.value is error


def lose_cards(
    monkeypatch: pytest.MonkeyPatch, library: services.Library, *keys: CardKey
) -> None:
    """Switch the services to card data without ``keys`` (same version)."""
    cards = CardDatabase(
        {c.key: c for c in library.cards if c.key not in keys},
        version=library.cards.version,
    )
    monkeypatch.setattr(
        services, "library", lambda: services.Library(library.engine, cards)
    )


def test_deck_view_shows_a_missing_card_as_an_error(
    monkeypatch: pytest.MonkeyPatch,
    library: services.Library,
    text_export: Callable[..., str],
) -> None:
    deck_id = import_new(text_export())
    whole = services.deck_view(deck_id)
    lose_cards(monkeypatch, library, SINK)
    view = services.deck_view(deck_id)
    assert view.problem is None
    (error,) = [f for f in view.flags or () if f.code == repo.CARD_NOT_IN_DATA]
    assert error.message.startswith(
        "Sink Below (red): 3 copies in the main deck are not in the card data "
        "sample-1 and are left out."
    )
    assert view.zones != whole.zones


def test_tags_and_matchups_tabs_work_with_a_missing_card(
    monkeypatch: pytest.MonkeyPatch,
    clean_library: services.Library,
    clean_deck: int,
) -> None:
    gone = FILLERS[0]
    services.set_role_tags(clean_deck, gone, ["slow"])
    services.set_core(clean_deck, gone, locked=True)
    services.create_matchup(clean_deck, BRAVO_NAME)
    lose_cards(monkeypatch, clean_library, gone)
    tags = services.tags_view(clean_deck)
    assert tags is not None
    assert gone not in {row.key for row in tags.rows}
    services.set_role_tags(clean_deck, FILLERS[1], ["fast"])
    services.rename_role_tag(clean_deck, "slow", "slower")
    assert services.editor_options(clean_deck, None).deck_cards
    assert services.rules_tab(clean_deck) == []
    assert services.stats_view(clean_deck) is not None
    tab = services.matchups_tab(clean_deck)
    assert tab is not None
    (row,) = tab.rows
    assert row.status is MatchupStatus.NEEDS_ATTENTION
    page = services.matchup_page(clean_deck, pk(BRAVO_NAME))
    assert page is not None
    assert page.flags is not None
    assert any(str(gone) in flag.message for flag in page.flags.open)
    export = services.export_view(clean_deck)
    assert export is not None
    assert export.matchups == 1
    monkeypatch.setattr(services, "library", lambda: clean_library)
    back = services.tags_view(clean_deck)
    assert back is not None
    returned = next(row for row in back.rows if row.key == gone)
    assert returned.roles == ("slower",)
    assert returned.core


def test_matchups_tab_with_a_hero_gone_from_the_card_data(
    monkeypatch: pytest.MonkeyPatch,
    clean_library: services.Library,
    clean_deck: int,
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    services.create_matchup(clean_deck, DORI_NAME)
    lose_cards(monkeypatch, clean_library, CardKey(BRAVO_NAME))
    tab = services.matchups_tab(clean_deck)
    assert tab is not None
    bravo, dori = tab.rows
    assert dori.status is MatchupStatus.READY
    assert bravo.status is MatchupStatus.NEEDS_ATTENTION
    assert bravo.reasons == ("1 error",)
    page = services.matchup_page(clean_deck, pk(BRAVO_NAME))
    assert page is not None
    assert page.flags is not None
    (flag,) = page.flags.open
    assert flag.message == f"{BRAVO_NAME} is not in the card data sample-1"


def test_matchup_rules_of_a_hero_gone_from_the_card_data(
    monkeypatch: pytest.MonkeyPatch,
    session: Session,
    clean_library: services.Library,
    clean_deck: int,
) -> None:
    bravo = CardKey(BRAVO_NAME)
    services.create_matchup(clean_deck, BRAVO_NAME)
    services.add_opponent_tag(clean_deck, "aggro", [BRAVO_NAME])
    action = AddCut(key=FILLERS[0], delta=-1)
    ids = [f"00000000-0000-4000-8000-0000000000c{n}" for n in range(3)]
    rules = (
        Rule(id=ids[0], scope=HeroScope(hero=bravo), actions=(action,), priority=0),
        Rule(
            id=ids[1],
            scope=GENERAL,
            condition=Condition(opponent_tags=frozenset({"aggro"})),
            actions=(action,),
            priority=0,
        ),
        Rule(
            id=ids[2],
            scope=GENERAL,
            condition=Condition(classes_talents=frozenset({"guardian"})),
            actions=(action,),
            priority=1,
        ),
    )
    deck = repo.get_deck(session, clean_deck)
    for rule in rules:
        plans.save_rule(session, deck, rule)
    session.commit()
    lose_cards(monkeypatch, clean_library, bravo)
    view = services.matchup_rules(clean_deck, pk(BRAVO_NAME))
    assert [row.rule_id for row in view.hero_rules] == [ids[0]]
    assert [row.rule_id for row in view.general] == [ids[1]]
    assert view.general_total == 2


def test_export_with_a_gone_hero_matchup(
    monkeypatch: pytest.MonkeyPatch,
    clean_library: services.Library,
    clean_deck: int,
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    services.create_matchup(clean_deck, DORI_NAME)
    lose_cards(monkeypatch, clean_library, CardKey(BRAVO_NAME))
    printed: list[str] = []

    def fake_fit(sheets: tuple[MatchupSheet, ...], *_args: object) -> FittedPdf:
        printed.extend(sheet.hero for sheet in sheets)
        return FittedPdf(b"%PDF fake", 1, 8.75)

    monkeypatch.setattr(services, "load_weasyprint", lambda: None)
    monkeypatch.setattr(services, "fit_pdf", fake_fit)
    view = services.export_view(clean_deck)
    assert view is not None
    assert view.matchups == 1
    assert view.left_out == (LeftOut(BRAVO_NAME, "not in the card data"),)
    assert export_views.left_out_caption(view) == (
        "Matchups against a hero who is not in the card data, or not legal or "
        "banned in Classic Constructed, don't print."
    )
    services.export_pdf(clean_deck, PdfSettings.defaults())
    assert printed == ["Dorinthea"]
