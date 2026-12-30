"""Tests for the card roles (``domain/card_roles.py``)."""

import datetime as dt
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.card_roles import (
    HIGHEST_DEFENSE,
    ROLES,
    TagRule,
    card_roles,
    has_phrase,
)
from fab_sideboard_companion.domain.cards import CardKey, to_slug
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.opponent_profiles import Behavior
from fab_sideboard_companion.domain.tags import CARD_ROLE
from fab_sideboard_companion.engine.tags import inferred_tags
from tests.factories import make_card

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card

OPPOSITES = ("defensive", "evasive-damage")
"""Stopping damage and getting it through: no card is for both."""


def roles(card: Card) -> set[str]:
    """Return the slugs of the card's role tags."""
    prefix = f"{CARD_ROLE}:"
    return {
        tag.removeprefix(prefix)
        for tag in inferred_tags(card)
        if tag.startswith(prefix)
    }


def test_slugs_are_distinct_slugs() -> None:
    slugs = [role.slug for role in ROLES]
    assert len(set(slugs)) == len(slugs)
    assert [to_slug(slug) for slug in slugs] == slugs


def test_every_behavior_has_a_role() -> None:
    """The cards that punish what an opponent profile says a hero does."""
    slugs = {role.slug for role in ROLES}
    assert {f"punishes-{behavior}" for behavior in Behavior} <= slugs


def test_tag_rule() -> None:
    rule = TagRule(
        having=frozenset({"a"}),
        one_of=frozenset({"b", "c"}),
        without=frozenset({"d"}),
    )
    assert rule.fits({"a", "b"})
    assert rule.fits({"a", "b", "c", "e"})
    assert not rule.fits({"b"})
    assert not rule.fits({"a"})
    assert not rule.fits({"a", "b", "d"})
    assert TagRule(having=frozenset({"a"})).fits({"a"})


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("Destroy a card in their arsenal.", True),
        ("DESTROY their arsenal", False),
        ("When this hits, destroy all cards in their arsenal.", True),
        ("Destroy this. Look at a card in their arsenal.", False),  # two sentences
        ("Destroy this\nLook at a card in their arsenal", False),  # two paragraphs
        ("Destroy a card in their arsenals.", False),  # whole words
        ("You may destroy a card in their arsenal.", False),  # refused
        ("You may draw.\nDestroy a card in their arsenal.", True),
        ("", False),
    ],
)
def test_has_phrase(text: str, *, found: bool) -> None:
    phrases = ("destroy ... in their arsenal",)
    assert has_phrase(text, phrases, unless=("you may",)) is found


@pytest.mark.parametrize(
    ("types", "defense", "defensive"),
    [
        ({"defense-reaction"}, 3, True),
        ({"defense-reaction"}, 2, False),
        ({"block"}, 2, True),
        ({"block"}, None, True),
        ({"action", "attack"}, 3, False),
        ({"action", "attack"}, 4, True),
        ({"action", "equipment"}, 4, False),
    ],
)
def test_defensive_by_tags(
    types: set[str], defense: int | None, *, defensive: bool
) -> None:
    card = make_card(types=frozenset(types), defense=defense)
    assert roles(card) == ({"defensive"} if defensive else set())


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Prevent the next 6 damage that would be dealt to you.", {"defensive"}),
        (
            "Prevent the next 2 arcane damage that would be dealt to you this turn.",
            {"anti-arcane"},
        ),
        ("This can't be defended by equipment.", {"evasive-damage"}),
        ("When this hits, draw a card.", {"card-advantage"}),
        ("Draw a card then discard a card.", set()),
        ("When this hits a hero, they discard a card.", {"disrupt-hand"}),
        ("Turn all cards in all arsenals face-up.", set()),
        (
            "When this defends an attack with go again, mark the attacking hero.",
            {"punishes-go-again"},
        ),
    ],
)
def test_roles_by_text(text: str, expected: set[str]) -> None:
    assert roles(make_card(types=frozenset({"action"}), text=text)) == expected


def test_a_role_by_keyword_unless_the_card_takes_it_away() -> None:
    dominate = frozenset({"dominate"})
    card = make_card(types=frozenset({"action"}), keywords=dominate)
    assert roles(card) == {"evasive-damage"}
    away = card.model_copy(
        update={"text": "Target attack loses and can't gain dominate."}
    )
    assert "kw:dominate" in inferred_tags(away)
    assert roles(away) == set()


def test_role_by_card_key() -> None:
    action = frozenset({"action"})
    assert roles(make_card("Oasis Respite", Pitch.BLUE, types=action)) == {"defensive"}
    assert roles(make_card("Oasis Respites", Pitch.BLUE, types=action)) == set()


@pytest.mark.parametrize("kind", ["hero", "token", "demi-hero"])
def test_only_sideboardable_cards_have_roles(kind: str) -> None:
    text = "This can't be defended."
    card = make_card(types=frozenset({kind, "block"}), text=text)
    assert card_roles(card, frozenset({"type:block"})) == frozenset()


def test_fixture_cards(card_db: CardDatabase) -> None:
    assert roles(card_db.get(CardKey("Sink Below", Pitch.RED))) == {"defensive"}
    assert roles(card_db.get(CardKey("Dorinthea Ironsong"))) == set()


@pytest.mark.slow
def test_every_entry_fits_the_card_data(pinned_card_db: CardDatabase) -> None:
    """No entry of the table is dead: each does something on a current card.

    A failure after a fetch means new wording: review the entry and the cards.
    """
    cards = [card for card in pinned_card_db if card.sideboardable]
    texts = {card.text for card in cards}
    tags = {card.key: inferred_tags(card) for card in cards}
    dead: list[str] = []
    for role in ROLES:
        hits = {t for t in texts if has_phrase(t, role.phrases)}
        dead += [
            f"{role.slug}: phrase {phrase!r}"
            for phrase in role.phrases
            if not any(has_phrase(t, (phrase,), role.unless) for t in hits)
        ]
        dead += [
            f"{role.slug}: unless {phrase!r}"
            for phrase in role.unless
            if all(has_phrase(t, role.phrases, (phrase,)) for t in hits)
        ]
        dead += [
            f"{role.slug}: rule {rule}"
            for rule in role.rules
            if not any(rule.fits(found) for found in tags.values())
        ]
        dead += [
            f"{role.slug}: never {phrase!r}"
            for phrase in role.never
            if not any(
                has_phrase(card.text, (phrase,))
                and (
                    has_phrase(card.text, role.phrases, role.unless)
                    or any(rule.fits(tags[card.key]) for rule in role.rules)
                )
                for card in cards
            )
        ]
    assert not dead


@pytest.mark.slow
def test_card_keys_are_needed(pinned_card_db: CardDatabase) -> None:
    """Each listed card exists and has no rule or phrase that gives it the role."""
    for role in ROLES:
        for key in role.cards:
            card = pinned_card_db.get(key)
            tags = inferred_tags(card)
            assert f"{CARD_ROLE}:{role.slug}" in tags, key
            without_key = not has_phrase(card.text, role.never) and (
                has_phrase(card.text, role.phrases, role.unless)
                or any(rule.fits(tags) for rule in role.rules)
            )
            assert not without_key, key


@pytest.mark.slow
def test_every_role_is_on_a_playable_card(pinned_card_db: CardDatabase) -> None:
    today = dt.datetime.now(tz=dt.UTC).date()
    found = {
        role
        for card in pinned_card_db
        if any(card.legality.values()) and card.released_by(today)
        for role in roles(card)
    }
    assert found == {role.slug for role in ROLES}


@pytest.mark.slow
def test_no_card_has_a_role_and_its_opposite(pinned_card_db: CardDatabase) -> None:
    both = [card.key for card in pinned_card_db if set(OPPOSITES) <= roles(card)]
    assert not both


KNOWN_CARDS: dict[CardKey, set[str]] = {
    CardKey("Unmovable", Pitch.RED): {"defensive"},
    CardKey("Steadfast", Pitch.RED): {"defensive"},
    CardKey("Holo Shield", Pitch.RED): {"defensive"},  # ward
    CardKey("Quelling Robe"): {"defensive", "anti-arcane"},
    CardKey("Olde Leather Helm"): {"punishes-attacks-three"},
    CardKey("Command and Conquer", Pitch.RED): {"evasive-damage", "disrupt-arsenal"},
    CardKey("Unflinching Foothold"): set(),  # takes dominate away
    CardKey("Tome of Fyendal", Pitch.YELLOW): {"card-advantage"},
    CardKey("Bloodrush Bellow", Pitch.YELLOW): {"card-advantage"},  # 2 for 1
    CardKey("Enlightened Strike", Pitch.RED): set(),  # 1 for 1
    CardKey("Savage Feast", Pitch.RED): set(),
    CardKey("Fabricate", Pitch.RED): set(),
    CardKey("Rip Off the Top", Pitch.YELLOW): set(),
    CardKey("Cryptic Crossing", Pitch.YELLOW): {"card-advantage", "disrupt-hand"},
    CardKey("Battering Bolt", Pitch.RED): {"disrupt-hand"},
    CardKey("Pry", Pitch.RED): {"disrupt-hand"},
    CardKey("Barbed Undertow", Pitch.RED): set(),  # only stops pitching
    CardKey("Dimenxxional Vortex"): {"disrupt-arsenal"},
    CardKey("Winter's Bite", Pitch.RED): {"disrupt-hand", "disrupt-resources"},
    CardKey("Drill Shot", Pitch.RED): {"disrupt-equipment"},
    CardKey("Cleansing Light", Pitch.YELLOW): {"disrupt-auras"},
    CardKey("Cleansing Light", Pitch.BLUE): {"disrupt-auras"},
    CardKey("Argh... Smash!", Pitch.YELLOW): {"disrupt-items"},
    CardKey("Slay", Pitch.RED): {"disrupt-allies"},
    CardKey("Hypothermia", Pitch.BLUE): {"disrupt-go-again"},
    CardKey("Chains of Eminence", Pitch.RED): {"disrupt-plays"},
    CardKey("Balance of Justice"): {"punishes-draws-two", "card-advantage"},
    CardKey("Lair of the Spider", Pitch.RED): {"defensive", "punishes-go-again"},
    CardKey("Den of the Spider", Pitch.RED): {"defensive", "punishes-pumped-attacks"},
    CardKey("Leap Frog Gloves"): {"punishes-reactions"},
}
"""Reviewed cards, at least one per role: a dead-entry test can't see a miss."""


def test_known_cards_cover_every_role() -> None:
    covered = {role for found in KNOWN_CARDS.values() for role in found}
    assert covered == {role.slug for role in ROLES}


@pytest.mark.slow
@pytest.mark.parametrize("key", KNOWN_CARDS, ids=str)
def test_known_cards(pinned_card_db: CardDatabase, key: CardKey) -> None:
    assert roles(pinned_card_db.get(key)) == KNOWN_CARDS[key]


@pytest.mark.slow
def test_no_defense_is_above_the_rules(pinned_card_db: CardDatabase) -> None:
    assert max(card.defense or 0 for card in pinned_card_db) <= HIGHEST_DEFENSE
