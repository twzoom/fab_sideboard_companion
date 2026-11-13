"""Tests for the deck store tables."""

import re
from collections import Counter
from datetime import UTC, datetime, timedelta, timezone
from typing import TYPE_CHECKING, cast

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError, StatementError
from sqlmodel import Session, select

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList, DeckZone
from fab_sideboard_companion.domain.enums import Format, PdfSplitMode, Pitch, TurnOrder
from fab_sideboard_companion.store.models import (
    Deck,
    DeckVersion,
    DeckVersionCard,
    decklist_from_rows,
    decode_choice,
    encode_choice,
    version_cards,
)

if TYPE_CHECKING:
    from sqlalchemy import Engine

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
    deck.turn_order_default = TurnOrder.FIRST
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
    assert loaded_deck.turn_order_default is TurnOrder.FIRST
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
    assert loaded.turn_order_default is TurnOrder.SECOND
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


@pytest.mark.parametrize(
    ("fmt", "mode"), [("XX", "infer"), ("CC", "guess")], ids=["format", "split-mode"]
)
def test_unknown_enum_value_rejected(session: Session, fmt: str, mode: str) -> None:
    insert = text(
        "INSERT INTO deck (name, format, hero_name, hero_pitch, turn_order_default,"
        " card_db_version, pdf_split_mode)"
        " VALUES ('A', :fmt, 'Dash', 0, 'first', 'v', :mode)"
    )
    with pytest.raises(IntegrityError, match="CHECK constraint failed"):
        session.execute(insert, {"fmt": fmt, "mode": mode})


def test_new_deck_prefers_second_by_default() -> None:
    assert make_deck().turn_order_default is TurnOrder.SECOND


def test_new_deck_infers_the_pdf_split_by_default() -> None:
    assert make_deck().pdf_split_mode is PdfSplitMode.INFER


def test_hero_pitch_bounds_rejected(session: Session) -> None:
    deck = make_deck()
    deck.hero_pitch = 5
    session.add(deck)
    with pytest.raises(IntegrityError):
        session.commit()


def test_version_needs_an_existing_deck(session: Session) -> None:
    session.add(DeckVersion(deck_id=999))
    with pytest.raises(IntegrityError):
        session.commit()


def test_card_needs_an_existing_version(session: Session) -> None:
    session.add(card_row(999))
    with pytest.raises(IntegrityError):
        session.commit()


def test_deleting_a_deck_cascades_to_versions_and_cards(session: Session) -> None:
    version_id = add_version(session)
    session.add(card_row(version_id))
    session.commit()
    deck = session.exec(select(Deck)).one()
    session.delete(deck)
    session.commit()
    assert session.exec(select(DeckVersion)).all() == []
    assert session.exec(select(DeckVersionCard)).all() == []


def test_purple_pitch_roundtrip(session: Session) -> None:
    purple = CardKey("Some Purple Card", Pitch.PURPLE)
    version_id = add_version(session)
    session.add(card_row(version_id, name=purple.name, pitch=purple.pitch.value))
    session.commit()
    session.expunge_all()
    row = session.exec(select(DeckVersionCard)).one()
    assert CardKey(row.name, Pitch(row.pitch)) == purple
    assert decode_choice(encode_choice(Counter({purple: 2}))) == Counter({purple: 2})


@pytest.mark.parametrize("zone", list(DeckZone))
def test_every_zone_is_accepted(session: Session, zone: DeckZone) -> None:
    session.add(card_row(add_version(session), zone=zone))
    session.commit()
    session.expunge_all()
    assert session.exec(select(DeckVersionCard)).one().zone is zone


@pytest.mark.parametrize("order", list(TurnOrder))
@pytest.mark.parametrize("deck_format", list(Format))
def test_every_format_and_turn_order_is_accepted(
    session: Session, deck_format: Format, order: TurnOrder
) -> None:
    deck = make_deck()
    deck.format = deck_format
    deck.turn_order_default = order
    session.add(deck)
    session.commit()
    session.expunge_all()
    loaded = session.exec(select(Deck)).one()
    assert (loaded.format, loaded.turn_order_default) == (deck_format, order)


def test_enum_checks_match_the_enums(engine: Engine) -> None:
    inspector = inspect(engine)
    expected = {
        "ck_deck_format": Format,
        "ck_deck_turn_order_default": TurnOrder,
        "ck_deck_pdf_split_mode": PdfSplitMode,
        "ck_deckversioncard_zone": DeckZone,
    }
    found: dict[str, str] = {}
    for table in ("deck", "deckversioncard"):
        for check in inspector.get_check_constraints(table):
            found[str(check["name"])] = check["sqltext"]
    for name, enum in expected.items():
        values = set(re.findall(r"'([^']+)'", found[name]))
        assert values == {member.value for member in enum}, name


def test_constraints_have_stable_names(engine: Engine) -> None:
    inspector = inspect(engine)
    assert {c["name"] for c in inspector.get_unique_constraints("deck")} == {
        "uq_deck_fabrary_link"
    }
    assert {c["name"] for c in inspector.get_unique_constraints("deckversioncard")} == {
        "uq_deckversioncard_key"
    }
    assert {c["name"] for c in inspector.get_foreign_keys("deckversion")} == {
        "fk_deckversion_deck_id_deck"
    }
    assert {c["name"] for c in inspector.get_foreign_keys("deckversioncard")} == {
        "fk_deckversioncard_version_id_deckversion"
    }
    # AUTOINCREMENT needs the inline column PRIMARY KEY, which has no name.
    assert inspector.get_pk_constraint("deck") == {
        "constrained_columns": ["id"],
        "name": None,
    }
    assert inspector.get_pk_constraint("deckversion")["name"] == "pk_deckversion"
    assert {i["name"] for i in inspector.get_indexes("deckversion")} == {
        "ix_deckversion_deck_id"
    }
    checks = {c["name"] for c in inspector.get_check_constraints("deckversioncard")}
    assert {"ck_deckversioncard_count", "ck_deckversioncard_pitch"} <= checks
    assert "ck_deck_hero_pitch" in {
        c["name"] for c in inspector.get_check_constraints("deck")
    }


def test_decklist_from_rows_accepts_string_zones(card_db: CardDatabase) -> None:
    row = DeckVersionCard(
        version_id=1,
        zone=cast("DeckZone", "main"),
        name=SINGULARITY.name,
        pitch=SINGULARITY.pitch.value,
        count=2,
    )
    rebuilt = decklist_from_rows(DASH, [row], card_db)
    assert rebuilt.main == Counter({SINGULARITY: 2})


def test_link_swap_needs_the_other_holder_cleared_first(session: Session) -> None:
    lower = make_deck(None, "lower")
    higher = make_deck(LINK, "higher")
    session.add_all([lower, higher])
    session.commit()
    assert lower.id is not None
    assert higher.id is not None
    assert lower.id < higher.id

    # Naive way: both updates in one flush; the lower id is updated first.
    lower.fabrary_link = LINK
    higher.fabrary_link = None
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    # Rule: clear the other holder, flush, then set the link, in one transaction.
    higher = session.get_one(Deck, higher.id)
    lower = session.get_one(Deck, lower.id)
    higher.fabrary_link = None
    session.flush()
    lower.fabrary_link = LINK
    session.commit()
    session.expunge_all()
    holders = session.exec(select(Deck).where(Deck.fabrary_link == LINK)).all()
    assert [deck.name for deck in holders] == ["lower"]


def test_json_choice_edit_in_place_is_not_persisted(session: Session) -> None:
    deck = make_deck()
    deck.default_loadout_choice = encode_choice(Counter({HEAD: 1}))
    session.add(deck)
    session.commit()
    assert deck.default_loadout_choice is not None
    deck.default_loadout_choice.append([BLASTER.name, 0, 1])
    session.commit()
    session.expunge_all()
    stored = session.exec(select(Deck)).one().default_loadout_choice
    assert decode_choice(stored) == Counter({HEAD: 1})
    deck = session.exec(select(Deck)).one()
    deck.default_loadout_choice = encode_choice(Counter({HEAD: 1, BLASTER: 1}))
    session.commit()
    session.expunge_all()
    stored = session.exec(select(Deck)).one().default_loadout_choice
    assert decode_choice(stored) == Counter({HEAD: 1, BLASTER: 1})
