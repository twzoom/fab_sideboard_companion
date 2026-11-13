"""Tests for the deck store tables."""

from collections import Counter
from datetime import UTC, datetime, timedelta, timezone
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, StatementError
from sqlmodel import Session, select

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Format, Pitch, TurnOrder
from fab_sideboard_companion.store.models import (
    Deck,
    DeckVersion,
    DeckVersionCard,
    DeckZone,
    decklist_from_rows,
    decode_choice,
    encode_choice,
    version_cards,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase

LINK = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
DASH = CardKey("Dash, Inventor Extraordinaire")
SINGULARITY = CardKey("Singularity", Pitch.RED)
BALL_LIGHTNING = CardKey("Ball Lightning", Pitch.RED)
BATTERY_PACK = CardKey("Evo Battery Pack", Pitch.YELLOW)
HEAD = CardKey("Teklo Base Head")
BLASTER = CardKey("Teklo Blaster")
LEGS = CardKey("Achilles Accelerator")
ARAKNI = CardKey("Arakni, Redback")


def make_deck(link: str | None = None, name: str = "Dash") -> Deck:
    return Deck(
        name=name,
        format=Format.CC,
        hero_name=DASH.name,
        hero_pitch=DASH.pitch.value,
        fabrary_link=link,
        card_db_version="v8.2.0",
    )


def full_decklist(db: CardDatabase) -> DeckList:
    return DeckList(
        DASH,
        db,
        main={SINGULARITY: 3, BATTERY_PACK: 1, BALL_LIGHTNING: 3},
        default_loadout={HEAD: 1, BLASTER: 1},
        side_cards={BALL_LIGHTNING: 1, SINGULARITY: 1},
        side_equipment={LEGS: 1},
        demi_heroes={ARAKNI: 1},
    )


def add_version(session: Session) -> int:
    deck = make_deck()
    session.add(deck)
    session.commit()
    assert deck.id is not None
    version = DeckVersion(deck_id=deck.id)
    session.add(version)
    session.commit()
    assert version.id is not None
    return version.id


def card_row(version_id: int, **changes: object) -> DeckVersionCard:
    fields: dict[str, object] = {
        "version_id": version_id,
        "zone": DeckZone.MAIN,
        "name": "Singularity",
        "pitch": 1,
        "count": 1,
    } | changes
    return DeckVersionCard.model_validate(fields)


def test_roundtrip_deck_version(session: Session, card_db: CardDatabase) -> None:
    choice = Counter({HEAD: 1, BLASTER: 1})
    deck = make_deck(LINK)
    deck.default_loadout_choice = encode_choice(choice)
    deck.turn_order_default = TurnOrder.SECOND
    session.add(deck)
    session.commit()
    assert deck.id is not None
    stamp = datetime(2026, 11, 13, 9, 30, tzinfo=timezone(timedelta(hours=2)))
    version = DeckVersion(deck_id=deck.id, imported_at=stamp)
    session.add(version)
    session.commit()
    assert version.id is not None
    original = full_decklist(card_db)
    for row in version_cards(original):
        row.version_id = version.id
        session.add(row)
    session.commit()
    session.expunge_all()

    loaded_deck = session.exec(select(Deck)).one()
    loaded_version = session.exec(select(DeckVersion)).one()
    rows = session.exec(select(DeckVersionCard)).all()
    assert loaded_deck.format is Format.CC
    assert loaded_deck.turn_order_default is TurnOrder.SECOND
    assert loaded_deck.fabrary_link == LINK
    assert loaded_deck.hero_key == DASH
    assert decode_choice(loaded_deck.default_loadout_choice) == choice
    assert loaded_version.imported_at == stamp
    assert loaded_version.imported_at.utcoffset() == timedelta(0)
    assert {row.zone for row in rows} == set(DeckZone)
    rebuilt = decklist_from_rows(loaded_deck.hero_key, rows, card_db)
    assert rebuilt == original


def test_pitch_white_is_stored_as_zero(session: Session, card_db: CardDatabase) -> None:
    version_id = add_version(session)
    for row in version_cards(full_decklist(card_db)):
        row.version_id = version_id
        session.add(row)
    session.commit()
    session.expunge_all()
    white = session.exec(
        select(DeckVersionCard).where(DeckVersionCard.name == HEAD.name)
    ).one()
    assert white.pitch == 0
    assert Pitch(white.pitch) is Pitch.WHITE
    version = session.exec(select(DeckVersion)).one()
    assert version.imported_at.tzinfo is UTC


def test_deck_defaults_and_no_choice(session: Session) -> None:
    session.add(make_deck())
    session.commit()
    session.expunge_all()
    loaded = session.exec(select(Deck)).one()
    assert loaded.turn_order_default is TurnOrder.FIRST
    assert loaded.default_loadout_choice is None
    assert decode_choice(None) is None
    assert encode_choice(None) is None
    assert decode_choice(encode_choice(Counter())) == Counter()


def test_fabrary_link_optional_unique(session: Session) -> None:
    session.add(make_deck(None, "A"))
    session.add(make_deck(None, "B"))
    session.add(make_deck(LINK, "C"))
    session.commit()
    session.add(make_deck(LINK, "D"))
    with pytest.raises(IntegrityError):
        session.commit()


def test_duplicate_card_in_zone_rejected(session: Session) -> None:
    version_id = add_version(session)
    session.add(card_row(version_id))
    session.commit()
    session.add(card_row(version_id))
    with pytest.raises(IntegrityError):
        session.commit()


def test_same_card_in_other_zone_or_pitch_is_fine(session: Session) -> None:
    version_id = add_version(session)
    session.add(card_row(version_id))
    session.add(card_row(version_id, zone=DeckZone.SIDE_CARDS))
    session.add(card_row(version_id, pitch=2))
    session.commit()


@pytest.mark.parametrize(
    "changes", [{"count": 0}, {"count": -1}, {"pitch": 5}, {"pitch": -1}]
)
def test_bad_count_or_pitch_rejected(session: Session, changes: dict[str, int]) -> None:
    version_id = add_version(session)
    session.add(card_row(version_id, **changes))
    with pytest.raises(IntegrityError):
        session.commit()


def test_null_pitch_rejected(session: Session) -> None:
    version_id = add_version(session)
    insert = text(
        "INSERT INTO deckversioncard (version_id, zone, name, pitch, count)"
        " VALUES (:version_id, 'main', 'X', NULL, 1)"
    )
    with pytest.raises(IntegrityError):
        session.execute(insert, {"version_id": version_id})


def test_naive_timestamp_rejected(session: Session) -> None:
    deck = make_deck()
    session.add(deck)
    session.commit()
    assert deck.id is not None
    naive = datetime.now(UTC).replace(tzinfo=None)
    session.add(DeckVersion(deck_id=deck.id, imported_at=naive))
    with pytest.raises(StatementError, match="timezone-aware"):
        session.commit()


def test_deleting_a_version_removes_its_cards(session: Session) -> None:
    version_id = add_version(session)
    session.add(card_row(version_id))
    session.commit()
    version = session.get(DeckVersion, version_id)
    assert version is not None
    session.delete(version)
    session.commit()
    assert session.exec(select(DeckVersionCard)).all() == []


def test_unknown_enum_value_rejected(session: Session) -> None:
    insert = text(
        "INSERT INTO deck (name, format, hero_name, hero_pitch, turn_order_default,"
        " card_db_version) VALUES ('A', 'XX', 'Dash', 0, 'first', 'v')"
    )
    with pytest.raises(IntegrityError):
        session.execute(insert)
