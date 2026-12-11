"""Tests of the importing services: the import flow and the matchup import."""

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.changes import matchup_inbox, review
from fab_sideboard_companion.changes.sync_stage import FormatNeededError, StaleSyncError
from fab_sideboard_companion.changes.sync_target import NEW_DECK, DeckChoice, SyncTarget
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format, PdfSplitMode, Pitch
from fab_sideboard_companion.importers import ImportFailedError, InputKind
from fab_sideboard_companion.importers.fabrary.deck import UnsidedReport
from fab_sideboard_companion.services.import_box import ImportItem
from fab_sideboard_companion.services.views.models import DroppedFile
from fab_sideboard_companion.store import fabrary_inbox, pending, plans, repo
from fab_sideboard_companion.store.db import get_session
from fab_sideboard_companion.store.fabrary_inbox import StoredEntry
from tests.services.services_helpers import LINK, SINK, import_new

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Callable

    from sqlalchemy import Engine
    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.changes.sync_stage import StagedChange
    from fab_sideboard_companion.importers import ParsedExports
    from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup


FABRARY = Path(__file__).parents[1] / "fixtures" / "fabrary"


# --- Import flow -------------------------------------------------------------------


def test_new_deck_then_unchanged_resync(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    assert services.list_decks() == []
    parsed = services.importing.parse_inputs(text_export(), None)
    assert services.pick_target(parsed, None) == NEW_DECK
    summary = services.parsed_summary(parsed)
    assert (summary.name, summary.format, summary.deck_link) == (
        "Test deck",
        Format.CC,
        LINK,
    )
    staged = services.stage_sync(parsed, NEW_DECK)
    diff = services.review_diff(staged, staged.decklist)
    assert len(diff.added) == 5
    assert not staged.is_empty
    result = services.confirm_sync(staged)
    assert (result.deck_name, result.is_new, result.version_added) == (
        "Test deck",
        True,
        True,
    )
    (summary_row,) = services.list_decks()
    assert (summary_row.deck_id, summary_row.name, summary_row.hero) == (
        result.deck_id,
        "Test deck",
        "Dorinthea Ironsong",
    )
    again = services.importing.parse_inputs(text_export(), None)
    target = services.pick_target(again, None)
    assert isinstance(target, SyncTarget)
    assert target == SyncTarget(result.deck_id)
    restaged = services.stage_sync(again, target)
    assert restaged.is_empty
    done = services.confirm_sync(restaged)
    assert not done.is_new
    assert not done.version_added


def test_pdf_only_open_format_stages_with_the_pick(
    library: services.core.Library, matchup_pdf: Callable[..., ParsedExports]
) -> None:
    parsed = matchup_pdf()
    assert parsed.format_options == (Format.CC, Format.LL)
    summary = services.parsed_summary(parsed)
    assert (summary.format, summary.stated_format) == (None, None)
    with pytest.raises(FormatNeededError):
        services.stage_sync(parsed, NEW_DECK)
    staged = services.stage_sync(parsed, NEW_DECK, fmt=Format.LL)
    assert staged.format is Format.LL


@pytest.mark.slow
def test_stage_sync_passes_split_mode(
    monkeypatch: pytest.MonkeyPatch, engine: Engine, pdf_card_db: CardDatabase
) -> None:
    found = services.core.Library(engine, pdf_card_db)
    monkeypatch.setattr(services.core, "library", lambda: found)
    data = (FABRARY / "cindra_dots.pdf").read_bytes()
    parsed = services.importing.parse_inputs(
        None, DroppedFile("cindra.pdf", len(data), data)
    )
    inferred = services.stage_sync(parsed, NEW_DECK, fmt=Format.CC)
    assert inferred.split_mode is PdfSplitMode.INFER
    staged = services.stage_sync(parsed, NEW_DECK, PdfSplitMode.KEEP, fmt=Format.CC)
    assert staged.split_mode is PdfSplitMode.INFER  # a new deck has no choice


def test_import_reports_unsided_cards(
    library: services.core.Library,
    matchup_pdf: Callable[..., ParsedExports],
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    """The matchup gives a default of 5, but 6 deck cards look like main."""
    steelblade = CardKey("Glistening Steelblade", Pitch.YELLOW)
    blood = CardKey("Blood on Her Hands", Pitch.YELLOW)
    hala = CardKey("Hala Goldenhelm")
    parsed = matchup_pdf(matchup_block("Kano", (+2, SINK), (-2, steelblade), size=5))
    staged = services.stage_sync(parsed, NEW_DECK, fmt=Format.CC)
    confirmed = services.confirm_sync(staged, parsed=parsed)
    assert confirmed.unsided == UnsidedReport(1, 5, ((blood, 2), (hala, 1)))
    main = services.stage_edit(confirmed.deck_id).decklist.main
    assert (main[blood], main[hala]) == (2, 1)


def test_confirm_twice_is_stale(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    staged = services.stage_sync(
        services.importing.parse_inputs(text_export(), None), NEW_DECK
    )
    services.confirm_sync(staged)
    with pytest.raises(StaleSyncError):
        services.confirm_sync(staged)
    assert len(services.list_decks()) == 1


def test_choice_offers_same_hero_decks(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    first = import_new(text_export())
    unlinked = text_export().split("\nSee the full")[0]
    parsed = services.importing.parse_inputs(unlinked, None)
    choice = services.pick_target(parsed, first)
    assert isinstance(choice, DeckChoice)
    assert choice.preselected == SyncTarget(first)
    assert [o.deck_name for o in choice.deck_options] == ["Test deck"]


def test_dropped_text_file_is_the_card_list_txt(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    data = text_export().encode()
    parsed = services.importing.parse_inputs(
        None, DroppedFile("deck.txt", len(data), data)
    )
    assert parsed.text is not None
    assert parsed.pdf is None


def test_parse_items_passes_pdf_file_name(
    monkeypatch: pytest.MonkeyPatch, library: services.core.Library
) -> None:
    """Only the PDF's file name is passed on; pasted text has none."""
    calls: list[dict[str, object]] = []

    def capture(_cards: object, *_inputs: object, **kwargs: object) -> None:
        calls.append(kwargs)

    monkeypatch.setattr(services.importing, "parse_export_inputs", capture)
    pasted = ImportItem(InputKind.TEXT, None, 4, "text")
    dropped = ImportItem(InputKind.PDF, "Test Deck deck list.pdf", 5, b"%PDF-")
    services.importing.parse_items((pasted, dropped))
    services.importing.parse_items((pasted,))
    assert calls == [
        {"pdf_file_name": "Test Deck deck list.pdf"},
        {"pdf_file_name": None},
    ]


def test_dropped_file_over_two_megabytes_is_refused_unread(
    library: services.core.Library,
) -> None:
    big = DroppedFile("scan.pdf", 3 * 1024 * 1024, b"")
    message = services.importing.too_big(big)
    assert message is not None
    assert "scan.pdf is 3.0 MB" in message
    assert "at most 2 MB" in message
    assert (
        services.importing.too_big(DroppedFile("a.pdf", services.MAX_UPLOAD_BYTES, b""))
        is None
    )
    with pytest.raises(ImportFailedError, match="at most 2 MB"):
        services.importing.parse_inputs("", big)


def test_bad_text_fails_with_the_line(library: services.core.Library) -> None:
    with pytest.raises(ImportFailedError) as caught:
        services.importing.parse_inputs("Name: x\nHero: Nobody At All\n", None)
    assert caught.value.reason.startswith("The card list txt can't be imported")


# --- Dropped files -------------------------------------------------------------------


@pytest.mark.slow
def test_dropped_dot_style_pdf_parses(
    monkeypatch: pytest.MonkeyPatch, engine: Engine, pdf_card_db: CardDatabase
) -> None:
    """A PDF with pitch dots reads like one with color words."""
    found = services.core.Library(engine, pdf_card_db)
    monkeypatch.setattr(services.core, "library", lambda: found)
    data = (FABRARY / "cindra_dots.pdf").read_bytes()
    parsed = services.importing.parse_inputs(
        None, DroppedFile("cindra.pdf", len(data), data)
    )
    assert parsed.pdf is not None
    assert parsed.hero_key == CardKey("Cindra, Dracai of Retribution")
    keys = {change.key for m in parsed.pdf.matchups for change in m.changes}
    assert CardKey("Breaking Point", Pitch.RED) in keys


@pytest.mark.slow
def test_dropped_pdf_with_name_images_parses(
    monkeypatch: pytest.MonkeyPatch, engine: Engine, pdf_card_db: CardDatabase
) -> None:
    """Names the PDF prints as images are read with OCR."""
    found = services.core.Library(engine, pdf_card_db)
    monkeypatch.setattr(services.core, "library", lambda: found)
    data = (FABRARY / "name_images.pdf").read_bytes()
    parsed = services.importing.parse_inputs(
        None, DroppedFile("names.pdf", len(data), data)
    )
    assert parsed.pdf is not None
    staged = services.stage_sync(parsed, NEW_DECK, fmt=Format.CC)
    assert staged.decklist.main[CardKey("Riches of Trōpal-Dhani", Pitch.YELLOW)] == 1


# --- Matchup import -------------------------------------------------------------


def test_every_matchup_imports_through_the_services(
    library: services.core.Library,
    matchup_deck: int,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    swap = ((+1, SINK), (-1, CardKey("Blood on Her Hands", Pitch.YELLOW)))
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, matchup_deck)
        matchup_inbox.hold(
            session,
            deck,
            [
                matchup_block("Bravo", *swap, note="Keep it."),
                matchup_block("Aggro", *swap),
            ],
        )
        result = matchup_inbox.release_held(session, library.cards, deck)
        session.commit()
    assert result is not None
    assert [str(plan.hero) for plan in result.created] == [
        "Bravo, Star of the Show",
        "Aggro",
    ]


def test_release_waiting(
    library: services.core.Library,
    matchup_deck: int,
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    """Rows of the old inbox import at app start; a pending review holds them."""
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, matchup_deck)
        entry = StoredEntry("Aggro", matchup_block("Aggro").model_dump_json())
        fabrary_inbox.put(session, deck, entry)
        pending.save_pending(session, deck, "{}")
        session.commit()
    services.release_waiting()
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, matchup_deck)
        assert plans.list_matchups(session, deck) == []
        pending.delete_pending(session, deck)
        session.commit()
    services.release_waiting()
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, matchup_deck)
        assert [m.fabrary_name for m in plans.list_matchups(session, deck)] == ["Aggro"]
        assert fabrary_inbox.list_entries(session, deck) == []


def test_matchup_import_of_a_deleted_deck(library: services.core.Library) -> None:
    with pytest.raises(repo.DeckNotFoundError):
        services.importing.deck_name(999)


# --- Default loadout pick ----------------------------------------------------------

TALISHAR = CardKey("Talishar, the Lost Prince")
PARRY = CardKey("Parry Blade")
OVERFLOW = "1x Talishar, the Lost Prince\n1x Parry Blade"


def test_picked_loadout_warns(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    """An import whose equipment overflows picks the default loadout and says so."""
    parsed = services.importing.parse_inputs(text_export(arena=OVERFLOW), None)
    staged = services.stage_sync(parsed, NEW_DECK)
    confirmed = services.confirm_sync(staged, parsed=parsed)
    assert confirmed.loadout_warning is not None
    assert "hands: Parry Blade (left out: Talishar, the Lost Prince)" in (
        confirmed.loadout_warning
    )
    assert services.deck_view(confirmed.deck_id).loadout_pick is None
    assert services.stage_edit(confirmed.deck_id).kept_choice == {PARRY: 1}


def test_picked_loadout_warning_reaches_the_review(
    library: services.core.Library,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The pick's warning is among the sync's warnings, which a pending review shows."""
    seen: list[StagedChange] = []
    submit = review.submit_sync

    def spy(
        session: Session,
        database: CardDatabase,
        staged: StagedChange,
        answers: review.Answers,
        *,
        today: dt.date,
    ) -> review.Applied | review.Pending:
        seen.append(staged)
        return submit(session, database, staged, answers, today=today)

    monkeypatch.setattr(review, "submit_sync", spy)
    parsed = services.importing.parse_inputs(text_export(arena=OVERFLOW), None)
    confirmed = services.confirm_sync(
        services.stage_sync(parsed, NEW_DECK), parsed=parsed
    )
    assert confirmed.loadout_warning is not None
    (staged,) = seen
    assert staged.export is not None
    assert confirmed.loadout_warning in staged.export.warnings


def test_own_loadout_pick_wins(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    """The user's pick, now or stored, is never replaced by the import's."""
    parsed = services.importing.parse_inputs(text_export(arena=OVERFLOW), None)
    staged = services.stage_sync(parsed, NEW_DECK)
    own = services.confirm_sync(staged, loadout_choice={TALISHAR: 1}, parsed=parsed)
    assert own.loadout_warning is None
    again = services.stage_sync(parsed, SyncTarget(own.deck_id))
    resynced = services.confirm_sync(again, parsed=parsed)
    assert resynced.loadout_warning is None
    assert services.stage_edit(own.deck_id).kept_choice == {TALISHAR: 1}


def test_without_exports_the_pick_stays_open(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    """Owner decision: only an import picks; a deck edit (no exports) still asks."""
    parsed = services.importing.parse_inputs(text_export(arena=OVERFLOW), None)
    confirmed = services.confirm_sync(services.stage_sync(parsed, NEW_DECK))
    assert confirmed.loadout_warning is None
    assert services.deck_view(confirmed.deck_id).loadout_pick is not None


@pytest.mark.slow
@pytest.mark.parametrize("name", ["deck1.pdf", "cindra_dots.pdf"])
def test_cc_fixtures_import_at_once(
    monkeypatch: pytest.MonkeyPatch,
    engine: Engine,
    pdf_card_db: CardDatabase,
    name: str,
) -> None:
    """Every matchup of a real PDF imports with the deck; nothing is left to answer."""
    found = services.core.Library(engine, pdf_card_db)
    monkeypatch.setattr(services.core, "library", lambda: found)
    data = (FABRARY / name).read_bytes()
    parsed = services.importing.parse_inputs(None, DroppedFile(name, len(data), data))
    assert parsed.pdf is not None
    staged = services.stage_sync(parsed, NEW_DECK, fmt=Format.CC)
    confirmed = services.confirm_sync(staged, parsed=parsed)
    assert not confirmed.pending
    assert confirmed.matchups is not None
    assert len(confirmed.matchups.created) == len(parsed.pdf.matchups)
    assert services.deck_view(confirmed.deck_id).loadout_pick is None
    with get_session(engine) as session:
        deck = repo.get_deck(session, confirmed.deck_id)
        assert fabrary_inbox.list_entries(session, deck) == []
