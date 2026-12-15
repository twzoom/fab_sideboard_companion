"""Tests of the deck services: the deck list and the deck page."""

import datetime as dt
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.cards.database import CardDatabase, UnknownCardError
from fab_sideboard_companion.domain.enums import FlagLevel, Format, PdfSplitMode
from fab_sideboard_companion.formats.validate import (
    CARDS_UNRELEASED,
    DECKLIST_UNDER_MAX,
)
from fab_sideboard_companion.store import repo
from fab_sideboard_companion.store.db import get_session
from tests.services.services_helpers import (
    DORINTHEA,
    LINK,
    SINK,
    _sage_deck,
    import_new,
    lose_cards,
)

if TYPE_CHECKING:
    from collections.abc import Callable


# --- Deck list -----------------------------------------------------------------------


def test_list_decks_carries_the_modified_time(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    import_new(text_export())
    (row,) = services.list_decks()
    assert row.modified.startswith("today, ")


def modified_at(library: services.core.Library, deck_id: int) -> dt.datetime:
    with get_session(library.engine) as session:
        return repo.get_deck(session, deck_id).modified_at


def test_rename_deck(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    before = modified_at(library, deck_id)
    assert services.rename_deck(deck_id, "  Kano Aggro (old list)  ") == (
        "Kano Aggro (old list)"
    )
    view = services.deck_view(deck_id)
    assert view.name == "Kano Aggro (old list)"
    assert view.fabrary_name == "Test deck"  # Fabrary's name is not touched
    assert modified_at(library, deck_id) >= before
    # A name another deck has is fine.
    other = import_new(text_export(name="Other").split("\nSee the full")[0])
    assert services.rename_deck(other, "Kano Aggro (old list)")


def test_rename_deck_refuses_blank(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    for blank in ("", "   "):
        with pytest.raises(ValueError, match="can't be blank"):
            services.rename_deck(deck_id, blank)
    assert services.deck_view(deck_id).name == "Test deck"
    with pytest.raises(repo.DeckNotFoundError):
        services.rename_deck(deck_id + 99, "X")


# --- Deck page -----------------------------------------------------------------------


def test_deck_view(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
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
    assert view.loadout_pick is None
    assert view.problem is None


def test_deck_checks_warn_about_cards_unreleased_on_the_system_date(
    library: services.core.Library,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deck_id = import_new(text_export())
    flags = services.deck_view(deck_id).flags
    assert flags is not None
    assert CARDS_UNRELEASED not in {flag.code for flag in flags}
    assert services.core.today() == dt.datetime.now().astimezone().date()
    monkeypatch.setattr(services.core, "today", lambda: dt.date(2000, 1, 1))
    flags = services.deck_view(deck_id).flags
    assert flags is not None
    (unreleased,) = [flag for flag in flags if flag.code == CARDS_UNRELEASED]
    assert unreleased.message.startswith("Not released yet: ")


def test_sage_deck_checks(sage_library: services.core.Library) -> None:
    deck_id = _sage_deck(sage_library)
    flags = services.deck_view(deck_id).flags
    (under,) = [flag for flag in flags if flag.code == DECKLIST_UNDER_MAX]
    assert "55" in under.message


def test_deck_view_when_the_card_data_moved_on(
    library: services.core.Library,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    text_export: Callable[..., str],
) -> None:
    deck_id = import_new(text_export())
    fewer = CardDatabase(
        {c.key: c for c in db if c.key != DORINTHEA}, version="sample-2"
    )
    monkeypatch.setattr(
        services.core, "library", lambda: services.core.Library(library.engine, fewer)
    )
    view = services.deck_view(deck_id)
    assert view.problem is not None
    assert "can't be read with the card data sample-2" in view.problem
    assert view.metrics == ()
    assert view.loadout_pick is None


def test_split_mode_and_delete(
    library: services.core.Library, text_export: Callable[..., str]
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


def test_deck_view_shows_a_missing_card_as_an_error(
    monkeypatch: pytest.MonkeyPatch,
    library: services.core.Library,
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


def test_list_decks_counts_the_main_deck_by_pitch(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    (row,) = services.list_decks()
    view = services.deck_view(deck_id)
    main = next(zone for zone in view.zones if zone.label == "Main")
    expected = [0, 0, 0, 0, 0, 0]
    for line in main.lines:
        expected[line.key.pitch] += line.count
    expected[-1] = sum(
        zone.total for zone in view.zones if zone.label.endswith("equipment")
    )
    assert sum(expected) > 0
    assert row.pitch_counts == tuple(expected)


def test_list_decks_without_pitch_counts_for_an_unreadable_deck(
    monkeypatch: pytest.MonkeyPatch,
    library: services.core.Library,
    text_export: Callable[..., str],
) -> None:
    import_new(text_export())

    def unreadable(*_args: object) -> None:
        msg = "Sink Below (red)"
        raise UnknownCardError(msg, [])

    monkeypatch.setattr(repo, "load_latest", unreadable)
    (row,) = services.list_decks()
    assert row.pitch_counts == ()
