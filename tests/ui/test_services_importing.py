"""Tests of the importing services: the import flow and the matchup import."""

import dataclasses
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.changes.matchup_import import (
    HeroAnswer,
    MatchupImportError,
)
from fab_sideboard_companion.changes.sync_stage import FormatNeededError, StaleSyncError
from fab_sideboard_companion.changes.sync_target import NEW_DECK, DeckChoice, SyncTarget
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format, PdfSplitMode, Pitch
from fab_sideboard_companion.importers import ImportFailedError
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.db import get_session
from fab_sideboard_companion.ui import services
from fab_sideboard_companion.ui.models import DroppedFile
from tests.ui.services_helpers import LINK, SINK, import_new

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy import Engine

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.importers import ParsedExports
    from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup


FABRARY = Path(__file__).parents[1] / "fixtures" / "fabrary"


# --- Import flow -------------------------------------------------------------------


def test_new_deck_then_unchanged_resync(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    assert services.list_decks() == []
    parsed = services.parse_inputs(text_export(), None)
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
    again = services.parse_inputs(text_export(), None)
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
    parsed = services.parse_inputs(None, DroppedFile("cindra.pdf", len(data), data))
    inferred = services.stage_sync(parsed, NEW_DECK, fmt=Format.CC)
    assert inferred.split_mode is PdfSplitMode.INFER
    staged = services.stage_sync(parsed, NEW_DECK, PdfSplitMode.KEEP, fmt=Format.CC)
    assert staged.split_mode is PdfSplitMode.INFER  # a new deck has no choice


def test_confirm_twice_is_stale(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    staged = services.stage_sync(services.parse_inputs(text_export(), None), NEW_DECK)
    services.confirm_sync(staged)
    with pytest.raises(StaleSyncError):
        services.confirm_sync(staged)
    assert len(services.list_decks()) == 1


def test_choice_offers_same_hero_decks(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    first = import_new(text_export())
    unlinked = text_export().split("\nSee the full")[0]
    parsed = services.parse_inputs(unlinked, None)
    choice = services.pick_target(parsed, first)
    assert isinstance(choice, DeckChoice)
    assert choice.preselected == SyncTarget(first)
    assert [o.deck_name for o in choice.deck_options] == ["Test deck"]


def test_dropped_text_file_is_the_card_list_txt(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    data = text_export().encode()
    parsed = services.parse_inputs(None, DroppedFile("deck.txt", len(data), data))
    assert parsed.text is not None
    assert parsed.pdf is None


def test_dropped_file_over_two_megabytes_is_refused_unread(
    library: services.core.Library,
) -> None:
    big = DroppedFile("scan.pdf", 3 * 1024 * 1024, b"")
    message = services.too_big(big)
    assert message is not None
    assert "scan.pdf is 3.0 MB" in message
    assert "at most 2 MB" in message
    assert (
        services.too_big(DroppedFile("a.pdf", services.MAX_UPLOAD_BYTES, b"")) is None
    )
    with pytest.raises(ImportFailedError, match="at most 2 MB"):
        services.parse_inputs("", big)


def test_bad_text_fails_with_the_line(library: services.core.Library) -> None:
    with pytest.raises(ImportFailedError) as caught:
        services.parse_inputs("Name: x\nHero: Nobody At All\n", None)
    assert caught.value.reason.startswith("The card list txt can't be imported")


# --- Dropped files -------------------------------------------------------------------


@pytest.mark.slow
def test_dropped_dot_style_pdf_parses(
    monkeypatch: pytest.MonkeyPatch, engine: Engine, pdf_card_db: CardDatabase
) -> None:
    """A PDF with pitch dots reads like one with color words (M1 check)."""
    found = services.core.Library(engine, pdf_card_db)
    monkeypatch.setattr(services.core, "library", lambda: found)
    data = (FABRARY / "cindra_dots.pdf").read_bytes()
    parsed = services.parse_inputs(None, DroppedFile("cindra.pdf", len(data), data))
    assert parsed.pdf is not None
    assert parsed.hero_key == CardKey("Cindra, Dracai of Retribution")
    keys = {change.key for m in parsed.pdf.matchups for change in m.changes}
    assert CardKey("Breaking Point", Pitch.RED) in keys


@pytest.mark.slow
def test_dropped_pdf_with_name_images_parses(
    monkeypatch: pytest.MonkeyPatch, engine: Engine, pdf_card_db: CardDatabase
) -> None:
    """Names the PDF prints as images are read with OCR (M1 check)."""
    found = services.core.Library(engine, pdf_card_db)
    monkeypatch.setattr(services.core, "library", lambda: found)
    data = (FABRARY / "name_images.pdf").read_bytes()
    parsed = services.parse_inputs(None, DroppedFile("names.pdf", len(data), data))
    assert parsed.pdf is not None
    staged = services.stage_sync(parsed, NEW_DECK, fmt=Format.CC)
    assert staged.decklist.main[CardKey("Riches of Trōpal-Dhani", Pitch.YELLOW)] == 1


# --- Matchup import (#18) -------------------------------------------------------


def test_matchup_import_through_the_services(
    library: services.core.Library,
    matchup_deck: int,
    matchup_pdf: Callable[..., ParsedExports],
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    swap = ((+1, SINK), (-1, CardKey("Blood on Her Hands", Pitch.YELLOW)))
    parsed = matchup_pdf(
        matchup_block("Bravo", *swap, note="Keep it."), matchup_block("Aggro", *swap)
    )
    assert services.deck_name(matchup_deck) == "Dori"
    assert services.deck_format(matchup_deck) is Format.CC
    staged = services.stage_matchup_import(matchup_deck, parsed)
    view = services.matchup_import_view(staged, {1: HeroAnswer()}, {})
    assert view.import_count == 1
    result = services.confirm_matchup_import(staged, {1: HeroAnswer()}, {})
    assert [plan.hero.name for plan in result.created] == ["Bravo, Star of the Show"]
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, matchup_deck)
        found = [m.fabrary_name for m in plans.list_matchups(session, deck)]
    assert found == ["Bravo"]
    again = services.stage_matchup_import(matchup_deck, parsed)
    assert [item.name for item in again.skipped] == ["Bravo"]
    assert services.matchup_import_view(again, {1: HeroAnswer()}, {}).import_count == 0


def test_matchup_import_of_another_hero_is_refused(
    library: services.core.Library,
    matchup_deck: int,
    matchup_pdf: Callable[..., ParsedExports],
) -> None:
    other = CardKey("Kayo, Armed and Dangerous")
    parsed = dataclasses.replace(matchup_pdf(), hero_key=other)
    with pytest.raises(MatchupImportError):
        services.stage_matchup_import(matchup_deck, parsed)


def test_matchup_import_of_a_deleted_deck(library: services.core.Library) -> None:
    with pytest.raises(repo.DeckNotFoundError):
        services.deck_name(999)
