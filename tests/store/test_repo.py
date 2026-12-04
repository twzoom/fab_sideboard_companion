"""Tests for the deck repository."""

from collections import Counter
from datetime import UTC, datetime
from typing import TYPE_CHECKING, cast

import pytest
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from fab_sideboard_companion.cards.database import CardDatabase, UnknownCardError
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList, DeckZone
from fab_sideboard_companion.domain.enums import (
    EquipZone,
    FlagLevel,
    Format,
    PdfSplitMode,
    Pitch,
    PitchDisplay,
    TurnOrder,
)
from fab_sideboard_companion.domain.hero_names import (
    DEFAULT_HERO_NICKNAMES,
    HeroNicknames,
)
from fab_sideboard_companion.domain.pitch_warning import (
    ColorWarning,
    PitchWarningSettings,
)
from fab_sideboard_companion.store import repo
from fab_sideboard_companion.store.db import (
    dispose_engines,
    get_engine,
    get_session,
    upgrade_database,
)
from fab_sideboard_companion.store.models import (
    AppSetting,
    Deck,
    DeckVersion,
    DeckVersionCard,
    decode_choice,
)
from fab_sideboard_companion.store.repo import (
    CARD_DOES_NOT_FIT,
    CARD_NOT_IN_DATA,
    PITCH_DISPLAY_SETTING,
    DeckNotFoundError,
    LeftOutReason,
    NoDeckVersionError,
    add_version,
    create_deck,
    delete_card_update_summary,
    delete_deck,
    delete_pdf_layout,
    find_decks_by_link,
    get_card_data_applied,
    get_card_update_summary,
    get_deck,
    get_hero_nicknames,
    get_pdf_layout,
    get_pitch_display,
    get_pitch_warning,
    get_print_needs_attention,
    get_show_unreleased,
    latest_version,
    latest_version_id,
    left_out_flags,
    list_decks,
    load_latest,
    newest_deck_id,
    set_card_data_applied,
    set_card_db_version,
    set_card_update_summary,
    set_fabrary_name,
    set_hero,
    set_hero_nicknames,
    set_link,
    set_loadout_choice,
    set_modular_zones,
    set_pdf_layout,
    set_pdf_split_mode,
    set_pitch_display,
    set_pitch_warning,
    set_print_needs_attention,
    set_show_unreleased,
    set_turn_order_default,
    update_deck,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from sqlalchemy import Engine
    from sqlalchemy.engine.interfaces import DBAPIConnection
    from sqlalchemy.pool import ConnectionPoolEntry

LINK = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
OTHER_LINK = "01ARZ3NDEKTSV4RRFFQ69G5FAW"
THIRD_LINK = "01ARZ3NDEKTSV4RRFFQ69G5FAX"
CARD_DB_VERSION = "v8.2.0"
DASH = CardKey("Dash, Inventor Extraordinaire")
KAYO = CardKey("Kayo, Armed and Dangerous")
SINGULARITY = CardKey("Singularity", Pitch.RED)
BALL_LIGHTNING = CardKey("Ball Lightning", Pitch.RED)
BATTERY_PACK = CardKey("Evo Battery Pack", Pitch.YELLOW)
HEAD = CardKey("Teklo Base Head")
BLASTER = CardKey("Teklo Blaster")
LEGS = CardKey("Achilles Accelerator")
ARAKNI = CardKey("Arakni, Redback")


def first_list(db: CardDatabase) -> DeckList:
    return DeckList(
        DASH,
        db,
        main={SINGULARITY: 3, BATTERY_PACK: 1, BALL_LIGHTNING: 3},
        default_loadout={HEAD: 1, BLASTER: 1},
        side_cards={BALL_LIGHTNING: 1, SINGULARITY: 1},
        side_equipment={LEGS: 1},
        demi_heroes={ARAKNI: 1},
    )


def second_list(db: CardDatabase) -> DeckList:
    return DeckList(
        DASH,
        db,
        main={SINGULARITY: 2, BALL_LIGHTNING: 3},
        default_loadout={BLASTER: 1},
        side_cards={SINGULARITY: 2, BATTERY_PACK: 1},
        side_equipment={HEAD: 1, LEGS: 1},
    )


def new_deck(session: Session, db: CardDatabase, name: str = "Dash") -> Deck:
    return create_deck(
        session,
        name=name,
        deck_format=Format.CC,
        decklist=first_list(db),
        card_db_version=CARD_DB_VERSION,
    )


def deck_id(deck: Deck) -> int:
    assert deck.id is not None
    return deck.id


def test_create_deck_stores_the_first_version(
    session: Session, card_db: CardDatabase
) -> None:
    saved_id = deck_id(new_deck(session, card_db))  # flushed: the id is set
    session.commit()
    session.expunge_all()

    loaded = get_deck(session, saved_id)
    assert loaded.name == "Dash"
    assert loaded.format is Format.CC
    assert loaded.hero_key == DASH
    assert loaded.card_db_version == CARD_DB_VERSION
    assert loaded.fabrary_link is None
    assert loaded.turn_order_default is TurnOrder.SECOND
    assert loaded.default_loadout_choice is None
    assert loaded.pdf_split_mode is PdfSplitMode.INFER
    assert len(session.exec(select(DeckVersion)).all()) == 1
    assert latest_version(session, loaded, card_db) == first_list(card_db)


def test_nothing_is_committed_by_the_repository(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    set_link(session, deck, LINK)
    add_version(session, deck, second_list(card_db))
    session.rollback()
    assert list_decks(session) == []
    assert session.exec(select(DeckVersion)).all() == []
    assert session.exec(select(DeckVersionCard)).all() == []


def test_deck_reloads_last_state(tmp_path: Path, card_db: CardDatabase) -> None:
    db_file = tmp_path / "library.db"
    upgrade_database(db_file)
    with get_session(get_engine(db_file)) as session:
        deck = new_deck(session, card_db)
        set_link(session, deck, LINK)
        add_version(session, deck, second_list(card_db))
        saved_id = deck_id(deck)
        session.commit()
    dispose_engines()

    with get_session(get_engine(db_file)) as session:
        loaded = get_deck(session, saved_id)
        assert [d.id for d in list_decks(session)] == [saved_id]
        assert find_decks_by_link(session, LINK) == [loaded]
        assert loaded.hero_key == DASH
        assert loaded.format is Format.CC
        assert latest_version(session, loaded, card_db) == second_list(card_db)


def test_find_decks_by_link(session: Session, card_db: CardDatabase) -> None:
    linked = new_deck(session, card_db, "Linked")
    unlinked_id = deck_id(new_deck(session, card_db, "Unlinked"))
    set_link(session, linked, LINK)
    linked_id = deck_id(linked)
    session.commit()
    session.expunge_all()

    assert [d.id for d in find_decks_by_link(session, LINK)] == [linked_id]
    assert find_decks_by_link(session, OTHER_LINK) == []
    assert get_deck(session, unlinked_id).fabrary_link is None


def test_get_deck_unknown_id_raises(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db)
    with pytest.raises(DeckNotFoundError, match=f"id {deck_id(deck) + 1}"):
        get_deck(session, deck_id(deck) + 1)


def test_list_decks_newest_modified_first(
    session: Session, card_db: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert list_decks(session) == []
    same = datetime(2026, 1, 1, tzinfo=UTC)
    monkeypatch.setattr(repo, "_now", lambda: same)
    names = ["beta", "alpha", "Alpha", "Gamma"]
    ids = [deck_id(new_deck(session, card_db, name)) for name in names]
    session.commit()
    # All stamped alike: the highest id first, whatever the names.
    assert [deck.id for deck in list_decks(session)] == ids[::-1]
    for deck_number, day in ((0, 5), (1, 9), (2, 2)):
        get_deck(session, ids[deck_number]).modified_at = datetime(
            2026, 2, day, tzinfo=UTC
        )
    session.commit()
    # Gamma (still January) is last; then the day-2 deck, day 5, day 9 first.
    assert [deck.id for deck in list_decks(session)] == [
        ids[1],
        ids[0],
        ids[2],
        ids[3],
    ]


def test_latest_version_is_the_highest_id(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    newest = add_version(session, deck, second_list(card_db))
    # A newer version with an older timestamp still wins: order is by id.
    newest.imported_at = datetime(2000, 1, 1, tzinfo=UTC)
    session.add(newest)
    session.commit()
    versions = session.exec(select(DeckVersion)).all()
    assert len(versions) == 2
    assert max(v.id or 0 for v in versions) == newest.id
    assert latest_version(session, deck, card_db) == second_list(card_db)


def test_add_version_keeps_older_versions(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    first = session.exec(select(DeckVersion)).one()
    before = session.exec(
        select(DeckVersionCard).where(DeckVersionCard.version_id == first.id)
    ).all()
    add_version(session, deck, second_list(card_db))
    session.commit()
    after = session.exec(
        select(DeckVersionCard).where(DeckVersionCard.version_id == first.id)
    ).all()
    assert [(r.zone, r.name, r.pitch, r.count) for r in after] == [
        (r.zone, r.name, r.pitch, r.count) for r in before
    ]


def test_versions_belong_to_their_deck(session: Session, card_db: CardDatabase) -> None:
    first = new_deck(session, card_db, "First")
    second = new_deck(session, card_db, "Second")
    add_version(session, second, second_list(card_db))
    session.commit()
    assert latest_version(session, first, card_db) == first_list(card_db)
    assert latest_version(session, second, card_db) == second_list(card_db)


def test_latest_version_without_versions_raises(
    session: Session, card_db: CardDatabase
) -> None:
    deck = Deck(
        name="Bare",
        format=Format.CC,
        hero_name=DASH.name,
        card_db_version=CARD_DB_VERSION,
    )
    session.add(deck)
    session.commit()
    with pytest.raises(NoDeckVersionError, match="Bare"):
        latest_version(session, deck, card_db)
    with pytest.raises(NoDeckVersionError, match="Bare"):
        latest_version_id(session, deck)


def test_latest_version_id_is_the_newest(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    first = latest_version_id(session, deck)
    version = add_version(session, deck, second_list(card_db))
    assert latest_version_id(session, deck) == version.id
    assert version.id is not None
    assert version.id > first


def test_newest_deck_id(session: Session, card_db: CardDatabase) -> None:
    assert newest_deck_id(session) is None
    first = deck_id(new_deck(session, card_db, "A"))
    second = deck_id(new_deck(session, card_db, "B"))
    assert newest_deck_id(session) == second
    assert second > first


def test_deck_ids_are_never_reused(session: Session, card_db: CardDatabase) -> None:
    """AUTOINCREMENT: the newest id stays after its deck is deleted."""
    new_deck(session, card_db, "A")
    newest = deck_id(new_deck(session, card_db, "B"))
    delete_deck(session, get_deck(session, newest))
    session.commit()
    assert newest_deck_id(session) == newest
    assert deck_id(new_deck(session, card_db, "C")) == newest + 1


def test_delete_deck_cascades(session: Session, card_db: CardDatabase) -> None:
    keep = new_deck(session, card_db, "Keep")
    gone = new_deck(session, card_db, "Gone")
    add_version(session, gone, second_list(card_db))
    set_link(session, gone, LINK)
    keep_id, gone_id = deck_id(keep), deck_id(gone)
    session.commit()
    delete_deck(session, get_deck(session, gone_id))
    session.commit()
    with pytest.raises(DeckNotFoundError):
        get_deck(session, gone_id)
    versions = session.exec(select(DeckVersion)).all()
    assert [version.deck_id for version in versions] == [keep_id]
    cards = session.exec(select(DeckVersionCard)).all()
    assert cards
    assert {card.version_id for card in cards} == {version.id for version in versions}
    assert find_decks_by_link(session, LINK) == []
    assert latest_version(session, get_deck(session, keep_id), card_db) == (
        first_list(card_db)
    )


def test_delete_deck_is_undone_by_a_rollback(
    session: Session, card_db: CardDatabase
) -> None:
    saved_id = deck_id(new_deck(session, card_db))
    session.commit()
    delete_deck(session, get_deck(session, saved_id))
    session.rollback()
    assert latest_version(session, get_deck(session, saved_id), card_db) == (
        first_list(card_db)
    )


def test_delete_deck_needs_foreign_keys(tmp_path: Path, card_db: CardDatabase) -> None:
    """Without enforced foreign keys the cascade would silently not run."""
    path = tmp_path / "no_fk.db"
    upgrade_database(path)
    engine = get_engine(path)

    @event.listens_for(engine, "connect")
    def _off(connection: DBAPIConnection, record: ConnectionPoolEntry) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=OFF")
        cursor.close()

    engine.dispose()  # new connections run the listener after the app's
    with get_session(engine) as session:
        deck = new_deck(session, card_db)
        session.commit()
        with pytest.raises(ValueError, match="Foreign keys are off"):
            delete_deck(session, deck)
        assert list_decks(session) == [deck]
    dispose_engines()


def test_set_pdf_split_mode(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db)
    set_pdf_split_mode(session, deck, PdfSplitMode.KEEP)
    saved_id = deck_id(deck)
    session.commit()
    session.expunge_all()
    assert get_deck(session, saved_id).pdf_split_mode is PdfSplitMode.KEEP
    set_pdf_split_mode(session, get_deck(session, saved_id), PdfSplitMode.INFER)
    session.commit()
    assert get_deck(session, saved_id).pdf_split_mode is PdfSplitMode.INFER


def test_update_deck(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db)
    update_deck(session, deck)
    assert (deck.name, deck.format, deck.card_db_version) == (
        "Dash",
        Format.CC,
        CARD_DB_VERSION,
    )
    update_deck(
        session, deck, name="Renamed", deck_format=Format.SAGE, card_db_version="v9"
    )
    saved_id = deck_id(deck)
    session.commit()
    session.expunge_all()
    loaded = get_deck(session, saved_id)
    assert (loaded.name, loaded.format, loaded.card_db_version) == (
        "Renamed",
        Format.SAGE,
        "v9",
    )


def test_update_deck_rejects_blanks(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db)
    with pytest.raises(ValueError, match="name must not be blank"):
        update_deck(session, deck, name=" ")
    with pytest.raises(ValueError, match="card_db_version must not be blank"):
        update_deck(session, deck, name="Renamed", card_db_version="")
    assert (deck.name, deck.card_db_version) == ("Dash", CARD_DB_VERSION)


def test_set_loadout_choice(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db)
    set_loadout_choice(session, deck, {HEAD: 1})
    saved_id = deck_id(deck)
    session.commit()
    session.expunge_all()
    loaded = get_deck(session, saved_id)
    assert decode_choice(loaded.default_loadout_choice) == Counter({HEAD: 1})
    set_loadout_choice(session, loaded, None)
    session.commit()
    assert get_deck(session, saved_id).default_loadout_choice is None


def test_modular_zones_round_trip(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db)
    plating = CardKey("Adaptive Plating")
    zones = ((EquipZone.CHEST, plating), (EquipZone.LEGS, plating))
    set_modular_zones(session, deck, zones)
    saved_id = deck_id(deck)
    session.commit()
    session.expunge_all()
    loaded = get_deck(session, saved_id)
    assert load_latest(session, loaded, card_db).modular_zones == zones
    set_modular_zones(session, loaded, ())
    session.commit()
    assert get_deck(session, saved_id).default_modular_zones is None
    assert load_latest(session, loaded, card_db).modular_zones == ()


def test_new_writers_need_a_saved_deck(session: Session) -> None:
    deck = unsaved_deck()
    with session.no_autoflush:
        session.add(deck)
        with pytest.raises(ValueError, match="saved"):
            update_deck(session, deck, name="X")
        with pytest.raises(ValueError, match="saved"):
            set_loadout_choice(session, deck, None)
        with pytest.raises(ValueError, match="saved"):
            set_modular_zones(session, deck, ())
        with pytest.raises(ValueError, match="saved"):
            set_pdf_split_mode(session, deck, PdfSplitMode.KEEP)
        with pytest.raises(ValueError, match="saved"):
            delete_deck(session, deck)
    session.expunge(deck)
    assert list_decks(session) == []


def test_add_version_rejects_another_hero(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    kayo = DeckList(KAYO, card_db, main={BALL_LIGHTNING: 1})
    with pytest.raises(ValueError, match="update the deck's hero first"):
        add_version(session, deck, kayo)


def unsaved_deck() -> Deck:
    return Deck(
        name="Unsaved",
        format=Format.CC,
        hero_name=DASH.name,
        card_db_version=CARD_DB_VERSION,
    )


def test_add_version_needs_a_saved_deck(
    session: Session, card_db: CardDatabase
) -> None:
    deck = unsaved_deck()
    with session.no_autoflush:
        session.add(deck)
        with pytest.raises(ValueError, match="saved"):
            add_version(session, deck, first_list(card_db))


def test_set_link_needs_a_saved_deck(session: Session) -> None:
    deck = unsaved_deck()
    with session.no_autoflush:
        session.add(deck)
        with pytest.raises(ValueError, match="saved"):
            set_link(session, deck, LINK)
    session.expunge(deck)
    assert list_decks(session) == []


def test_set_hero_needs_a_saved_deck(session: Session) -> None:
    deck = unsaved_deck()
    with session.no_autoflush:
        session.add(deck)
        with pytest.raises(ValueError, match="saved"):
            set_hero(session, deck, KAYO)
        assert deck.hero_name == DASH.name
    session.expunge(deck)
    assert list_decks(session) == []


@pytest.mark.parametrize("version", ["", "  "])
def test_create_deck_rejects_a_blank_card_db_version(
    session: Session, card_db: CardDatabase, version: str
) -> None:
    with pytest.raises(ValueError, match="card_db_version"):
        create_deck(
            session,
            name="Dash",
            deck_format=Format.CC,
            decklist=first_list(card_db),
            card_db_version=version,
        )
    assert list_decks(session) == []


def test_set_hero_then_add_version(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db)
    kayo = DeckList(KAYO, card_db, main={BALL_LIGHTNING: 1})
    set_hero(session, deck, KAYO)
    add_version(session, deck, kayo)
    saved_id = deck_id(deck)
    session.commit()
    session.expunge_all()
    loaded = get_deck(session, saved_id)
    assert loaded.hero_key == KAYO
    assert latest_version(session, loaded, card_db) == kayo


def test_link_is_optional(session: Session, card_db: CardDatabase) -> None:
    new_deck(session, card_db, "A")
    new_deck(session, card_db, "B")
    session.commit()
    assert [deck.fabrary_link for deck in list_decks(session)] == [None, None]


def test_two_decks_may_share_a_link(session: Session, card_db: CardDatabase) -> None:
    holder = new_deck(session, card_db, "Holder")
    other = new_deck(session, card_db, "Other")
    set_link(session, holder, LINK)
    session.commit()
    other.fabrary_link = LINK
    session.add(other)
    session.commit()
    assert len(find_decks_by_link(session, LINK)) == 2


def test_find_decks_by_link_orders_by_modified_at(
    session: Session, card_db: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    times = iter(datetime(2026, 1, day, tzinfo=UTC) for day in range(1, 30))
    monkeypatch.setattr(repo, "_now", lambda: next(times))
    old = new_deck(session, card_db, "Old")
    new = new_deck(session, card_db, "New")
    tie_low = new_deck(session, card_db, "Low")
    tie_high = new_deck(session, card_db, "High")
    for deck in (old, new, tie_low, tie_high):
        deck.fabrary_link = LINK
    old.modified_at = datetime(2026, 2, 1, tzinfo=UTC)
    new.modified_at = datetime(2026, 3, 1, tzinfo=UTC)
    tie_low.modified_at = tie_high.modified_at = datetime(2026, 2, 15, tzinfo=UTC)
    session.flush()
    found = find_decks_by_link(session, LINK)
    assert [d.name for d in found] == ["New", "High", "Low", "Old"]
    assert found[0] is new
    assert find_decks_by_link(session, OTHER_LINK) == []


def test_create_deck_stores_fabrary_name_and_modified_at(
    session: Session, card_db: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    stamp = datetime(2026, 5, 6, 7, 8, 9, tzinfo=UTC)
    monkeypatch.setattr(repo, "_now", lambda: stamp)
    deck = new_deck(session, card_db, "Own")
    set_fabrary_name(session, deck, "Their name")
    plain = new_deck(session, card_db, "Plain")
    session.commit()
    deck_ids = deck_id(deck), deck_id(plain)
    session.expunge_all()
    loaded = get_deck(session, deck_ids[0])
    assert (loaded.name, loaded.fabrary_name) == ("Own", "Their name")
    assert loaded.modified_at == stamp
    assert get_deck(session, deck_ids[1]).fabrary_name is None


def _w_update(session: Session, deck: Deck, db: CardDatabase) -> None:
    update_deck(session, deck, name="Renamed")


def _w_fabrary_name(session: Session, deck: Deck, db: CardDatabase) -> None:
    set_fabrary_name(session, deck, "Renamed")


def _w_hero(session: Session, deck: Deck, db: CardDatabase) -> None:
    set_hero(session, deck, KAYO)


def _w_link(session: Session, deck: Deck, db: CardDatabase) -> None:
    set_link(session, deck, LINK)


def _w_version(session: Session, deck: Deck, db: CardDatabase) -> None:
    add_version(session, deck, second_list(db))


def _w_loadout(session: Session, deck: Deck, db: CardDatabase) -> None:
    set_loadout_choice(session, deck, None)


def _w_split(session: Session, deck: Deck, db: CardDatabase) -> None:
    set_pdf_split_mode(session, deck, PdfSplitMode.KEEP)


@pytest.mark.parametrize(
    "writer",
    [_w_update, _w_fabrary_name, _w_hero, _w_link, _w_version, _w_loadout, _w_split],
)
def test_every_deck_writer_stamps_modified_at(
    session: Session,
    card_db: CardDatabase,
    monkeypatch: pytest.MonkeyPatch,
    writer: Callable[[Session, Deck, CardDatabase], None],
) -> None:
    deck = new_deck(session, card_db)
    later = datetime(2030, 1, 1, tzinfo=UTC)
    monkeypatch.setattr(repo, "_now", lambda: later)
    assert deck.modified_at != later
    writer(session, deck, card_db)
    assert deck.modified_at == later


def test_set_fabrary_name_refuses_a_blank_name(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    with pytest.raises(ValueError, match="fabrary_name"):
        set_fabrary_name(session, deck, " ")
    assert deck.fabrary_name is None
    set_fabrary_name(session, deck, "Name")
    set_fabrary_name(session, deck, None)
    assert deck.fabrary_name is None


def test_set_link_keeps_other_decks_links(
    session: Session, card_db: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    holder = new_deck(session, card_db, "Holder")
    taker = new_deck(session, card_db, "Taker")
    set_link(session, holder, LINK)
    stamp = holder.modified_at
    later = datetime(2032, 1, 1, tzinfo=UTC)
    monkeypatch.setattr(repo, "_now", lambda: later)
    assert set_link(session, taker, LINK) is None
    assert holder.fabrary_link == LINK
    assert holder.modified_at == stamp
    assert taker.modified_at == later
    assert find_decks_by_link(session, LINK) == [taker, holder]


def test_set_link_own_link_or_none(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db)
    set_link(session, deck, LINK)
    set_link(session, deck, LINK)
    assert deck.fabrary_link == LINK
    set_link(session, deck, None)
    session.commit()
    assert find_decks_by_link(session, LINK) == []
    assert get_deck(session, deck_id(deck)).fabrary_link is None


NOT_DECK_IDS = [
    "",
    "  ",
    LINK.lower(),
    f" {LINK} ",
    LINK[:-1],
    "01ARZ3NDEKTSV4RRFFQ69G5FAI",
    f"https://fabrary.net/decks/{LINK}",
]


@pytest.mark.parametrize("link", NOT_DECK_IDS)
def test_set_link_rejects_a_non_canonical_link(
    session: Session, card_db: CardDatabase, link: str
) -> None:
    deck = new_deck(session, card_db)
    set_link(session, deck, LINK)
    with pytest.raises(ValueError, match="not a Fabrary deck id"):
        set_link(session, deck, link)
    assert deck.fabrary_link == LINK


@pytest.mark.parametrize("link", NOT_DECK_IDS)
def test_find_decks_by_link_rejects_a_non_canonical_link(
    session: Session, link: str
) -> None:
    with pytest.raises(ValueError, match="not a Fabrary deck id"):
        find_decks_by_link(session, link)


def test_session_is_usable_after_a_rolled_back_integrity_error(
    session: Session, card_db: CardDatabase
) -> None:
    holder = new_deck(session, card_db, "Holder")
    other = new_deck(session, card_db, "Other")
    set_link(session, holder, LINK)
    session.commit()
    other.hero_pitch = 9
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()

    set_link(session, other, LINK)
    session.commit()
    assert [deck.fabrary_link for deck in list_decks(session)] == [LINK, LINK]


def version_count_and_links(session: Session) -> tuple[int, list[str | None]]:
    versions = len(session.exec(select(DeckVersion)).all())
    return versions, [deck.fabrary_link for deck in list_decks(session)]


def foreign_calls(card_db: CardDatabase) -> list[Callable[[Session, Deck], object]]:
    return [
        lambda s, d: set_link(s, d, LINK),
        lambda s, d: set_link(s, d, None),
        lambda s, d: set_hero(s, d, KAYO),
        lambda s, d: add_version(s, d, second_list(card_db)),
        lambda s, d: latest_version(s, d, card_db),
        lambda s, d: set_pdf_split_mode(s, d, PdfSplitMode.KEEP),
        delete_deck,
    ]


FOREIGN_CALLS = 7


@pytest.mark.parametrize("call", range(FOREIGN_CALLS))
def test_detached_deck_is_rejected_before_any_change(
    engine: Engine, card_db: CardDatabase, call: int
) -> None:
    with Session(engine) as first:
        deck = new_deck(first, card_db)
        set_link(first, deck, LINK)
        first.commit()
    # ``deck`` is now detached (and expired).
    with Session(engine) as second:
        before = version_count_and_links(second)
        with pytest.raises(ValueError, match="not loaded in this session"):
            foreign_calls(card_db)[call](second, deck)
        assert version_count_and_links(second) == before
        assert before == (1, [LINK])


@pytest.mark.parametrize("call", range(FOREIGN_CALLS))
def test_deck_from_another_session_is_rejected(
    engine: Engine, card_db: CardDatabase, call: int
) -> None:
    with Session(engine) as first, Session(engine) as second:
        deck = new_deck(first, card_db)
        set_link(first, deck, LINK)
        first.commit()
        before = version_count_and_links(second)
        with pytest.raises(ValueError, match="get_deck"):
            foreign_calls(card_db)[call](second, deck)
        assert not second.new
        assert not second.dirty
        assert not first.dirty
        assert version_count_and_links(second) == before
        assert before == (1, [LINK])


# --- App settings ------------------------------------------------------------


def test_pitch_display_defaults_to_text_and_round_trips(session: Session) -> None:
    assert get_pitch_display(session) is PitchDisplay.TEXT
    set_pitch_display(session, PitchDisplay.DOTS)
    session.commit()
    assert get_pitch_display(session) is PitchDisplay.DOTS
    set_pitch_display(session, PitchDisplay.TEXT)
    session.commit()
    assert get_pitch_display(session) is PitchDisplay.TEXT
    assert len(session.exec(select(AppSetting)).all()) == 1


def test_pitch_display_persists_in_the_file(tmp_path: Path) -> None:
    """Saved app-wide in the database, so a new session (app start) sees it."""
    target = tmp_path / "settings.db"
    upgrade_database(target)
    with get_session(get_engine(target)) as first:
        set_pitch_display(first, PitchDisplay.DOTS)
        first.commit()
    dispose_engines()
    with get_session(get_engine(target)) as second:
        assert get_pitch_display(second) is PitchDisplay.DOTS


def test_unknown_stored_pitch_display_reads_as_text(
    session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    session.add(AppSetting(name=PITCH_DISPLAY_SETTING, value="sparkles"))
    session.flush()
    assert get_pitch_display(session) is PitchDisplay.TEXT
    assert "sparkles" in caplog.text


def test_pitch_display_must_be_the_enum(session: Session) -> None:
    with pytest.raises(TypeError, match="PitchDisplay"):
        set_pitch_display(session, cast("PitchDisplay", "dots"))


def test_pdf_layout_starts_unset(session: Session) -> None:
    assert get_pdf_layout(session) is None


def test_pdf_layout_set_get_and_overwrite(session: Session) -> None:
    set_pdf_layout(session, '{"columns": 2}')
    session.commit()
    assert get_pdf_layout(session) == '{"columns": 2}'
    set_pdf_layout(session, "any text")
    session.commit()
    assert get_pdf_layout(session) == "any text"
    (row,) = session.exec(select(AppSetting)).all()
    assert row.name == "pdf_layout"


def test_delete_pdf_layout(session: Session) -> None:
    delete_pdf_layout(session)
    set_pdf_layout(session, "a")
    delete_pdf_layout(session)
    session.commit()
    assert get_pdf_layout(session) is None


def test_print_needs_attention_defaults_on(session: Session) -> None:
    assert get_print_needs_attention(session) is True


def test_print_needs_attention_round_trip(session: Session) -> None:
    for on in (False, True):
        set_print_needs_attention(session, on=on)
        session.commit()
        assert get_print_needs_attention(session) is on
    row = session.exec(select(AppSetting)).one()
    assert (row.name, row.value) == ("pdf_needs_attention", "true")
    with pytest.raises(TypeError, match="bool"):
        set_print_needs_attention(session, on=cast("bool", "false"))


def test_print_needs_attention_unknown_value_reads_on(
    session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    session.add(AppSetting(name="pdf_needs_attention", value="maybe"))
    session.flush()
    assert get_print_needs_attention(session) is True
    assert "maybe" in caplog.text


def test_pitch_warning_default(session: Session) -> None:
    assert get_pitch_warning(session) == PitchWarningSettings()


def test_pitch_warning_round_trip(session: Session) -> None:
    changed = PitchWarningSettings(
        enabled=False,
        red=ColorWarning(enabled=True, threshold=2),
        yellow=ColorWarning(enabled=False, threshold=3),
        blue=ColorWarning(enabled=True, threshold=4),
    )
    for settings in (changed, PitchWarningSettings()):
        set_pitch_warning(session, settings)
        session.commit()
        assert get_pitch_warning(session) == settings
    row = session.exec(select(AppSetting)).one()
    assert row.name == "pitch_warning"


@pytest.mark.parametrize("value", ["junk", '{"enabled": true}'])
def test_pitch_warning_unreadable_reads_default(
    session: Session, caplog: pytest.LogCaptureFixture, value: str
) -> None:
    session.add(AppSetting(name="pitch_warning", value=value))
    session.flush()
    assert get_pitch_warning(session) == PitchWarningSettings()
    assert "Unreadable pitch warning setting" in caplog.text


def test_set_pitch_warning_type_checked(session: Session) -> None:
    with pytest.raises(TypeError, match="PitchWarningSettings"):
        set_pitch_warning(session, cast("PitchWarningSettings", "off"))
    assert session.exec(select(AppSetting)).all() == []


def test_hero_nicknames_default(session: Session) -> None:
    assert get_hero_nicknames(session) == DEFAULT_HERO_NICKNAMES


def test_hero_nicknames_round_trip(session: Session) -> None:
    changed = HeroNicknames({"Kano": "Wiz"})
    for nicknames in (changed, HeroNicknames({}), DEFAULT_HERO_NICKNAMES):
        set_hero_nicknames(session, nicknames)
        session.commit()
        assert get_hero_nicknames(session) == nicknames
    row = session.exec(select(AppSetting)).one()
    assert row.name == "hero_nicknames"


def test_hero_nicknames_removed_default_stays_removed(session: Session) -> None:
    removed = get_hero_nicknames(session).without("Arakni, Marionette")
    set_hero_nicknames(session, removed)
    session.commit()
    stored = get_hero_nicknames(session)
    assert stored.nickname("Arakni, Marionette") is None
    assert stored.nickname("Arakni, Huntsman") == "Huntsman"


@pytest.mark.parametrize("value", ["junk", '{"nicknames": {"Kano": ""}}'])
def test_unreadable_hero_nicknames_read_as_default(
    session: Session, caplog: pytest.LogCaptureFixture, value: str
) -> None:
    session.add(AppSetting(name="hero_nicknames", value=value))
    session.flush()
    assert get_hero_nicknames(session) == DEFAULT_HERO_NICKNAMES
    assert "Unreadable hero nicknames setting" in caplog.text


def test_set_hero_nicknames_type_checked(session: Session) -> None:
    with pytest.raises(TypeError, match="HeroNicknames"):
        set_hero_nicknames(session, cast("HeroNicknames", {}))
    assert session.exec(select(AppSetting)).all() == []


def test_show_unreleased_defaults_on(session: Session) -> None:
    assert get_show_unreleased(session) is True


def test_show_unreleased_round_trip(session: Session) -> None:
    for on in (False, True):
        set_show_unreleased(session, on=on)
        session.commit()
        assert get_show_unreleased(session) is on
    row = session.exec(select(AppSetting)).one()
    assert (row.name, row.value) == ("show_unreleased_heroes", "true")


def test_show_unreleased_unknown_value_reads_on(
    session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    session.add(AppSetting(name="show_unreleased_heroes", value="maybe"))
    session.flush()
    assert get_show_unreleased(session) is True
    assert "maybe" in caplog.text


def test_set_show_unreleased_type_checked(session: Session) -> None:
    with pytest.raises(TypeError, match="bool"):
        set_show_unreleased(session, on=cast("bool", "false"))
    assert get_show_unreleased(session) is True


@pytest.mark.parametrize("order", [TurnOrder.FIRST, TurnOrder.NO_PREFERENCE])
def test_set_turn_order_default_saves_and_touches(
    session: Session,
    card_db: CardDatabase,
    monkeypatch: pytest.MonkeyPatch,
    order: TurnOrder,
) -> None:
    deck = new_deck(session, card_db)
    later = datetime(2030, 1, 1, tzinfo=UTC)
    monkeypatch.setattr(repo, "_now", lambda: later)
    set_turn_order_default(session, deck, order)
    saved_id = deck_id(deck)
    session.commit()
    session.expunge_all()
    loaded = get_deck(session, saved_id)
    assert loaded.turn_order_default is order
    assert loaded.modified_at == later


def without(db: CardDatabase, *keys: CardKey) -> CardDatabase:
    """Return ``db`` as newer card data that lost ``keys``."""
    kept = {card.key: card for card in db if card.key not in keys}
    return CardDatabase(kept, version="vault-2026-12-01-5e6f7a8b")


def test_load_latest_leaves_out_a_missing_card(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    stored = load_latest(session, deck, without(card_db, SINGULARITY))
    expected = first_list(card_db)
    assert stored.decklist.main == expected.main - Counter({SINGULARITY: 3})
    assert stored.decklist.side_cards == Counter({BALL_LIGHTNING: 1})
    assert stored.decklist.default_loadout == expected.default_loadout
    assert [(c.key, c.zone, c.count, c.reason) for c in stored.left_out] == [
        (SINGULARITY, DeckZone.MAIN, 3, LeftOutReason.MISSING),
        (SINGULARITY, DeckZone.SIDE_CARDS, 1, LeftOutReason.MISSING),
    ]


def test_load_latest_leaves_out_a_card_that_no_longer_fits(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    changed = {card.key: card for card in card_db}
    changed[HEAD] = changed[HEAD].model_copy(update={"types": frozenset({"token"})})
    changed[BLASTER] = changed[SINGULARITY].model_copy(update={"key": BLASTER})
    stored = load_latest(session, deck, CardDatabase(changed))
    assert stored.decklist.default_loadout == Counter()
    assert [(c.key, c.reason, c.detail) for c in stored.left_out] == [
        (HEAD, LeftOutReason.DOES_NOT_FIT, "is a token"),
        (BLASTER, LeftOutReason.DOES_NOT_FIT, "does not belong there"),
    ]
    (token, _) = left_out_flags(stored.left_out, None)
    assert token.code == CARD_DOES_NOT_FIT
    assert token.message == (
        f"{HEAD}: 1 copy in the main-deck equipment doesn't fit there in the card "
        "data (the card is a token) and is left out."
    )


def test_load_latest_equals_latest_version_when_all_fit(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    stored = load_latest(session, deck, card_db)
    assert stored.decklist == latest_version(session, deck, card_db)
    assert stored.left_out == ()


def test_load_latest_keeps_the_stored_rows(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    load_latest(session, deck, without(card_db, SINGULARITY))
    session.commit()
    assert load_latest(session, deck, card_db).decklist == first_list(card_db)


def test_load_latest_without_the_hero_raises(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    with pytest.raises(UnknownCardError):
        load_latest(session, deck, without(card_db, DASH))


def test_left_out_flags_name_the_card(session: Session, card_db: CardDatabase) -> None:
    deck = new_deck(session, card_db)
    fewer = without(card_db, SINGULARITY)
    stored = load_latest(session, deck, fewer)
    flags = left_out_flags(stored.left_out, fewer.version)
    main = flags[0]
    assert (main.level, main.code) == (FlagLevel.ERROR, CARD_NOT_IN_DATA)
    assert main.subject == "Singularity (red)"
    assert main.message.startswith(
        "Singularity (red): 3 copies in the main deck are not in the card data "
        "vault-2026-12-01-5e6f7a8b and are left out."
    )
    assert flags[1].message.startswith(
        "Singularity (red): 1 copy in the sideboard is not in the card data "
    )
    assert flags[0].fingerprint != flags[1].fingerprint
    other = left_out_flags(stored.left_out, "vault-2027-01-01-00000000")
    assert [f.fingerprint for f in other] == [f.fingerprint for f in flags]


def test_left_out_flags_suggest_close_names(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    renamed = CardKey("Teklo Base Heads")
    cards = {c.key: c for c in card_db if c.key != HEAD}
    cards[renamed] = card_db.get(HEAD).model_copy(update={"key": renamed})
    stored = load_latest(session, deck, CardDatabase(cards))
    (flag,) = left_out_flags(stored.left_out, None)
    assert "Did you mean Teklo Base Heads" in flag.message


def test_card_update_settings_round_trip(session: Session) -> None:
    assert get_card_data_applied(session) is None
    assert get_card_update_summary(session) is None
    delete_card_update_summary(session)
    set_card_data_applied(session, "v1")
    set_card_data_applied(session, "v2")
    set_card_update_summary(session, "any text")
    session.commit()
    assert get_card_data_applied(session) == "v2"
    assert get_card_update_summary(session) == "any text"
    delete_card_update_summary(session)
    session.commit()
    assert get_card_update_summary(session) is None
    with pytest.raises(ValueError, match="version"):
        set_card_data_applied(session, " ")


def test_set_card_db_version_keeps_modified_at(
    session: Session, card_db: CardDatabase
) -> None:
    deck = new_deck(session, card_db)
    stamped = deck.modified_at
    set_card_db_version(session, deck, "v9")
    session.commit()
    assert (deck.card_db_version, deck.modified_at) == ("v9", stamped)
    with pytest.raises(ValueError, match="version"):
        set_card_db_version(session, deck, " ")
