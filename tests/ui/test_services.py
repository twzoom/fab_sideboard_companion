"""Tests for the screens' door to the library (``ui/services/``)."""

import dataclasses
import datetime as dt
import hashlib
import importlib
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from sqlmodel import delete

from fab_sideboard_companion.cards import database as database_module
from fab_sideboard_companion.cards import overrides as overrides_module
from fab_sideboard_companion.cards.database import (
    CARD_FILE,
    HASH_FILE,
    LEGALITY_FILE,
    CardDatabase,
    card_data_version,
    hash_file_content,
)
from fab_sideboard_companion.changes.card_update import CardUpdateSummary, MovedDeck
from fab_sideboard_companion.changes.matchup_import import (
    HeroAnswer,
    MatchupImportError,
)
from fab_sideboard_companion.changes.sync_stage import (
    FormatNeededError,
    StaleSyncError,
)
from fab_sideboard_companion.changes.sync_target import (
    NEW_DECK,
    DeckChoice,
    SyncTarget,
)
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import (
    FlagLevel,
    Format,
    MatchupStatus,
    NoticeKind,
    PdfSplitMode,
    Pitch,
    PitchDisplay,
    PlanKind,
    TurnOrder,
)
from fab_sideboard_companion.domain.hero_names import (
    DEFAULT_HERO_NICKNAMES,
    HeroNicknames,
    NicknameError,
)
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.pitch_warning import (
    ColorWarning,
    PitchWarningSettings,
)
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    AddCut,
    ConcreteSwap,
    Condition,
    HeroScope,
    Rule,
    RulePair,
)
from fab_sideboard_companion.domain.targets import parse_target
from fab_sideboard_companion.formats.validate import (
    CARDS_UNRELEASED,
    DECKLIST_UNDER_MAX,
)
from fab_sideboard_companion.importers import ImportFailedError, ParsedExports
from fab_sideboard_companion.pdf.render import FittedPdf, PrintInfo
from fab_sideboard_companion.pdf.settings import PdfSettings
from fab_sideboard_companion.pdf.sheet import LeftOut
from fab_sideboard_companion.store import db as store_db
from fab_sideboard_companion.store import plans, repo, throwaway_db
from fab_sideboard_companion.store.db import get_session
from fab_sideboard_companion.store.models import DeckVersion
from fab_sideboard_companion.store.resolution import resolve_all
from fab_sideboard_companion.ui import (
    card_update_views,
    export_views,
    matchup_views,
    rule_views,
    services,
    views,
)
from fab_sideboard_companion.ui.models import ChoiceNeeded, DroppedFile, LoadoutView
from fab_sideboard_companion.ui.options import UsageError
from tests.factories import (
    FILLERS,
    FUTURE_DATE,
    FUTURE_HERO,
    SAMPLE_HERO,
    SIDE_FILLERS,
    SOON_DATE,
    SOON_HERO,
    SPARE_HEAD,
    UNDATED_HERO,
    clean_decklist,
    make_card,
    sage_decklist,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from types import SimpleNamespace

    from sqlalchemy import Engine
    from sqlmodel import Session

    from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup
    from fab_sideboard_companion.pdf.sheet import MatchupSheet

LINK = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
"""The placeholder deck link of the sample card list txt (``conftest``)."""
HERO = CardKey("Dorinthea Ironsong")
SINK = CardKey("Sink Below", Pitch.RED)
DORINTHEA = CardKey("Dorinthea Ironsong")
STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)
KAYO_NAME = "Kayo, Armed and Dangerous"
DORI_NAME = "Dorinthea Ironsong"
KANO_NAME = "Kano"
SCURV_NAME = "Scurv, Stowaway"
TALISHAR = CardKey("Talishar, the Lost Prince")
PARRY = CardKey("Parry Blade")
BALL = CardKey("Ball Breaker")
FABRARY = Path(__file__).parents[1] / "fixtures" / "fabrary"


def pk(hero: str) -> PlanKey:
    """Return the plain matchup's key."""
    return PlanKey(CardKey(hero))


def _sage_deck(library: services.Library) -> int:
    """Save the legal SAGE deck (``library`` is ``sage_library``); return its id."""
    with get_session(library.engine) as session:
        deck = repo.create_deck(
            session,
            name="Young",
            deck_format=Format.SAGE,
            decklist=sage_decklist(library.cards),
            card_db_version="sample-1",
        )
        session.commit()
        assert deck.id is not None
        return deck.id


def _banned(
    monkeypatch: pytest.MonkeyPatch,
    library: services.Library,
    hero: str,
    fmt: Format,
) -> None:
    """Ban ``hero`` in ``fmt``, as new card data could."""
    cards = {card.key: card for card in library.cards}
    key = CardKey(hero)
    banned = cards[key].banned | {fmt: True}
    cards[key] = cards[key].model_copy(update={"banned": banned})
    changed = CardDatabase(cards, version=library.cards.version)
    found = services.Library(library.engine, changed)
    monkeypatch.setattr(services, "library", lambda: found)


def import_new(text: str, **confirm: object) -> int:
    """Parse, stage as a new deck and confirm; return the deck id."""
    parsed = services.parse_inputs(text, None)
    staged = services.stage_sync(parsed, NEW_DECK)
    choice = confirm.get("loadout_choice")
    result = services.confirm_sync(
        staged, loadout_choice=choice if isinstance(choice, Counter) else None
    )
    assert result.is_new
    return result.deck_id


# --- Settings ----------------------------------------------------------------------


def test_pitch_display_setting(library: services.Library) -> None:
    assert services.pitch_display() is PitchDisplay.TEXT
    services.set_pitch_display(PitchDisplay.DOTS)
    assert services.pitch_display() is PitchDisplay.DOTS


def test_card_data_version(library: services.Library) -> None:
    assert services.card_data_version() == "sample-1"


# --- Import flow -------------------------------------------------------------------


def test_new_deck_then_unchanged_resync(
    library: services.Library, text_export: Callable[..., str]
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
    library: services.Library, matchup_pdf: Callable[..., ParsedExports]
) -> None:
    parsed = matchup_pdf()
    assert parsed.format_options == (Format.CC, Format.LL)
    summary = services.parsed_summary(parsed)
    assert (summary.format, summary.stated_format) == (None, None)
    with pytest.raises(FormatNeededError):
        services.stage_sync(parsed, NEW_DECK)
    staged = services.stage_sync(parsed, NEW_DECK, fmt=Format.LL)
    assert (staged.format, staged.format_options) == (Format.LL, parsed.format_options)


@pytest.mark.slow
def test_stage_sync_passes_split_mode(
    monkeypatch: pytest.MonkeyPatch, engine: Engine, pdf_card_db: CardDatabase
) -> None:
    found = services.Library(engine, pdf_card_db)
    monkeypatch.setattr(services, "library", lambda: found)
    data = (FABRARY / "cindra_dots.pdf").read_bytes()
    parsed = services.parse_inputs(None, DroppedFile("cindra.pdf", len(data), data))
    inferred = services.stage_sync(parsed, NEW_DECK, fmt=Format.CC)
    assert inferred.split_mode is PdfSplitMode.INFER
    staged = services.stage_sync(parsed, NEW_DECK, PdfSplitMode.KEEP, fmt=Format.CC)
    assert staged.split_mode is PdfSplitMode.INFER  # a new deck has no choice


def test_list_decks_carries_the_modified_time(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    import_new(text_export())
    (row,) = services.list_decks()
    assert row.modified_at.tzinfo is not None
    assert row.modified.startswith("today, ")
    assert row.caption.endswith(f"modified {row.modified}")


def test_rename_deck(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    before = services.deck_view(deck_id).modified_at
    assert services.rename_deck(deck_id, "  Kano Aggro (old list)  ") == (
        "Kano Aggro (old list)"
    )
    view = services.deck_view(deck_id)
    assert view.name == "Kano Aggro (old list)"
    assert view.fabrary_name == "Test deck"  # Fabrary's name is not touched
    assert view.modified_at >= before
    # A name another deck has is fine.
    other = import_new(text_export(name="Other").split("\nSee the full")[0])
    assert services.rename_deck(other, "Kano Aggro (old list)")


def test_rename_deck_refuses_blank(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    for blank in ("", "   "):
        with pytest.raises(ValueError, match="can't be blank"):
            services.rename_deck(deck_id, blank)
    assert services.deck_view(deck_id).name == "Test deck"
    with pytest.raises(repo.DeckNotFoundError):
        services.rename_deck(deck_id + 99, "X")


def test_confirm_twice_is_stale(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    staged = services.stage_sync(services.parse_inputs(text_export(), None), NEW_DECK)
    services.confirm_sync(staged)
    with pytest.raises(StaleSyncError):
        services.confirm_sync(staged)
    assert len(services.list_decks()) == 1


def test_choice_offers_same_hero_decks(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    first = import_new(text_export())
    unlinked = text_export().split("\nSee the full")[0]
    parsed = services.parse_inputs(unlinked, None)
    choice = services.pick_target(parsed, first)
    assert isinstance(choice, DeckChoice)
    assert choice.preselected == SyncTarget(first)
    assert [o.deck_name for o in choice.deck_options] == ["Test deck"]


def test_dropped_text_file_is_the_card_list_txt(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    data = text_export().encode()
    parsed = services.parse_inputs(None, DroppedFile("deck.txt", len(data), data))
    assert parsed.text is not None
    assert parsed.pdf is None


def test_dropped_file_over_two_megabytes_is_refused_unread(
    library: services.Library,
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


def test_bad_text_fails_with_the_line(library: services.Library) -> None:
    with pytest.raises(ImportFailedError) as caught:
        services.parse_inputs("Name: x\nHero: Nobody At All\n", None)
    assert caught.value.reason.startswith("The card list txt can't be imported")


# --- Deck page -----------------------------------------------------------------------


def test_deck_view(library: services.Library, text_export: Callable[..., str]) -> None:
    deck_id = import_new(text_export())
    view = services.deck_view(deck_id)
    assert (view.name, view.hero, view.format, view.link) == (
        "Test deck",
        "Dorinthea Ironsong",
        Format.CC,
        LINK,
    )
    assert (view.turn_order, view.card_db_version) == ("second", "sample-1")
    assert view.split_mode is PdfSplitMode.KEEP
    assert [(m.label, m.value) for m in view.metrics] == [
        ("Decklist", 9),
        ("Main Cards", 9),
        ("Sideboard Cards", 0),
    ]
    assert [z.label for z in view.zones] == ["Main", "Main-deck equipment"]
    assert view.flags is not None
    codes = {flag.code for flag in view.flags}
    assert DECKLIST_UNDER_MAX in codes
    assert any(flag.level is FlagLevel.WARNING for flag in view.flags)
    assert isinstance(view.loadout, LoadoutView)
    assert view.loadout.lines[0].key == TALISHAR
    assert view.problem is None


def test_deck_checks_warn_about_cards_unreleased_on_the_system_date(
    library: services.Library,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deck_id = import_new(text_export())
    flags = services.deck_view(deck_id).flags
    assert flags is not None
    assert CARDS_UNRELEASED not in {flag.code for flag in flags}
    assert services.today() == dt.datetime.now().astimezone().date()
    monkeypatch.setattr(services, "today", lambda: dt.date(2000, 1, 1))
    flags = services.deck_view(deck_id).flags
    assert flags is not None
    (unreleased,) = [flag for flag in flags if flag.code == CARDS_UNRELEASED]
    assert unreleased.message.startswith("Not released yet: ")


def test_sage_deck_checks(sage_library: services.Library) -> None:
    deck_id = _sage_deck(sage_library)
    flags = services.deck_view(deck_id).flags
    (under,) = [flag for flag in flags if flag.code == DECKLIST_UNDER_MAX]
    assert "55" in under.message


def test_deck_view_when_the_card_data_moved_on(
    library: services.Library,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    text_export: Callable[..., str],
) -> None:
    deck_id = import_new(text_export())
    fewer = CardDatabase(
        {c.key: c for c in db if c.key != DORINTHEA}, version="sample-2"
    )
    monkeypatch.setattr(
        services, "library", lambda: services.Library(library.engine, fewer)
    )
    view = services.deck_view(deck_id)
    assert view.problem is not None
    assert "can't be read with the card data sample-2" in view.problem
    assert view.metrics == ()
    assert view.loadout is None


def test_split_mode_and_delete(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    services.set_pdf_split_mode(deck_id, PdfSplitMode.KEEP)
    assert services.deck_view(deck_id).split_mode is PdfSplitMode.KEEP
    assert services.delete_deck(deck_id) == "Test deck"
    assert services.list_decks() == []
    with pytest.raises(repo.DeckNotFoundError):
        services.deck_view(deck_id)
    with pytest.raises(repo.DeckNotFoundError):
        services.delete_deck(deck_id)


# --- Review helpers ----------------------------------------------------------------


def test_split_editor_helpers(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    staged = services.stage_sync(services.parse_inputs(text_export(), None), NEW_DECK)
    rows = services.split_rows(staged.decklist, staged.decklist)
    assert not any(row.differs for row in rows)
    assert services.split_counts(staged.decklist)[1] == 0
    assert [r.key for r in rows][-1] == SINK
    edited = services.with_side_edits(staged.decklist, {SINK: 1})
    assert edited.side_cards == Counter({SINK: 1})
    assert services.count_line(edited).startswith("Main Cards: 8 (7 deck cards")
    _, main, side = services.deck_counts(edited)
    assert (main.value, side.value) == (8, 1)
    confirmed = services.confirm_sync(staged, decklist=edited)
    assert services.deck_view(confirmed.deck_id).metrics[2].value == 1
    view = services.describe_loadout(edited, None)
    assert isinstance(view, LoadoutView)
    assert services.format_name(Format.SAGE) == "Silver Age"


def test_confirm_saves_worn_set(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    """Wearing a sideboard item moves one copy to main and saves the worn set."""
    text = text_export(arena="1x Parry Blade\n1x Ball Breaker")
    staged = services.stage_sync(services.parse_inputs(text, None), NEW_DECK)
    base = views.with_side(staged.decklist, library.cards, 1, {BALL: 1})
    assert base.side_equipment == Counter({BALL: 1})
    state = services.initial_worn(base, staged.kept_choice)
    assert state.worn == {PARRY: 1}
    hands = services.equipment_view(base, state).rows[0]
    ball = next(c for c in hands.chips if c.key == BALL)
    state = services.toggle(state, hands.group, ball, base)
    answer = services.loadout_answer(base, state, staged.kept_choice)
    assert answer.ready
    assert answer.decklist.default_loadout == Counter({PARRY: 1, BALL: 1})
    assert answer.decklist.side_equipment == Counter()
    confirmed = services.confirm_sync(
        staged,
        decklist=answer.decklist,
        loadout_choice=Counter(answer.choice) if answer.choice else None,
    )
    view = services.deck_view(confirmed.deck_id)
    assert isinstance(view.loadout, LoadoutView)
    assert {line.key for line in view.loadout.lines} >= {PARRY, BALL}
    equipment = next(z for z in view.zones if z.label == "Main-deck equipment")
    assert {line.key for line in equipment.lines} == {PARRY, BALL}


def test_saved_deck_loadout_rows(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    """The saved deck's rows: worn and side chips; a stale choice waits."""
    text = text_export(arena="1x Talishar, the Lost Prince\n1x Parry Blade")
    staged = services.stage_sync(services.parse_inputs(text, None), NEW_DECK)
    edited = views.with_side(staged.decklist, library.cards, 1, {PARRY: 1})
    deck_id = services.confirm_sync(staged, decklist=edited).deck_id
    saved = services.stage_edit(deck_id)
    state = services.initial_worn(saved.decklist, saved.kept_choice)
    hands = services.equipment_view(saved.decklist, state).rows[0]
    assert [(c.key, c.worn) for c in hands.chips] == [
        (PARRY, False),
        (TALISHAR, True),
    ]
    # Main equipment that overflows with a saved choice naming a card no longer
    # in it: the choice is stale and the contested items wait for a click.
    text = text_export(
        name="Stale", arena="1x Talishar, the Lost Prince\n1x Parry Blade"
    )
    staged = services.stage_sync(services.parse_inputs(text, None), NEW_DECK)
    deck_id = services.confirm_sync(staged, loadout_choice=Counter({PARRY: 1})).deck_id
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, deck_id)
        deck.default_loadout_choice = [["Ball Breaker", 0, 1]]
        session.commit()
    stale = services.deck_view(deck_id)
    assert isinstance(stale.loadout, ChoiceNeeded)
    assert stale.loadout.stale
    saved = services.stage_edit(deck_id)
    state = services.initial_worn(saved.decklist, saved.kept_choice)
    hands = services.equipment_view(saved.decklist, state).rows[0]
    assert hands.pending
    assert not any(c.worn for c in hands.chips)


# --- Startup -----------------------------------------------------------------------


def test_open_library_upgrades_once_per_file(tmp_path: Path) -> None:
    services._upgraded.clear()
    assert services.open_library() is None
    path = store_db.resolve_db_path()
    assert store_db.current_revision(path) == store_db.head_revision()
    assert services.open_library() is None


@pytest.mark.slow
def test_dropped_dot_style_pdf_parses(
    monkeypatch: pytest.MonkeyPatch, engine: Engine, pdf_card_db: CardDatabase
) -> None:
    """A PDF with pitch dots reads like one with color words (M1 check)."""
    found = services.Library(engine, pdf_card_db)
    monkeypatch.setattr(services, "library", lambda: found)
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
    found = services.Library(engine, pdf_card_db)
    monkeypatch.setattr(services, "library", lambda: found)
    data = (FABRARY / "name_images.pdf").read_bytes()
    parsed = services.parse_inputs(None, DroppedFile("names.pdf", len(data), data))
    assert parsed.pdf is not None
    staged = services.stage_sync(parsed, NEW_DECK, fmt=Format.CC)
    assert staged.decklist.main[CardKey("Riches of Trōpal-Dhani", Pitch.YELLOW)] == 1


@pytest.mark.slow
def test_library_holds_the_pinned_card_data(
    pinned_card_db: CardDatabase, tmp_path: Path
) -> None:
    found = services.library()
    assert found.cards.version == pinned_card_db.version
    assert services.library().cards is found.cards


def test_upgrade_backup_is_announced_once_per_process(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Every session sees the cached upgrade; only the first one toasts it."""
    backup = tmp_path / "library.db.20261113T000000Z.bak"
    monkeypatch.setattr(services, "upgrade_database", lambda _path: backup)
    services._upgraded.clear()
    services._announced.clear()
    assert services.upgrade_notice() == backup
    assert services.upgrade_notice() is None
    assert services.open_library() == backup
    services._upgraded.clear()
    services._announced.clear()


def test_no_upgrade_no_notice(tmp_path: Path) -> None:
    services._upgraded.clear()
    assert services.upgrade_notice() is None


# --- --test-db ---------------------------------------------------------------------


def test_db_path_without_flag_is_the_store_path() -> None:
    assert services.db_path() == store_db.resolve_db_path()
    assert services.test_db_path() is None


def test_test_db_beats_the_env_var_and_is_made_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    real = store_db.resolve_db_path()
    monkeypatch.setattr(sys, "argv", ["app.py", "--test-db"])
    first = services.db_path()
    assert first != real
    assert first.parent.parent == tmp_path
    assert services.db_path() == first  # once per process, not per call
    services._upgraded.clear()
    assert services.open_library() is None  # a new file: created, no backup
    assert store_db.current_revision(first) == store_db.head_revision()
    assert not real.exists()


def test_test_folder_is_removed_at_exit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(sys, "argv", ["app.py", "--test-db"])
    path = services.db_path()
    services._upgraded.clear()
    services.open_library()
    assert path.exists()
    sibling = tmp_path / "keep.txt"
    sibling.write_text("not ours", encoding="utf-8")
    throwaway_db.remove_own_folder()
    assert not path.parent.exists()
    assert sibling.exists()


def test_test_db_survives_a_reimport_of_the_app_modules(
    monkeypatch: pytest.MonkeyPatch, throwaway_state: SimpleNamespace
) -> None:
    """Streamlit evicts changed app modules on a source save: same file after."""
    monkeypatch.setattr(sys, "argv", ["app.py", "--test-db"])
    first = services.db_path()
    names = [
        name
        for name in sys.modules
        if name.startswith("fab_sideboard_companion.ui")
        or name == "fab_sideboard_companion.store.throwaway_db"
    ]
    for name in names:
        # The re-import binds each fresh module on its parent package
        # (``fab_sideboard_companion.ui``, ``store.throwaway_db``): restore those.
        parent, _, attribute = name.rpartition(".")
        if parent not in names:
            monkeypatch.setattr(sys.modules[parent], attribute, sys.modules[name])
        monkeypatch.delitem(sys.modules, name)
    fresh = importlib.import_module("fab_sideboard_companion.ui.services")
    assert fresh is not services
    assert fresh.db_path() == first
    assert len(throwaway_state.calls) == 1  # one exit cleanup, one folder


def test_unknown_argument_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["app.py", "--nope"])
    with pytest.raises(UsageError, match="--nope"):
        services.app_options()


def test_reimport_test_left_the_packages_as_they_were() -> None:
    """Runs after the re-import test: the packages point at the live modules."""
    package = importlib.import_module("fab_sideboard_companion.store")
    assert package.throwaway_db is throwaway_db
    assert importlib.import_module("fab_sideboard_companion.ui").services is services


# --- Matchup import (#18) -------------------------------------------------------


def test_matchup_import_through_the_services(
    library: services.Library,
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
    library: services.Library,
    matchup_deck: int,
    matchup_pdf: Callable[..., ParsedExports],
) -> None:
    other = CardKey("Kayo, Armed and Dangerous")
    parsed = dataclasses.replace(matchup_pdf(), hero_key=other)
    with pytest.raises(MatchupImportError):
        services.stage_matchup_import(matchup_deck, parsed)


def test_matchup_import_of_a_deleted_deck(library: services.Library) -> None:
    with pytest.raises(repo.DeckNotFoundError):
        services.deck_name(999)


# --- Tags (#19) -------------------------------------------------------------------


def test_tag_writers_round_trip(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    services.set_role_tags(deck_id, SINK, ["slow", " fast "])
    services.set_core(deck_id, SINK, locked=True)
    view = services.tags_view(deck_id)
    assert view is not None
    row = next(r for r in view.rows if r.key == SINK)
    assert row.roles == ("fast", "slow")
    assert row.core
    assert view.role_options == ("fast", "slow")
    assert [o.tag for o in view.options][:3] == ["core", "fast", "slow"]
    services.set_role_tags(deck_id, SINK, ["fast"])
    services.set_core(deck_id, SINK, locked=False)
    view = services.tags_view(deck_id)
    assert view is not None
    assert view.role_options == ("fast",)
    assert "slow" not in {o.tag for o in view.options}
    assert "core" not in {o.tag for o in view.options}


def test_move_ranked_round_trips(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    services.set_role_tags(deck_id, SINK, ["slow"])
    services.set_role_tags(deck_id, STEELBLADE, ["slow"])
    view = services.tags_view(deck_id)
    assert view is not None
    first = view.rankings["slow"][0].key
    services.move_ranked(deck_id, "slow", first, 1)
    again = services.tags_view(deck_id)
    assert again is not None
    assert again.rankings["slow"][1].key == first
    with pytest.raises(IndexError):
        services.move_ranked(deck_id, "slow", first, 5)


def test_rename_role_tag_updates_rankings(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    services.set_role_tags(deck_id, SINK, ["slow"])
    services.set_role_tags(deck_id, STEELBLADE, ["fast"])
    assert services.rename_role_tag(deck_id, "slow", " sluggish ") == "sluggish"
    view = services.tags_view(deck_id)
    assert view is not None
    assert view.role_options == ("fast", "sluggish")
    assert [r.key for r in view.rankings["sluggish"]] == [SINK]
    with pytest.raises(ValueError, match="already in use"):
        services.rename_role_tag(deck_id, "sluggish", "fast")


@pytest.mark.parametrize("name", ["kw:x", "core", "  "])
def test_refused_role_tag_writes_nothing(
    library: services.Library, text_export: Callable[..., str], name: str
) -> None:
    deck_id = import_new(text_export())
    services.set_role_tags(deck_id, SINK, ["slow"])
    with pytest.raises(ValueError, match=r"core|inferred|blank"):
        services.set_role_tags(deck_id, SINK, ["slow", name])
    view = services.tags_view(deck_id)
    assert view is not None
    assert next(r for r in view.rows if r.key == SINK).roles == ("slow",)


def test_tags_view_is_none_when_the_decklist_is_unreadable(
    library: services.Library,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    text_export: Callable[..., str],
) -> None:
    deck_id = import_new(text_export())
    assert services.tags_view(deck_id) is not None
    fewer = CardDatabase(
        {c.key: c for c in db if c.key != DORINTHEA}, version="sample-2"
    )
    monkeypatch.setattr(
        services, "library", lambda: services.Library(library.engine, fewer)
    )
    assert services.tags_view(deck_id) is None


def test_opponent_tag_writers_round_trip(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    assert services.add_opponent_tag(deck_id, " aggro ", [KAYO_NAME, DORI_NAME]) == (
        "aggro",
        (),
    )
    view = services.tags_view(deck_id)
    assert view is not None
    assert [(t.tag, t.heroes) for t in view.opponent.tags if not t.builtin] == [
        ("aggro", (DORI_NAME, KAYO_NAME))
    ]
    assert HERO.name in view.opponent.hero_options
    services.set_opponent_heroes(deck_id, "aggro", [KAYO_NAME])
    view = services.tags_view(deck_id)
    assert view is not None
    assert view.opponent.tags[-1].heroes == (KAYO_NAME,)
    services.set_opponent_heroes(deck_id, "aggro", [])  # the last hero: tag gone
    view = services.tags_view(deck_id)
    assert view is not None
    assert all(t.builtin for t in view.opponent.tags)


def test_add_opponent_tag_refuses_no_hero_or_blank(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    with pytest.raises(ValueError, match="at least one hero"):
        services.add_opponent_tag(deck_id, "aggro", [])
    with pytest.raises(ValueError, match="blank"):
        services.add_opponent_tag(deck_id, "  ", [KAYO_NAME])
    view = services.tags_view(deck_id)
    assert view is not None
    assert all(t.builtin for t in view.opponent.tags)


def test_rename_opponent_tag_and_refusal(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    services.add_opponent_tag(deck_id, "aggro", [KAYO_NAME])
    services.add_opponent_tag(deck_id, "slow", [DORI_NAME])
    before = services.tags_view(deck_id)
    with pytest.raises(ValueError, match="already in use"):
        services.rename_opponent_tag(deck_id, "aggro", "slow")
    assert services.tags_view(deck_id) == before
    with get_session(library.engine) as session:
        assert plans.list_rules(session, repo.get_deck(session, deck_id)) == ()
    assert services.rename_opponent_tag(deck_id, "aggro", " fast ") == "fast"
    view = services.tags_view(deck_id)
    assert view is not None
    assert [t.tag for t in view.opponent.tags if not t.builtin] == ["fast", "slow"]


# --- General rules (#19) ------------------------------------------------------------


def tag_rule_draft(name: str = "", tag: str = "aggro") -> rule_views.RuleDraft:
    draft = rule_views.RuleDraft(name=name, opponent_tags=(tag,))
    draft = rule_views.add_action(draft, "add_cut")
    action = draft.actions[0]
    assert isinstance(action, rule_views.AddCutDraft)
    return rule_views.replace_action(draft, dataclasses.replace(action, key=SINK))


def test_save_new_rule_goes_last(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    assert services.save_rule(deck_id, tag_rule_draft("First"), None) == ()
    assert services.save_rule(deck_id, tag_rule_draft("Second"), None) == ()
    rows = services.rules_tab(deck_id)
    assert [r.title for r in rows] == ["First", "Second"]
    assert services.save_rule(deck_id, rule_views.new_draft(), None) == (
        "Add an opponent tag or a class or talent.",
        "Add at least one action.",
    )
    assert len(services.rules_tab(deck_id)) == 2  # nothing written


def test_save_edit_keeps_priority_and_id(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    services.save_rule(deck_id, tag_rule_draft("A"), None)
    services.save_rule(deck_id, tag_rule_draft("B"), None)
    first, second = services.rules_tab(deck_id)
    stored = services.get_rule(deck_id, first.rule_id)
    edited = dataclasses.replace(rule_views.draft_from_rule(stored), name="A renamed")
    assert services.save_rule(deck_id, edited, first.rule_id) == ()
    after = services.get_rule(deck_id, first.rule_id)
    assert (after.id, after.priority, after.name) == (
        stored.id,
        stored.priority,
        "A renamed",
    )
    order = [r.rule_id for r in services.rules_tab(deck_id)]
    assert order == [first.rule_id, second.rule_id]
    # An invalid edit returns messages and keeps the stored rule.
    broken = dataclasses.replace(edited, opponent_tags=())
    assert services.save_rule(deck_id, broken, first.rule_id) == (
        "Add an opponent tag or a class or talent.",
    )
    assert services.get_rule(deck_id, first.rule_id) == after
    with pytest.raises(plans.RuleNotFoundError):
        services.save_rule(deck_id, edited, "01968a2e-4c1d-7a3b-9f00-0123456789ff")


def test_hero_rule_is_not_edited_here(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    hero_rule = Rule(
        id="01968a2e-4c1d-7a3b-9f00-0123456789aa",
        scope=HeroScope(hero=CardKey(KAYO_NAME)),
        actions=(AddCut(key=SINK, delta=1),),
        priority=0,
    )
    with get_session(library.engine) as session:
        plans.save_rule(session, repo.get_deck(session, deck_id), hero_rule)
        session.commit()
    draft = tag_rule_draft("x")
    assert services.save_rule(deck_id, draft, hero_rule.id) == (
        "Hero-specific rules are edited on the matchup page.",
    )
    assert services.rules_tab(deck_id) == []
    assert services.get_rule(deck_id, hero_rule.id) == hero_rule


def test_move_rule_up_and_down(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    for name in ("A", "B", "C"):
        services.save_rule(deck_id, tag_rule_draft(name), None)
    a, b, c = (r.rule_id for r in services.rules_tab(deck_id))

    def order() -> list[str]:
        return [r.rule_id for r in services.rules_tab(deck_id)]

    services.move_rule(deck_id, c, -1)
    assert order() == [a, c, b]
    services.move_rule(deck_id, a, 1)
    assert order() == [c, a, b]
    services.move_rule(deck_id, c, -1)  # already first: unchanged
    services.move_rule(deck_id, b, 1)  # already last: unchanged
    assert order() == [c, a, b]
    with get_session(library.engine) as session:
        rules = plans.list_rules(session, repo.get_deck(session, deck_id))
    assert [r.priority for r in rules] == [0, 1, 2]
    with pytest.raises(plans.RuleNotFoundError):
        services.move_rule(deck_id, "01968a2e-4c1d-7a3b-9f00-0123456789ff", 1)


def test_delete_rule_impact_and_delete(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    services.save_rule(deck_id, tag_rule_draft("A"), None)
    services.save_rule(deck_id, tag_rule_draft("B"), None)
    a, b = (r.rule_id for r in services.rules_tab(deck_id))
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, deck_id)
        matchup = Matchup(hero=CardKey(KAYO_NAME), disabled_rule_ids=frozenset({a}))
        plans.create_matchup(session, deck, matchup)
        plans.acknowledge_pair(session, deck, RulePair.of(a, b))
        session.commit()
    assert services.rule_delete_impact(deck_id, a) == services.DeleteImpact(
        (KAYO_NAME,), 1
    )
    assert services.rule_delete_impact(deck_id, b) == services.DeleteImpact((), 1)
    services.delete_rule(deck_id, a)
    assert [r.rule_id for r in services.rules_tab(deck_id)] == [b]
    assert services.rule_delete_impact(deck_id, b) == services.DeleteImpact((), 0)
    with pytest.raises(plans.RuleNotFoundError):
        services.delete_rule(deck_id, a)


def test_editor_options_service(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    services.add_opponent_tag(deck_id, "aggro", [KAYO_NAME])
    services.save_rule(deck_id, tag_rule_draft("A"), None)
    (row,) = services.rules_tab(deck_id)
    options = services.editor_options(deck_id, row.rule_id)
    assert options.opponent_tags == ("aggro", "Go first", "Go second")
    assert SINK in {o.key for o in options.cut_cards}
    assert "core" not in options.cut_tags
    assert row.matches.endswith("with a matchup")


def test_new_tag_rule_then_resolve_all_does_not_raise(
    library: services.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    services.add_opponent_tag(deck_id, "aggro", [KAYO_NAME])
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, deck_id)
        plans.create_matchup(session, deck, Matchup(hero=CardKey(KAYO_NAME)))
        session.commit()
    draft = rule_views.RuleDraft(opponent_tags=("aggro",))
    draft = rule_views.add_action(draft, "tag_swap")
    swap = draft.actions[0]
    assert isinstance(swap, rule_views.TagSwapDraft)
    for cut_tag in ("pitch:1", "no-card-has-this"):
        filled = dataclasses.replace(swap, cut_tag=cut_tag, add_tag="pitch:2")
        saved = rule_views.replace_action(draft, filled)
        assert services.save_rule(deck_id, saved, None) == ()
        with get_session(library.engine) as session:
            results = resolve_all(
                session, deck_id, library.cards, today=dt.date(2026, 11, 22)
            )
        assert [r.matchup.hero.name for r in results] == [KAYO_NAME]


# --- Matchup writes (#20) ---------------------------------------------------------
BRAVO_NAME = "Bravo, Star of the Show"

HERO_RULE_A = "01968a2e-4c1d-7a3b-9f00-0123456789aa"
HERO_RULE_B = "01968a2e-4c1d-7a3b-9f00-0123456789bb"
OWN_HERO_RULE = "01968a2e-4c1d-7a3b-9f00-0123456789cc"
MISSING_RULE = "01968a2e-4c1d-7a3b-9f00-0123456789ff"


def _hero_rule(rule_id: str, hero: str, priority: int = 0) -> Rule:
    return Rule(
        id=rule_id,
        scope=HeroScope(hero=CardKey(hero)),
        actions=(AddCut(key=SINK, delta=1),),
        priority=priority,
    )


def _store(library: services.Library, deck_id: int, *rules: Rule) -> None:
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, deck_id)
        for rule in rules:
            plans.save_rule(session, deck, rule)
        session.commit()


def _warn(library: services.Library, deck_id: int, hero: str) -> None:
    """Give the hero's clean-deck matchup one warning (a pitch-curve swap)."""
    rule = Rule(
        id=HERO_RULE_A,
        scope=HeroScope(hero=CardKey(hero)),
        actions=(ConcreteSwap.of({FILLERS[0]: 1}, {SIDE_FILLERS[1]: 1}),),
        priority=0,
    )
    _store(library, deck_id, rule)


def _general_ids(deck_id: int, count: int) -> list[str]:
    for name in ("A", "B")[:count]:
        services.save_rule(deck_id, tag_rule_draft(name), None)
    return [r.rule_id for r in services.rules_tab(deck_id)]


def _matchup(library: services.Library, deck_id: int, hero: str) -> Matchup:
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, deck_id)
        found = plans.get_matchup(session, deck, pk(hero))
    assert found is not None
    return found


def test_set_turn_order_default(library: services.Library, matchup_deck: int) -> None:
    services.set_turn_order_default(matchup_deck, TurnOrder.SECOND)
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, matchup_deck)
        assert deck.turn_order_default is TurnOrder.SECOND


def test_create_matchup_adds_empty_matchup(
    library: services.Library, matchup_deck: int
) -> None:
    services.create_matchup(matchup_deck, BRAVO_NAME)
    expected = Matchup(hero=CardKey(BRAVO_NAME))
    assert _matchup(library, matchup_deck, BRAVO_NAME) == expected


def test_create_matchup_refuses_existing_or_illegal_hero(
    library: services.Library, matchup_deck: int
) -> None:
    services.create_matchup(matchup_deck, BRAVO_NAME)
    with pytest.raises(ValueError, match="not a hero"):
        services.create_matchup(matchup_deck, BRAVO_NAME)
    with pytest.raises(ValueError, match="not a hero"):
        services.create_matchup(matchup_deck, "Sink Below")


def test_sage_matchup_created_and_resolved(sage_library: services.Library) -> None:
    deck_id = _sage_deck(sage_library)
    services.create_matchup(deck_id, KANO_NAME)
    services.set_note(deck_id, pk(KANO_NAME), "Block early.")
    tab = services.matchups_tab(deck_id)
    assert tab is not None
    assert tab.message is None
    assert [row.plan.hero.name for row in tab.rows] == [KANO_NAME]
    assert SCURV_NAME in tab.not_started_names
    assert KANO_NAME not in tab.not_started_names
    page = services.matchup_page(deck_id, pk(KANO_NAME))
    assert page is not None
    assert page.message is None
    assert page.status is MatchupStatus.READY
    assert page.result is not None
    assert page.flags is not None
    assert page.flags.open == ()


def test_matchup_page_unknown_hero_on_sage_deck_raises(
    sage_library: services.Library,
) -> None:
    deck_id = _sage_deck(sage_library)
    with pytest.raises(plans.MatchupNotFoundError):
        services.matchup_page(deck_id, pk(KANO_NAME))


def test_matchup_page_sage_has_no_fat_deck_option(
    sage_library: services.Library,
) -> None:
    deck_id = _sage_deck(sage_library)
    services.create_matchup(deck_id, KANO_NAME)
    page = services.matchup_page(deck_id, pk(KANO_NAME))
    assert page is not None
    assert not page.fat_deck_option


def test_matchup_page_cc_has_fat_deck_option(
    clean_library: services.Library, clean_deck: int
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    page = services.matchup_page(clean_deck, pk(BRAVO_NAME))
    assert page is not None
    assert page.fat_deck_option


def test_living_legend_matchup_can_be_a_fat_deck(
    clean_library: services.Library,
) -> None:
    with get_session(clean_library.engine) as session:
        deck = repo.create_deck(
            session,
            name="Legends",
            deck_format=Format.LL,
            decklist=clean_decklist(clean_library.cards),
            card_db_version="sample-1",
        )
        session.commit()
        deck_id = deck.id
    assert deck_id is not None
    services.create_matchup(deck_id, BRAVO_NAME)
    page = services.matchup_page(deck_id, pk(BRAVO_NAME))
    assert page is not None
    assert page.fat_deck_option
    services.set_fat_deck(deck_id, pk(BRAVO_NAME), fat=True)
    assert _matchup(clean_library, deck_id, BRAVO_NAME).fat_deck


def test_set_fat_deck_refused_for_sage(sage_library: services.Library) -> None:
    deck_id = _sage_deck(sage_library)
    services.create_matchup(deck_id, KANO_NAME)
    with pytest.raises(ValueError, match="Silver Age has no fat-deck matchups"):
        services.set_fat_deck(deck_id, pk(KANO_NAME), fat=True)
    assert not _matchup(sage_library, deck_id, KANO_NAME).fat_deck
    services.set_fat_deck(deck_id, pk(KANO_NAME), fat=False)


def test_matchup_page_shows_illegal_hero_error(
    monkeypatch: pytest.MonkeyPatch,
    clean_library: services.Library,
    clean_deck: int,
) -> None:
    services.create_matchup(clean_deck, DORI_NAME)
    services.set_note(clean_deck, pk(DORI_NAME), "Block early.")
    _banned(monkeypatch, clean_library, DORI_NAME, Format.CC)
    page = services.matchup_page(clean_deck, pk(DORI_NAME))
    assert page is not None
    assert page.status is MatchupStatus.NEEDS_ATTENTION
    assert page.flags is not None
    (error,) = page.flags.open
    assert (error.level, error.kind) == (FlagLevel.ERROR, matchup_views.KIND_ERROR)
    assert error.message == f"Opponent hero {DORI_NAME} is banned in CC"
    tab = services.matchups_tab(clean_deck)
    assert tab is not None
    assert [row.status for row in tab.rows] == [MatchupStatus.NEEDS_ATTENTION]


def test_matchup_settings_round_trip(
    library: services.Library, matchup_deck: int
) -> None:
    services.create_matchup(matchup_deck, BRAVO_NAME)
    services.set_matchup_turn_order(matchup_deck, pk(BRAVO_NAME), TurnOrder.FIRST)
    services.set_note(matchup_deck, pk(BRAVO_NAME), "note")
    services.set_fat_deck(matchup_deck, pk(BRAVO_NAME), fat=True)
    found = _matchup(library, matchup_deck, BRAVO_NAME)
    assert (found.turn_order, found.note, found.fat_deck) == (
        TurnOrder.FIRST,
        "note",
        True,
    )
    services.set_matchup_turn_order(matchup_deck, pk(BRAVO_NAME), None)
    services.set_fat_deck(matchup_deck, pk(BRAVO_NAME), fat=False)
    found = _matchup(library, matchup_deck, BRAVO_NAME)
    assert (found.turn_order, found.fat_deck) == (None, False)
    with pytest.raises(plans.MatchupNotFoundError):
        services.set_note(matchup_deck, pk("Nobody"), "x")


def test_set_note_saves_as_typed(library: services.Library, matchup_deck: int) -> None:
    services.create_matchup(matchup_deck, BRAVO_NAME)
    text = "  line one\n\nline two \n"
    services.set_note(matchup_deck, pk(BRAVO_NAME), text)
    assert _matchup(library, matchup_deck, BRAVO_NAME).note == text


def test_set_rule_enabled_toggles_disabled_set(
    library: services.Library, matchup_deck: int
) -> None:
    (rule_id,) = _general_ids(matchup_deck, 1)
    services.create_matchup(matchup_deck, BRAVO_NAME)
    services.set_rule_enabled(matchup_deck, pk(BRAVO_NAME), rule_id, enabled=False)
    disabled = _matchup(library, matchup_deck, BRAVO_NAME).disabled_rule_ids
    assert disabled == {rule_id}
    services.set_rule_enabled(matchup_deck, pk(BRAVO_NAME), rule_id, enabled=True)
    disabled = _matchup(library, matchup_deck, BRAVO_NAME).disabled_rule_ids
    assert disabled == frozenset()


def test_set_rule_enabled_unknown_rule(
    library: services.Library, matchup_deck: int
) -> None:
    services.create_matchup(matchup_deck, BRAVO_NAME)
    with pytest.raises(plans.RuleNotFoundError):
        services.set_rule_enabled(
            matchup_deck, pk(BRAVO_NAME), MISSING_RULE, enabled=False
        )


def test_acknowledge_and_withdraw_fingerprint(
    library: services.Library, matchup_deck: int
) -> None:
    services.create_matchup(matchup_deck, BRAVO_NAME)
    fingerprint = "a" * 64
    services.acknowledge(matchup_deck, pk(BRAVO_NAME), fingerprint)
    services.acknowledge(matchup_deck, pk(BRAVO_NAME), fingerprint)
    found = _matchup(library, matchup_deck, BRAVO_NAME)
    assert found.acknowledged_fingerprints == {fingerprint}
    services.withdraw_acknowledgment(matchup_deck, pk(BRAVO_NAME), fingerprint)
    services.withdraw_acknowledgment(matchup_deck, pk(BRAVO_NAME), fingerprint)
    found = _matchup(library, matchup_deck, BRAVO_NAME)
    assert found.acknowledged_fingerprints == frozenset()
    with pytest.raises(ValueError, match="ingerprint"):
        services.acknowledge(matchup_deck, pk(BRAVO_NAME), "nope")


def test_acknowledge_and_withdraw_pair(
    library: services.Library, matchup_deck: int
) -> None:
    first, second = _general_ids(matchup_deck, 2)
    services.acknowledge_pair(matchup_deck, second, first)
    pair = RulePair.of(first, second)
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, matchup_deck)
        assert plans.load_pair_acks(session, deck) == {pair}
    services.withdraw_pair(matchup_deck, first, second)
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, matchup_deck)
        assert plans.load_pair_acks(session, deck) == frozenset()


def test_delete_matchup_removes_hero_rules(
    library: services.Library, matchup_deck: int
) -> None:
    (general,) = _general_ids(matchup_deck, 1)
    _store(
        library,
        matchup_deck,
        _hero_rule(HERO_RULE_A, BRAVO_NAME),
        _hero_rule(OWN_HERO_RULE, HERO.name),
    )
    services.create_matchup(matchup_deck, BRAVO_NAME)
    services.delete_matchup(matchup_deck, pk(BRAVO_NAME))
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, matchup_deck)
        assert {r.id for r in plans.list_rules(session, deck)} == {
            general,
            OWN_HERO_RULE,
        }
        assert plans.get_matchup(session, deck, pk(BRAVO_NAME)) is None
    services.create_matchup(matchup_deck, BRAVO_NAME)
    with pytest.raises(plans.MatchupNotFoundError):
        services.delete_matchup(matchup_deck, pk("Nobody"))


def test_matchup_delete_impact_counts_hero_rules_and_pairs(
    library: services.Library, matchup_deck: int
) -> None:
    (general,) = _general_ids(matchup_deck, 1)
    _store(
        library,
        matchup_deck,
        _hero_rule(HERO_RULE_A, BRAVO_NAME),
        _hero_rule(HERO_RULE_B, BRAVO_NAME, 1),
        _hero_rule(OWN_HERO_RULE, HERO.name),
    )
    services.create_matchup(matchup_deck, BRAVO_NAME)
    services.acknowledge_pair(matchup_deck, general, HERO_RULE_A)
    services.acknowledge_pair(matchup_deck, HERO_RULE_A, HERO_RULE_B)
    services.acknowledge_pair(matchup_deck, general, OWN_HERO_RULE)
    assert services.matchup_delete_impact(matchup_deck, pk(BRAVO_NAME)) == (
        services.MatchupDeleteImpact(hero_rules=2, pairs=2)
    )
    with pytest.raises(plans.MatchupNotFoundError):
        services.matchup_delete_impact(matchup_deck, pk("Nobody"))


def test_matchup_writers_touch_deck(
    library: services.Library,
    matchup_deck: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    services.create_matchup(matchup_deck, BRAVO_NAME)
    later = dt.datetime(2030, 1, 1, tzinfo=dt.UTC)
    monkeypatch.setattr(repo, "_now", lambda: later)
    services.set_note(matchup_deck, pk(BRAVO_NAME), "x")
    with get_session(library.engine) as session:
        assert repo.get_deck(session, matchup_deck).modified_at == later


# --- Matchup read views (#20) ---------------------------------------------------


def test_matchups_tab_lists_matchups_and_not_started(
    clean_library: services.Library, clean_deck: int
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    services.create_matchup(clean_deck, DORI_NAME)
    _warn(clean_library, clean_deck, DORI_NAME)
    services.set_turn_order_default(clean_deck, TurnOrder.SECOND)
    view = services.matchups_tab(clean_deck)
    assert view is not None
    assert view.message is None
    assert [row.plan.hero.name for row in view.rows] == [BRAVO_NAME, DORI_NAME]
    by_hero = {row.plan.hero.name: row for row in view.rows}
    assert by_hero[BRAVO_NAME].status is MatchupStatus.READY
    assert by_hero[DORI_NAME].status is MatchupStatus.NEEDS_ATTENTION
    assert by_hero[DORI_NAME].reasons == ("1 unacknowledged warning",)
    assert by_hero[BRAVO_NAME].turn_order == "Second (default)"
    assert dict(view.counts) == {
        MatchupStatus.READY: 1,
        MatchupStatus.NEEDS_ATTENTION: 1,
    }
    assert BRAVO_NAME not in view.not_started_names
    assert DORI_NAME not in view.not_started_names
    labels = [entry.label for entry in view.not_started]
    assert labels == sorted(labels, key=str.casefold)
    assert len(view.not_started) >= 1


def test_matchups_tab_shows_labels(
    monkeypatch: pytest.MonkeyPatch, engine: Engine, clean_db: CardDatabase
) -> None:
    shared = [CardKey("Dash, Inventor"), CardKey("Dash, Database")]
    extra = {
        key: make_card(
            key.name,
            Pitch.WHITE,
            types=frozenset({"hero"}),
            legality={Format.CC: True},
        )
        for key in shared
    }
    cards = {card.key: card for card in clean_db} | extra
    library = services.Library(engine, CardDatabase(cards, version=clean_db.version))
    monkeypatch.setattr(services, "library", lambda: library)
    deck_id = _clean_deck_in(library)
    with get_session(engine) as session:
        repo.set_hero_nicknames(session, HeroNicknames({BRAVO_NAME: "Showman"}))
        session.commit()

    before = _tab(deck_id)
    assert [(e.hero, e.label) for e in before.not_started] == [
        ("Dash, Database", "Dash, Database"),
        ("Dash, Inventor", "Dash, Inventor"),
        (DORI_NAME, "Dorinthea"),
        (SAMPLE_HERO.name, "Gravy Bones"),
        (BRAVO_NAME, "Showman"),
    ]
    for hero in (BRAVO_NAME, DORI_NAME, "Dash, Inventor"):
        services.create_matchup(deck_id, hero)
    assert [(row.plan.hero.name, row.label) for row in _tab(deck_id).rows] == [
        ("Dash, Inventor", "Dash, Inventor"),
        (DORI_NAME, "Dorinthea"),
        (BRAVO_NAME, "Showman"),
    ]


def test_matchup_page_title_uses_label(
    clean_library: services.Library, clean_deck: int
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    with get_session(clean_library.engine) as session:
        repo.set_hero_nicknames(session, HeroNicknames({BRAVO_NAME: "Showman"}))
        session.commit()
    page = services.matchup_page(clean_deck, pk(BRAVO_NAME))
    assert page is not None
    assert (page.title, page.hero) == ("Gravy vs. Showman", BRAVO_NAME)
    assert (page.label, page.full_name) == ("Showman", BRAVO_NAME)
    with get_session(clean_library.engine) as session:
        repo.set_hero_nicknames(session, HeroNicknames({BRAVO_NAME: BRAVO_NAME}))
        session.commit()
    same = services.matchup_page(clean_deck, pk(BRAVO_NAME))
    assert same is not None
    assert (same.label, same.full_name) == (BRAVO_NAME, None)


BEFORE_RELEASES = dt.date(2026, 12, 1)


def _clean_deck_in(library: services.Library) -> int:
    with get_session(library.engine) as session:
        deck = repo.create_deck(
            session,
            name="Gravy",
            deck_format=Format.CC,
            decklist=clean_decklist(library.cards),
            card_db_version=library.cards.version or "sample-1",
        )
        session.commit()
        assert deck.id is not None
        return deck.id


def _on(monkeypatch: pytest.MonkeyPatch, day: dt.date) -> None:
    monkeypatch.setattr(services, "today", lambda: day)


def _tab(deck_id: int) -> matchup_views.MatchupsTabView:
    view = services.matchups_tab(deck_id)
    assert view is not None
    return view


def test_show_unreleased_round_trip(library: services.Library) -> None:
    assert services.show_unreleased() is True
    services.set_show_unreleased(on=False)
    assert services.show_unreleased() is False


def test_matchups_tab_splits_unreleased(
    monkeypatch: pytest.MonkeyPatch, unreleased_library: services.Library
) -> None:
    _on(monkeypatch, BEFORE_RELEASES)
    view = _tab(_clean_deck_in(unreleased_library))
    assert view.unreleased == (
        matchup_views.UnreleasedHero(SOON_HERO.name, "Soon", SOON_DATE),
        matchup_views.UnreleasedHero(FUTURE_HERO.name, "Future", FUTURE_DATE),
        matchup_views.UnreleasedHero(UNDATED_HERO.name, "Undated", None),
    )
    legal = {card.key.name for card in unreleased_library.cards.heroes(Format.CC)}
    new = {SOON_HERO.name, FUTURE_HERO.name, UNDATED_HERO.name}
    assert list(view.not_started_names) == sorted(legal - new)


def test_hero_moves_to_not_started_on_release_day(
    monkeypatch: pytest.MonkeyPatch, unreleased_library: services.Library
) -> None:
    deck_id = _clean_deck_in(unreleased_library)
    _on(monkeypatch, SOON_DATE - dt.timedelta(days=1))
    before = _tab(deck_id)
    assert SOON_HERO.name not in before.not_started_names
    assert SOON_HERO.name in {row.hero for row in before.unreleased}
    _on(monkeypatch, SOON_DATE)
    released = _tab(deck_id)
    assert SOON_HERO.name in released.not_started_names
    assert SOON_HERO.name not in {row.hero for row in released.unreleased}


def test_matchups_tab_hides_unreleased(
    monkeypatch: pytest.MonkeyPatch, unreleased_library: services.Library
) -> None:
    _on(monkeypatch, BEFORE_RELEASES)
    deck_id = _clean_deck_in(unreleased_library)
    shown = _tab(deck_id)
    services.set_show_unreleased(on=False)
    hidden = _tab(deck_id)
    assert hidden.unreleased == ()
    assert hidden.not_started == shown.not_started


def test_create_matchup_for_unreleased_hero(
    monkeypatch: pytest.MonkeyPatch, unreleased_library: services.Library
) -> None:
    _on(monkeypatch, BEFORE_RELEASES)
    deck_id = _clean_deck_in(unreleased_library)
    services.create_matchup(deck_id, FUTURE_HERO.name)
    services.set_show_unreleased(on=False)
    services.create_matchup(deck_id, UNDATED_HERO.name)
    hidden = _tab(deck_id)
    services.set_show_unreleased(on=True)
    shown = _tab(deck_id)
    created = [FUTURE_HERO.name, UNDATED_HERO.name]
    assert [row.plan.hero.name for row in shown.rows] == created
    assert hidden.rows == shown.rows
    listed = {*shown.not_started_names, *(row.hero for row in shown.unreleased)}
    assert not listed & set(created)
    assert not set(hidden.not_started_names) & set(created)


def test_no_unreleased_list_without_unreleased_heroes(
    clean_library: services.Library, clean_deck: int
) -> None:
    assert _tab(clean_deck).unreleased == ()


def test_matchup_delete_impact_unreleased(
    monkeypatch: pytest.MonkeyPatch, unreleased_library: services.Library
) -> None:
    _on(monkeypatch, BEFORE_RELEASES)
    deck_id = _clean_deck_in(unreleased_library)
    services.create_matchup(deck_id, FUTURE_HERO.name)
    services.create_matchup(deck_id, BRAVO_NAME)
    assert (
        services.matchup_delete_impact(deck_id, pk(FUTURE_HERO.name)).unreleased is True
    )
    assert services.matchup_delete_impact(deck_id, pk(BRAVO_NAME)).unreleased is False


def test_matchups_tab_loadout_choice_needed(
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
    view = services.matchups_tab(deck_id)
    assert view is not None
    assert view.message == "Pick the default loadout on the Deck tab first."
    assert view.rows == ()
    assert view.not_started == ()


def test_matchups_tab_no_deck_version(
    clean_library: services.Library, clean_deck: int
) -> None:
    with get_session(clean_library.engine) as session:
        session.exec(delete(DeckVersion))
        session.commit()
    assert services.matchups_tab(clean_deck) is None


def test_matchup_page_view(clean_library: services.Library, clean_deck: int) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    services.set_note(clean_deck, pk(BRAVO_NAME), "Keep the blades")
    services.set_matchup_turn_order(clean_deck, pk(BRAVO_NAME), TurnOrder.FIRST)
    services.set_turn_order_default(clean_deck, TurnOrder.SECOND)
    page = services.matchup_page(clean_deck, pk(BRAVO_NAME))
    assert page is not None
    assert page.title == "Gravy vs. Bravo"
    assert page.status is MatchupStatus.READY
    assert page.reasons == ()
    assert page.turn_order is TurnOrder.FIRST
    assert page.deck_turn_default is TurnOrder.SECOND
    assert page.note == "Keep the blades"
    assert page.result is not None
    assert page.result.match_deck_count == 60
    assert page.flags is not None
    assert page.flags.open == ()


def test_matchup_page_missing_matchup(
    clean_library: services.Library, clean_deck: int
) -> None:
    with pytest.raises(plans.MatchupNotFoundError):
        services.matchup_page(clean_deck, pk(BRAVO_NAME))


# --- Hero rules on the matchup page (#20) -----------------------------------------


def _hero_draft(name: str = "") -> rule_views.RuleDraft:
    """Return a hero draft: no condition, one add/cut action."""
    draft = rule_views.add_action(rule_views.RuleDraft(name=name), "add_cut")
    action = draft.actions[0]
    assert isinstance(action, rule_views.AddCutDraft)
    return rule_views.replace_action(draft, dataclasses.replace(action, key=SINK))


def _priorities(library: services.Library, deck_id: int) -> dict[str, int]:
    with get_session(library.engine) as session:
        rules = plans.list_rules(session, repo.get_deck(session, deck_id))
    return {r.id: r.priority for r in rules}


def _hero_rule_ids(deck_id: int, hero: str) -> list[str]:
    return [r.rule_id for r in services.matchup_rules(deck_id, pk(hero)).hero_rules]


def test_matchup_rules(library: services.Library, matchup_deck: int) -> None:
    services.create_matchup(matchup_deck, BRAVO_NAME)
    general = _general_ids(matchup_deck, 2)
    services.add_opponent_tag(matchup_deck, "aggro", [BRAVO_NAME])
    services.save_rule(matchup_deck, _hero_draft("Mine"), None, plan=pk(BRAVO_NAME))
    services.set_rule_enabled(matchup_deck, pk(BRAVO_NAME), general[0], enabled=False)
    view = services.matchup_rules(matchup_deck, pk(BRAVO_NAME))
    assert [r.title for r in view.hero_rules] == ["Mine"]
    assert [(r.rule_id, r.number, r.enabled) for r in view.general] == [
        (general[0], 1, False),
        (general[1], 2, True),
    ]
    assert view.general_total == 2
    with pytest.raises(plans.MatchupNotFoundError):
        services.matchup_rules(matchup_deck, pk(KAYO_NAME))


def test_save_hero_rule_new_goes_last(
    library: services.Library, matchup_deck: int
) -> None:
    services.create_matchup(matchup_deck, BRAVO_NAME)
    assert (
        services.save_rule(matchup_deck, _hero_draft("One"), None, plan=pk(BRAVO_NAME))
        == ()
    )
    assert (
        services.save_rule(matchup_deck, _hero_draft("Two"), None, plan=pk(BRAVO_NAME))
        == ()
    )
    view = services.matchup_rules(matchup_deck, pk(BRAVO_NAME))
    assert [r.title for r in view.hero_rules] == ["One", "Two"]
    stored = services.get_rule(matchup_deck, view.hero_rules[1].rule_id)
    assert stored.hero == CardKey(BRAVO_NAME)
    assert stored.condition is None
    assert stored.priority == 1
    assert services.save_rule(
        matchup_deck, rule_views.new_draft(), None, plan=pk(BRAVO_NAME)
    ) == ("Add at least one action.",)
    assert len(view.hero_rules) == 2


def test_save_hero_rule_edit_keeps_priority(
    library: services.Library, matchup_deck: int
) -> None:
    services.create_matchup(matchup_deck, BRAVO_NAME)
    services.save_rule(matchup_deck, _hero_draft("A"), None, plan=pk(BRAVO_NAME))
    services.save_rule(matchup_deck, _hero_draft("B"), None, plan=pk(BRAVO_NAME))
    first, second = _hero_rule_ids(matchup_deck, BRAVO_NAME)
    stored = services.get_rule(matchup_deck, first)
    edited = dataclasses.replace(rule_views.draft_from_rule(stored), name="A2")
    assert services.save_rule(matchup_deck, edited, first, plan=pk(BRAVO_NAME)) == ()
    after = services.get_rule(matchup_deck, first)
    assert (after.id, after.priority, after.name, after.hero) == (
        stored.id,
        stored.priority,
        "A2",
        CardKey(BRAVO_NAME),
    )
    assert _hero_rule_ids(matchup_deck, BRAVO_NAME) == [first, second]


def test_save_rule_refuses_other_scope(
    library: services.Library, matchup_deck: int
) -> None:
    services.create_matchup(matchup_deck, BRAVO_NAME)
    services.save_rule(matchup_deck, _hero_draft("Mine"), None, plan=pk(BRAVO_NAME))
    (mine,) = _hero_rule_ids(matchup_deck, BRAVO_NAME)
    (general,) = _general_ids(matchup_deck, 1)
    draft = tag_rule_draft("x")
    other = "This rule belongs to another scope."
    assert services.save_rule(matchup_deck, draft, mine, plan=pk(KAYO_NAME)) == (other,)
    assert services.save_rule(matchup_deck, draft, general, plan=pk(BRAVO_NAME)) == (
        other,
    )
    assert services.save_rule(matchup_deck, draft, mine) == (
        "Hero-specific rules are edited on the matchup page.",
    )
    assert services.get_rule(matchup_deck, mine).name == "Mine"


def test_move_hero_rule_reorders_only_its_scope(
    library: services.Library, matchup_deck: int
) -> None:
    services.create_matchup(matchup_deck, BRAVO_NAME)
    general = _general_ids(matchup_deck, 2)
    for name in ("A", "B", "C"):
        services.save_rule(matchup_deck, _hero_draft(name), None, plan=pk(BRAVO_NAME))
    _store(library, matchup_deck, _hero_rule(OWN_HERO_RULE, KAYO_NAME, priority=7))
    a, b, c = _hero_rule_ids(matchup_deck, BRAVO_NAME)
    before = _priorities(library, matchup_deck)
    services.move_rule(matchup_deck, c, -1, hero=BRAVO_NAME)
    assert _hero_rule_ids(matchup_deck, BRAVO_NAME) == [a, c, b]
    services.move_rule(matchup_deck, a, -1, hero=BRAVO_NAME)  # first: unchanged
    assert _hero_rule_ids(matchup_deck, BRAVO_NAME) == [a, c, b]
    after = _priorities(library, matchup_deck)
    for rule_id in (*general, OWN_HERO_RULE):
        assert after[rule_id] == before[rule_id]
    with pytest.raises(plans.RuleNotFoundError):
        services.move_rule(matchup_deck, general[0], 1, hero=BRAVO_NAME)
    with pytest.raises(plans.RuleNotFoundError):
        services.move_rule(matchup_deck, a, 1)


def test_hero_rule_changes_resolved_matchup(
    clean_library: services.Library, clean_deck: int
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    page = services.matchup_page(clean_deck, pk(BRAVO_NAME))
    assert page is not None
    assert page.result is not None
    assert (page.result.outs, page.result.ins) == ((), ())
    draft = rule_views.add_action(rule_views.new_draft(), "concrete_swap")
    swap = draft.actions[0]
    assert isinstance(swap, rule_views.ConcreteSwapDraft)
    out_key, in_key = FILLERS[0], SIDE_FILLERS[0]
    filled = dataclasses.replace(
        swap,
        outs=(rule_views.SwapRow(90, out_key, 1),),
        ins=(rule_views.SwapRow(91, in_key, 1),),
    )
    draft = rule_views.replace_action(draft, filled)
    assert services.save_rule(clean_deck, draft, None, plan=pk(BRAVO_NAME)) == ()
    page = services.matchup_page(clean_deck, pk(BRAVO_NAME))
    assert page is not None
    assert page.result is not None
    assert page.result.outs == ((1, out_key),)
    assert page.result.ins == ((1, in_key),)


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
    assert result.page_count >= 1
    assert settings.min_font_pt <= result.font_pt <= settings.base_font_pt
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
        page_count=2,
        font_pt=9,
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


def test_hero_nicknames_default(library: services.Library) -> None:
    assert services.hero_nicknames() == DEFAULT_HERO_NICKNAMES


def test_set_hero_nickname_saves(clean_library: services.Library) -> None:
    services.set_hero_nickname(BRAVO_NAME, " Showman ")

    assert services.hero_nicknames().nickname(BRAVO_NAME) == "Showman"
    view = services.nicknames_view()
    row = next(row for row in view.rows if row.hero == BRAVO_NAME)
    assert (row.nickname, row.in_card_data) == ("Showman", True)
    assert BRAVO_NAME not in view.options
    assert DORI_NAME in view.options


@pytest.mark.parametrize("taken", ["mario", BRAVO_NAME, "Bravo"])
def test_set_hero_nickname_refuses_taken(
    clean_library: services.Library, taken: str
) -> None:
    with pytest.raises(NicknameError):
        services.set_hero_nickname(DORI_NAME, taken)

    assert services.hero_nicknames() == DEFAULT_HERO_NICKNAMES


def test_remove_prefilled_nickname_stays_removed(
    library: services.Library,
) -> None:
    services.remove_hero_nickname("Arakni, Marionette")

    assert services.hero_nicknames() == DEFAULT_HERO_NICKNAMES.without(
        "Arakni, Marionette"
    )
    rows = services.nicknames_view().rows
    assert [row.nickname for row in rows] == ["Slippy", "Huntsman"]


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
    assert [(s.tag, s.count, s.percent) for s in sheet.stats] == [
        ("type:action", 60, 100),
        ("kw:arcane-barrier", 0, None),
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
    assert view.loadout is not None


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


# --- Card data updates (#80) --------------------------------------------------


def _import_deck(export: str) -> int:
    services.open_library()
    parsed = services.parse_inputs(export, None)
    return services.confirm_sync(services.stage_sync(parsed, NEW_DECK)).deck_id


def test_apply_card_data_moves_decks(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    deck_id = _import_deck(text_export())
    assert not services.decks_need_card_data()
    card_versions("sample-2", banned=(SINK,))
    assert services.decks_need_card_data()
    services.apply_card_data()
    assert services.deck_view(deck_id).card_db_version == "sample-2"
    assert not services.decks_need_card_data()
    view = services.pending_card_update()
    assert view is not None
    assert [deck.deck_id for deck in view.flagged] == [deck_id]
    services.dismiss_card_update()
    assert services.pending_card_update() is None


def test_quiet_card_update_is_taken_once(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    _import_deck(text_export())
    assert services.take_quiet_card_update() is None
    card_versions("sample-2")
    services.apply_card_data()
    assert services.take_quiet_card_update() == (
        "**Card data updated**  \nnow sample-2  \nNo deck newly flagged."
    )
    assert services.pending_card_update() is None
    assert services.take_quiet_card_update() is None


def test_flagged_card_update_is_kept(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    _import_deck(text_export())
    card_versions("sample-2", banned=(SINK,))
    services.apply_card_data()
    assert services.take_quiet_card_update() is None
    assert services.pending_card_update() is not None


def test_deleted_flagged_deck_lets_it_fade(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    deck_id = _import_deck(text_export())
    card_versions("sample-2", banned=(SINK,))
    services.apply_card_data()
    services.delete_deck(deck_id)
    message = services.take_quiet_card_update()
    assert message is not None
    assert message.endswith(" changes, no deck flagged.")
    assert services.pending_card_update() is None


def test_apply_card_data_after_versions_a_b_a(
    card_versions: Callable[..., CardDatabase], text_export: Callable[..., str]
) -> None:
    deck_id = _import_deck(text_export())
    for version in ("sample-2", "sample-1", "sample-2"):
        card_versions(version)
        services.apply_card_data()
        assert services.deck_view(deck_id).card_db_version == version


_FORBIDDEN = """\
fetch_cards: notice: the vault's products list doesn't name 1 product
fetch_cards: could not download https://fabtcg.com/x: Client error '403 Forbidden'
For more information check: https://developer.mozilla.org/403 (fabtcg.com refused)
"""
_UNCHANGED = " The card data on disk and your decks are unchanged."
_NOT_UPDATED = "The card data could not be updated: "

type _Run = Callable[[list[str]], subprocess.CompletedProcess[str]]


def _fetch(
    monkeypatch: pytest.MonkeyPatch, run: _Run, before: str, after: str
) -> card_update_views.FetchOutcome:
    """Run the button's update with a fake script between two installed versions."""
    installed = iter((before, after))
    monkeypatch.setattr(services, "installed_version", lambda: next(installed))
    monkeypatch.setattr(services, "run_fetch", run)
    return services.update_card_data()


def _exits(code: int, stderr: str = "") -> _Run:
    return lambda command: subprocess.CompletedProcess(command, code, "", stderr)


def _raises(error: Exception) -> _Run:
    def run(command: list[str]) -> subprocess.CompletedProcess[str]:
        raise error

    return run


@pytest.mark.parametrize(
    ("run", "after", "status", "message"),
    [
        (_exits(0), "v2", "updated", ""),
        (_exits(0), "v1", "up_to_date", "The card data is already up to date (v1)."),
        (
            _exits(1, "fetch_cards: the card data does not load: bad\n"),
            "v1",
            "failed",
            f"{_NOT_UPDATED}the card data does not load: bad.{_UNCHANGED}",
        ),
        (
            _exits(1, "Traceback (most recent call last):\n  boom\n"),
            "v1",
            "failed",
            f"{_NOT_UPDATED}the fetch script failed (exit code 1).{_UNCHANGED}",
        ),
        (_exits(3, "fetch_cards: not updated\n"), "v2", "not_applied", ""),
        (
            _raises(subprocess.TimeoutExpired("fetch", 900)),
            "v1",
            "failed",
            f"{_NOT_UPDATED}the download did not finish within 15 minutes.{_UNCHANGED}",
        ),
        (
            _raises(OSError("no python")),
            "v1",
            "failed",
            (
                f"{_NOT_UPDATED}the fetch script could not be started: no python."
                f"{_UNCHANGED}"
            ),
        ),
        (
            _exits(2),
            "v1",
            "failed",
            f"{_NOT_UPDATED}the fetch script ended with exit code 2.{_UNCHANGED}",
        ),
    ],
    ids=[
        "updated",
        "up-to-date",
        "failed",
        "traceback",
        "exit-3",
        "timeout",
        "not-started",
        "other-exit",
    ],
)
def test_update_card_data_outcomes(
    monkeypatch: pytest.MonkeyPatch,
    run: _Run,
    after: str,
    status: str,
    message: str,
) -> None:
    found = _fetch(monkeypatch, run, "v1", after)
    assert (found.status, found.version, found.message) == (status, after, message)


def test_update_card_data_reads_a_multi_line_403(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    found = _fetch(monkeypatch, _exits(1, _FORBIDDEN), "v1", "v1")
    assert found.message == (
        f"{_NOT_UPDATED}could not download https://fabtcg.com/x: Client error "
        "'403 Forbidden' For more information check: "
        f"https://developer.mozilla.org/403 (fabtcg.com refused).{_UNCHANGED}"
    )


@pytest.mark.parametrize("argv", [["app.py"], ["app.py", "--test-db"]])
def test_update_card_data_passes_the_app_db(
    monkeypatch: pytest.MonkeyPatch, argv: list[str]
) -> None:
    monkeypatch.setattr(sys, "argv", argv)
    commands: list[list[str]] = []

    def run(command: list[str]) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    _fetch(monkeypatch, run, "v1", "v1")
    ((python, script, *options),) = commands
    assert python == sys.executable
    assert Path(script).name == "fetch_cards.py"
    assert Path(script).is_file()
    assert options == ["--db", str(services.db_path())]
    users = store_db.resolve_db_path()
    assert (services.db_path() == users) is ("--test-db" not in argv)


# --- Legality overrides (#25) -----------------------------------------------------


@pytest.fixture
def overridden_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Install the sample card data and an override banning Sink Below in CC.

    Yields the version.
    """
    fixtures = Path(__file__).parents[1] / "fixtures"
    files = {
        CARD_FILE: (fixtures / "cards_sample.csv").read_bytes(),
        LEGALITY_FILE: (fixtures / "legality_sample.json").read_bytes(),
    }
    sums = hash_file_content(files)
    version = card_data_version(dt.date(2026, 11, 15), hashlib.sha256(sums).hexdigest())
    folder = tmp_path / "cards" / version
    folder.mkdir(parents=True)
    for name, content in (files | {HASH_FILE: sums}).items():
        (folder / name).write_bytes(content)
    path = tmp_path / "overrides.toml"
    path.write_text('[[card]]\nname = "Sink Below"\ncc = "banned"\n', encoding="utf-8")
    monkeypatch.setattr(database_module, "DEFAULT_DATA_DIR", folder.parent)
    monkeypatch.setattr(overrides_module, "DEFAULT_OVERRIDES_FILE", path)
    services._card_database.clear()
    yield version
    services._card_database.clear()


def test_card_database_applies_overrides(overridden_data: str) -> None:
    assert services._card_database(overridden_data).get(SINK).banned[Format.CC]


def test_old_card_data_applies_overrides(overridden_data: str) -> None:
    assert services.load_old_card_data(overridden_data).get(SINK).banned[Format.CC]


def test_archived_rows_not_counted(
    clean_library: services.Library, clean_deck: int
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    services.create_matchup(clean_deck, DORI_NAME)
    key = CardKey(BRAVO_NAME)
    with get_session(clean_library.engine) as session:
        deck = repo.get_deck(session, clean_deck)
        plans.set_archived(session, deck, key, archived=True)
        plans.add_notices(session, deck, NoticeKind.ARCHIVED, [key])
        plans.add_notices(session, deck, NoticeKind.SUGGESTED, [CardKey("Nobody")])
        session.commit()
    view = services.matchups_tab(clean_deck)
    assert view is not None
    assert [row.plan.hero.name for row in view.rows] == [DORI_NAME]
    assert sum(view.counts.values()) == 1
    assert [row.plan.hero.name for row in view.archived] == [BRAVO_NAME]
    assert view.archived[0].reason == "archived"  # no live reason: legal here
    assert view.suggested == ()  # a suggestion for a hero that isn't open drops
    services.dismiss_matchup_notices(clean_deck)
    after = services.matchups_tab(clean_deck)
    assert after is not None
    assert after.archive_notices == ()


def test_archived_page_names_why_and_needs_no_attention(
    clean_library: services.Library, clean_deck: int
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    with get_session(clean_library.engine) as session:
        deck = repo.get_deck(session, clean_deck)
        plans.set_archived(session, deck, CardKey(BRAVO_NAME), archived=True)
        session.commit()
    page = services.matchup_page(clean_deck, pk(BRAVO_NAME))
    assert page is not None
    assert page.status is MatchupStatus.ARCHIVED
    assert page.archived_reason == "archived"
    assert page.reasons == ()
    services.create_matchup(clean_deck, DORI_NAME)
    live = services.matchup_page(clean_deck, pk(DORI_NAME))
    assert live is not None
    assert live.archived_reason is None


def test_archive_notice_keeps_the_summary_from_fading(
    clean_library: services.Library, clean_deck: int
) -> None:
    summary = CardUpdateSummary(
        from_version="v1",
        to_version="v2",
        cards=None,
        moved=(clean_deck,),
        unflagged_decks=(MovedDeck(deck_id=clean_deck, name="D", archived=("X",)),),
    )
    with get_session(clean_library.engine) as session:
        repo.set_card_update_summary(session, summary.model_dump_json())
        session.commit()
    assert services.take_quiet_card_update() is None
    assert services.pending_card_update() is not None


def test_create_selected_clears_the_suggestion_but_one_create_does_not(
    clean_library: services.Library, clean_deck: int
) -> None:
    with get_session(clean_library.engine) as session:
        deck = repo.get_deck(session, clean_deck)
        plans.add_notices(session, deck, NoticeKind.SUGGESTED, [CardKey(DORI_NAME)])
        session.commit()
    services.create_matchup(clean_deck, BRAVO_NAME)  # an unrelated single create
    view = services.matchups_tab(clean_deck)
    assert view is not None
    assert [entry.hero for entry in view.suggested] == [DORI_NAME]
    assert services.create_selected(clean_deck, [BRAVO_NAME]) == []  # has one already
    after = services.matchups_tab(clean_deck)
    assert after is not None
    assert after.suggested == ()  # Create selected clears the whole suggestion


def test_delete_variant_keeps_shared_rules(
    clean_library: services.Library, clean_deck: int
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    plain, first = pk(BRAVO_NAME), PlanKey(CardKey(BRAVO_NAME), PlanKind.FIRST)
    assert services.save_rule(clean_deck, _hero_draft("Shared"), None, plan=plain) == ()
    (shared,) = _hero_ids(clean_deck, plain)
    services.create_variant(clean_deck, first, [shared])
    assert services.save_rule(clean_deck, _hero_draft("Own"), None, plan=first) == ()
    rows = services.matchup_rules(clean_deck, first).hero_rules
    assert [(r.title, r.enabled, r.shared) for r in rows] == [
        ("Shared", True, "Also on in: Matchup"),
        ("Own", True, ""),
    ]
    off = services.matchup_rules(clean_deck, plain).hero_rules[1]
    assert (off.enabled, off.shared) == (False, "On in: Going first")
    assert services.rule_delete_impact(clean_deck, shared).on_in == (plain, first)
    impact = services.matchup_delete_impact(clean_deck, first)
    assert (impact.hero_rules, impact.last) == (1, False)
    services.delete_matchup(clean_deck, first)
    assert _hero_ids(clean_deck, plain) == [shared]


def _hero_ids(deck_id: int, plan: PlanKey) -> list[str]:
    return [r.rule_id for r in services.matchup_rules(deck_id, plan).hero_rules]


# --- Class and tag matchups (#134) ----------------------------------------------


def test_target_matchup_tab_dialog_and_page(
    clean_library: services.Library, clean_deck: int
) -> None:
    services.add_opponent_tag(clean_deck, "Wall", [BRAVO_NAME])
    services.create_matchup(clean_deck, DORI_NAME)
    options = {o.name: o for o in services.target_options(clean_deck)}
    guardian = options["@class:guardian"]
    assert guardian.label == "Guardian (class)"
    assert guardian.heroes
    assert options["@tag:Wall"].covers.startswith("Covers 1 hero: ")
    services.create_target(clean_deck, "@tag:Wall")
    services.create_target(clean_deck, "@class:guardian")
    with pytest.raises(ValueError, match="already"):
        services.create_target(clean_deck, "@tag:Wall")
    assert "@tag:Wall" not in {o.name for o in services.target_options(clean_deck)}

    view = services.matchups_tab(clean_deck)
    assert view is not None
    assert [(r.label, r.marker) for r in view.rows] == [
        (view.rows[0].label, ""),
        ("Guardian", "class"),
        ("Wall", "tag"),
    ]
    assert view.rows[0].plan.hero.name == DORI_NAME
    assert view.rows[2].covers == "covers 1 hero"
    covered = {row.hero: row.by for row in view.covered}
    assert covered[BRAVO_NAME] == "Guardian, Wall"
    assert BRAVO_NAME not in view.not_started_names

    page = services.matchup_page(clean_deck, PlanKey(CardKey("@tag:Wall")))
    assert page is not None
    assert page.title.endswith("vs. Wall")
    assert page.full_name is None
    assert page.target is not None
    assert (page.target.marker, page.target.heading) == ("tag", "Covers 1 hero")
    (line,) = page.target.heroes
    assert not line.own
    tags = services.tags_view(clean_deck)
    assert tags is not None

    # Without a hero the tag stays, because the matchup uses it.
    services.set_opponent_heroes(clean_deck, "Wall", [])
    tags = services.tags_view(clean_deck)
    assert tags is not None
    (wall,) = (t for t in tags.opponent.tags if t.tag == "Wall")
    assert wall.targeted
    page = services.matchup_page(clean_deck, PlanKey(CardKey("@tag:Wall")))
    assert page is not None
    assert page.target is not None
    assert page.target.empty_text == "Covers no hero yet. Tag heroes on the Tags tab."


def test_target_rule_delete_impact(
    clean_library: services.Library, clean_deck: int
) -> None:
    services.create_target(clean_deck, "@class:guardian")
    plan = PlanKey(CardKey("@class:guardian"))
    draft = rule_views.add_action(rule_views.new_draft(), "add_cut")
    (action,) = draft.actions
    assert isinstance(action, rule_views.AddCutDraft)
    draft = rule_views.replace_action(
        draft, dataclasses.replace(action, key=FILLERS[0])
    )
    assert services.save_rule(clean_deck, draft, None, plan=plan) == ()
    (row,) = services.matchup_rules(clean_deck, plan).hero_rules
    assert services.rule_delete_impact(clean_deck, row.rule_id).opponent == (
        "this target"
    )


def test_target_variant(clean_library: services.Library, clean_deck: int) -> None:
    services.create_target(clean_deck, "@class:guardian")
    key = CardKey("@class:guardian")
    options = services.variant_options(clean_deck, key.name)
    assert options.label == "Guardian (class)"
    first = PlanKey(key, PlanKind.FIRST)
    services.create_variant(clean_deck, first, [])
    page = services.matchup_page(clean_deck, first)
    assert page is not None
    assert page.plans == (PlanKey(key), first)
    assert page.shown == "Guardian — Going first"


def test_covered_is_empty_without_a_covering_target(
    clean_library: services.Library, clean_deck: int
) -> None:
    services.create_matchup(clean_deck, BRAVO_NAME)
    view = _tab(clean_deck)
    assert view.covered == ()
    assert view.all_started_text == "Every released hero has a matchup."
    services.add_opponent_tag(clean_deck, "Aaa", [DORI_NAME])
    services.create_target(clean_deck, "@tag:Aaa")
    view = _tab(clean_deck)
    assert view.all_started_text.endswith("or is covered by one.")
    # Targets sort among the heroes by their name, not after them.
    assert next(row.label for row in view.rows) == "Aaa"


def test_new_target_drops_its_heroes_from_the_banner(
    clean_library: services.Library, clean_deck: int
) -> None:
    with get_session(clean_library.engine) as session:
        deck = repo.get_deck(session, clean_deck)
        plans.add_notices(session, deck, NoticeKind.SUGGESTED, [CardKey(BRAVO_NAME)])
        session.commit()
    assert [entry.hero for entry in _tab(clean_deck).suggested] == [BRAVO_NAME]
    services.create_target(clean_deck, "@class:guardian")
    assert _tab(clean_deck).suggested == ()


def test_unreleased_covered_hero_stays_listed(
    monkeypatch: pytest.MonkeyPatch, unreleased_library: services.Library
) -> None:
    _on(monkeypatch, BEFORE_RELEASES)
    deck_id = _clean_deck_in(unreleased_library)
    services.add_opponent_tag(deck_id, "Wall", [SOON_HERO.name])
    services.create_target(deck_id, "@tag:Wall")
    for show in (True, False):
        services.set_show_unreleased(on=show)
        view = _tab(deck_id)
        assert [row.hero for row in view.covered] == [SOON_HERO.name]
        assert SOON_HERO.name not in {row.hero for row in view.unreleased}


# --- A hero rule saved after its matchup is gone (#110) ----------------------------

LIGHTNING_HERO = CardKey("Test Hero, Lightning")
WALL, GUARDIAN = CardKey("@tag:Wall"), CardKey("@class:guardian")
LIGHTNING = CardKey("@talent:lightning")
GONE_PLANS = (
    PlanKey(CardKey(BRAVO_NAME)),
    PlanKey(CardKey(BRAVO_NAME), PlanKind.FIRST),
    PlanKey(CardKey(BRAVO_NAME), PlanKind.SECOND),
    PlanKey(CardKey(BRAVO_NAME), PlanKind.CUSTOM, "Grind"),
    PlanKey(GUARDIAN),
    PlanKey(LIGHTNING),
    PlanKey(WALL),
    PlanKey(GUARDIAN, PlanKind.FIRST),
)


@pytest.fixture
def talent_library(
    monkeypatch: pytest.MonkeyPatch, engine: Engine, clean_db: CardDatabase
) -> services.Library:
    """Point the services at ``clean_db`` plus a hero with a talent."""
    hero = make_card(
        LIGHTNING_HERO.name,
        Pitch.WHITE,
        types=frozenset({"hero"}),
        talents=frozenset({"lightning"}),
    )
    cards = {card.key: card for card in clean_db} | {LIGHTNING_HERO: hero}
    found = services.Library(engine, CardDatabase(cards, version=clean_db.version))
    monkeypatch.setattr(services, "library", lambda: found)
    return found


def _make_plan(deck_id: int, plan: PlanKey) -> None:
    """Create the plan, after the plain matchup of its hero or target."""
    if plan.hero == WALL:
        services.add_opponent_tag(deck_id, "Wall", [BRAVO_NAME])
    if parse_target(plan.hero.name) is None:
        services.create_matchup(deck_id, plan.hero.name)
    else:
        services.create_target(deck_id, plan.hero.name)
    if plan.kind is not PlanKind.PLAIN:
        services.create_variant(deck_id, plan, [])


def _stored_rules(library: services.Library, deck_id: int) -> tuple[Rule, ...]:
    with get_session(library.engine) as session:
        return plans.list_rules(session, repo.get_deck(session, deck_id))


@pytest.mark.parametrize("plan", GONE_PLANS, ids=str)
def test_new_rule_of_a_deleted_matchup_is_not_saved(
    talent_library: services.Library, clean_deck: int, plan: PlanKey
) -> None:
    """Every kind of matchup, with or without a sibling plan left (#110)."""
    _make_plan(clean_deck, plan)
    services.delete_matchup(clean_deck, plan)
    with pytest.raises(plans.MatchupNotFoundError):
        services.save_rule(clean_deck, _hero_draft("Late"), None, plan=plan)
    assert _stored_rules(talent_library, clean_deck) == ()


def test_new_rule_of_a_renamed_variant_is_not_saved(
    clean_library: services.Library, clean_deck: int
) -> None:
    plan = PlanKey(CardKey(BRAVO_NAME), PlanKind.CUSTOM, "Grind")
    _make_plan(clean_deck, plan)
    services.rename_variant(clean_deck, plan, "Slow")
    with pytest.raises(plans.MatchupNotFoundError):
        services.save_rule(clean_deck, _hero_draft("Late"), None, plan=plan)
    assert _stored_rules(clean_library, clean_deck) == ()


@pytest.mark.parametrize(
    ("gone", "kept"),
    [(CardKey(BRAVO_NAME), GUARDIAN), (GUARDIAN, CardKey(BRAVO_NAME))],
    ids=["hero under a class", "class over a hero"],
)
def test_covering_matchup_does_not_take_a_deleted_ones_rule(
    clean_library: services.Library, clean_deck: int, gone: CardKey, kept: CardKey
) -> None:
    for key in (gone, kept):
        _make_plan(clean_deck, PlanKey(key))
    services.delete_matchup(clean_deck, PlanKey(gone))
    with pytest.raises(plans.MatchupNotFoundError):
        services.save_rule(clean_deck, _hero_draft("Late"), None, plan=PlanKey(gone))
    assert _stored_rules(clean_library, clean_deck) == ()


def test_shared_rule_edit_survives_the_open_plans_delete(
    clean_library: services.Library, clean_deck: int
) -> None:
    """Owner decision (#110): the rule still has a plan, so the edit is kept."""
    plain, first = pk(BRAVO_NAME), PlanKey(CardKey(BRAVO_NAME), PlanKind.FIRST)
    services.create_matchup(clean_deck, BRAVO_NAME)
    services.save_rule(clean_deck, _hero_draft("Shared"), None, plan=plain)
    (shared,) = _hero_ids(clean_deck, plain)
    services.create_variant(clean_deck, first, [shared])
    services.delete_matchup(clean_deck, first)
    assert services.save_rule(clean_deck, _hero_draft("New"), shared, plan=first) == ()
    (rule,) = _stored_rules(clean_library, clean_deck)
    assert (rule.id, rule.name) == (shared, "New")


def test_new_rule_of_a_renamed_tag_matchup_is_not_saved(
    clean_library: services.Library, clean_deck: int
) -> None:
    _make_plan(clean_deck, PlanKey(WALL))
    services.rename_opponent_tag(clean_deck, "Wall", "Fort")
    with pytest.raises(plans.MatchupNotFoundError):
        services.save_rule(clean_deck, _hero_draft("Late"), None, plan=PlanKey(WALL))
    assert _stored_rules(clean_library, clean_deck) == ()
