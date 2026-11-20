"""Tests for the DeckList model and its spec counting."""

import copy
import dataclasses
import pickle
from typing import TYPE_CHECKING, cast

import pytest

from fab_sideboard_companion.cards.database import CardDatabase, UnknownCardError
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList, DeckListError
from fab_sideboard_companion.domain.enums import Pitch

if TYPE_CHECKING:
    from fab_sideboard_companion.domain.decklist import ZoneCounts

DASH = CardKey("Dash, Inventor Extraordinaire")
SINGULARITY = CardKey("Singularity", Pitch.RED)
BATTERY_PACK = CardKey("Evo Battery Pack", Pitch.YELLOW)  # Action equipment
ATOM_BREAKER = CardKey("Evo Atom Breaker", Pitch.RED)  # Instant equipment
BALL_LIGHTNING = CardKey("Ball Lightning", Pitch.RED)
HEAD = CardKey("Teklo Base Head")
BLASTER = CardKey("Teklo Blaster")
LEGS = CardKey("Achilles Accelerator")
ARAKNI = CardKey("Arakni, Redback")
LEVIA = CardKey("Levia, Redeemed")  # Demi-Hero front of a double-faced card
POLLY = CardKey("Polly Cranka")  # Perched companion: off-hand loadout item


def mixed(db: CardDatabase) -> DeckList:
    """Build a deck with every zone filled."""
    return DeckList(
        DASH,
        db,
        main={SINGULARITY: 3, BATTERY_PACK: 1, ATOM_BREAKER: 2, BALL_LIGHTNING: 3},
        default_loadout={HEAD: 1, BLASTER: 1},
        side_cards={BALL_LIGHTNING: 1, SINGULARITY: 1},
        side_equipment={LEGS: 1},
        demi_heroes={ARAKNI: 1, LEVIA: 1},
    )


def test_totals_follow_spec(card_db: CardDatabase) -> None:
    """Decklist counts everything but the hero; match deck only deck cards."""
    deck = mixed(card_db)
    # 9 main + 2 loadout + 2 side cards + 1 side equipment + 2 demi-heroes
    assert deck.decklist_total == 16
    # Evo action/instant equipment and the flip card count; loadout, demi-hero
    # and sideboard do not.
    assert deck.match_deck_count == 9
    assert sum(deck.sideboard.values()) == 3
    assert ARAKNI not in deck.sideboard


def test_total_copies_across_zones(card_db: CardDatabase) -> None:
    """Copies add up over main and sideboard; absent cards are 0."""
    deck = mixed(card_db)
    assert deck.total_copies(BALL_LIGHTNING) == 4
    assert deck.total_copies(SINGULARITY) == 4
    assert deck.total_copies(HEAD) == 1
    assert deck.total_copies(CardKey("Kano")) == 0


def test_card_keys_cover_every_zone(card_db: CardDatabase) -> None:
    """Every zone's cards once each; never the hero."""
    keys = mixed(card_db).card_keys
    assert keys == {
        SINGULARITY,
        BATTERY_PACK,
        ATOM_BREAKER,
        BALL_LIGHTNING,
        HEAD,
        BLASTER,
        LEGS,
        ARAKNI,
        LEVIA,
    }
    assert DASH not in keys
    assert DeckList(DASH, card_db).card_keys == frozenset()


def test_empty_zones_default(card_db: CardDatabase) -> None:
    """Omitted zones are empty."""
    deck = DeckList(DASH, card_db)
    assert deck.decklist_total == 0
    assert not deck.main


@pytest.mark.parametrize(
    ("zone", "key"),
    [
        ("main", CardKey("Agility")),  # token
        ("side_cards", CardKey("Hyper Driver")),  # token
        ("demi_heroes", CardKey("Blasmophet, Levia Consumed")),  # back face
        ("default_loadout", CardKey("Nitro Mechanoid")),  # back face
        ("main", DASH),  # hero
        ("main", HEAD),  # loadout equipment in a deck zone
        ("default_loadout", SINGULARITY),  # deck card in the loadout
        ("side_equipment", BATTERY_PACK),  # deck equipment is a deck card
        ("main", ARAKNI),  # demi-hero in a deck zone
        ("demi_heroes", BALL_LIGHTNING),
        ("demi_heroes", SINGULARITY),
        ("main", LEVIA),  # demi-hero in a deck zone
    ],
)
def test_wrong_cards_rejected(card_db: CardDatabase, zone: str, key: CardKey) -> None:
    """Tokens, back faces, heroes and misplaced cards are rejected."""
    with pytest.raises(DeckListError, match=zone):
        DeckList(DASH, card_db, **cast("ZoneCounts", {zone: {key: 1}}))


def test_token_message_is_clear(card_db: CardDatabase) -> None:
    """The token error names the card and the fix."""
    with pytest.raises(DeckListError, match=r"Agility is a token"):
        DeckList(DASH, card_db, main={CardKey("Agility"): 1})


def test_perched_companion_is_loadout_equipment(card_db: CardDatabase) -> None:
    """A Perched companion goes in the loadout zones, never the match deck."""
    deck = DeckList(
        DASH,
        card_db,
        main={BALL_LIGHTNING: 3},
        default_loadout={POLLY: 1},
        side_equipment={POLLY: 1},
    )
    assert deck.decklist_total == 5
    assert deck.match_deck_count == 3
    with pytest.raises(DeckListError, match="Polly Cranka"):
        DeckList(DASH, card_db, main={POLLY: 1})
    with pytest.raises(DeckListError, match="Polly Cranka"):
        DeckList(DASH, card_db, side_cards={POLLY: 1})


@pytest.mark.parametrize(
    "name", ["Marked", "Treasure Island", "Placeholder Weapon", "Placeholder Equipment"]
)
def test_non_deck_entry_rejected(card_db: CardDatabase, name: str) -> None:
    """Status markers and macros are not cards; the error says so."""
    with pytest.raises(DeckListError, match="not a playable card"):
        DeckList(DASH, card_db, main={CardKey(name): 1})


def test_bad_count_hero_and_unknown(card_db: CardDatabase) -> None:
    """Zero counts, non-hero heroes and unknown cards fail."""
    with pytest.raises(DeckListError, match="count 0"):
        DeckList(DASH, card_db, main={SINGULARITY: 0})
    with pytest.raises(DeckListError, match="not a hero"):
        DeckList(SINGULARITY, card_db)
    with pytest.raises(UnknownCardError):
        DeckList(DASH, card_db, main={CardKey("Nope"): 1})


def test_value_semantics(card_db: CardDatabase) -> None:
    """Equal contents are equal and hashable; zone views are copies."""
    first, second = mixed(card_db), mixed(card_db)
    assert first == second
    assert hash(first) == hash(second)
    assert first != DeckList(DASH, card_db)
    assert first != "deck"
    first.main[SINGULARITY] = 99
    assert first == second
    for attr in ("hero", "_hero", "unknown"):
        with pytest.raises(AttributeError):
            setattr(first, attr, ARAKNI)
        with pytest.raises(AttributeError):
            delattr(first, attr)
    assert first == second
    assert "DeckList(" in repr(first)


def test_zone_views(card_db: CardDatabase) -> None:
    """Every zone is readable as a Counter."""
    deck = mixed(card_db)
    assert deck.hero == DASH
    assert deck.default_loadout == {HEAD: 1, BLASTER: 1}
    assert deck.side_cards == {BALL_LIGHTNING: 1, SINGULARITY: 1}
    assert deck.side_equipment == {LEGS: 1}
    assert deck.demi_heroes == {ARAKNI: 1, LEVIA: 1}
    assert deck.sideboard[LEGS] == 1


def test_copy_deepcopy_and_pickle_round_trip(card_db: CardDatabase) -> None:
    """Copies and pickles are equal, hash alike and stay immutable."""
    deck = mixed(card_db)
    attr = "hero"
    for clone in (
        copy.copy(deck),
        copy.deepcopy(deck),
        pickle.loads(pickle.dumps(deck)),
    ):
        assert clone == deck
        assert hash(clone) == hash(deck)
        with pytest.raises(AttributeError):
            setattr(clone, attr, ARAKNI)


def test_decklist_is_frozen_with_slots(card_db: CardDatabase) -> None:
    """Slots are in effect and every kind of assignment is rejected."""
    deck = mixed(card_db)
    assert "__slots__" in vars(type(deck))
    assert not hasattr(deck, "__dict__")
    for clone in (
        deck,
        copy.copy(deck),
        copy.deepcopy(deck),
        pickle.loads(pickle.dumps(deck)),
    ):
        assert clone == deck
        for attr in ("_main", "hero", "undeclared"):
            with pytest.raises((dataclasses.FrozenInstanceError, AttributeError)):
                setattr(clone, attr, None)
