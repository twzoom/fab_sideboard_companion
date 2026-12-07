"""Tests for inferred tags."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.review import find_unreviewed
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.tags import PREFIXES
from fab_sideboard_companion.engine.tags import (
    DROPPED_TYPE_WORDS,
    inferred_tags,
    is_play_keyword,
)
from tests.factories import make_card, warn_unreviewed

if TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion

    from fab_sideboard_companion.cards.database import CardDatabase


def test_inferred_tags_snapshot(
    card_db: CardDatabase, snapshot: SnapshotAssertion
) -> None:
    """Every fixture card's tags stay as reviewed."""
    tags = {str(card.key): sorted(inferred_tags(card)) for card in card_db}
    assert tags == snapshot


def test_every_tag_is_prefix_colon_lowercase_slug(card_db: CardDatabase) -> None:
    for card in card_db:
        for tag in inferred_tags(card):
            prefix, _, value = tag.partition(":")
            assert prefix in PREFIXES, tag
            assert value
            assert tag == tag.casefold()
            assert " " not in tag


def test_returns_frozenset() -> None:
    assert isinstance(inferred_tags(make_card()), frozenset)


@pytest.mark.parametrize(
    ("pitch", "tag"),
    [
        (Pitch.WHITE, "pitch:0"),
        (Pitch.RED, "pitch:1"),
        (Pitch.YELLOW, "pitch:2"),
        (Pitch.BLUE, "pitch:3"),
        (Pitch.PURPLE, "pitch:4"),
    ],
)
def test_pitch_tag(pitch: Pitch, tag: str) -> None:
    tags = inferred_tags(make_card("Card", pitch))
    assert tag in tags
    assert {t for t in tags if t.startswith("pitch:")} == {tag}


def test_cost_and_power_tags_only_with_a_number() -> None:
    assert {"cost:0", "power:0"} <= inferred_tags(make_card(cost=0, power=0))
    tags = inferred_tags(make_card(cost=2, power=6))
    assert {"cost:2", "power:6"} <= tags
    bare = inferred_tags(make_card())
    assert not {t for t in bare if t.startswith(("cost:", "power:"))}


@pytest.mark.parametrize(
    ("defense", "tag", "absent"),
    [
        pytest.param(None, "defense:none", "defense:0", id="no-defense"),
        pytest.param(0, "defense:none", "defense:0", id="zero-defense"),
        pytest.param(3, "defense:3", "defense:none", id="number"),
    ],
)
def test_defense_tag(defense: int | None, tag: str, absent: str) -> None:
    tags = inferred_tags(make_card(defense=defense))
    assert tag in tags
    assert absent not in tags


def test_types_exclude_classes_and_talents() -> None:
    card = make_card(
        types=frozenset({"ninja", "lightning", "action", "attack"}),
        classes=frozenset({"ninja"}),
        talents=frozenset({"lightning"}),
    )
    tags = inferred_tags(card)
    assert {"type:action", "type:attack", "class:ninja", "talent:lightning"} <= tags
    assert "type:ninja" not in tags
    assert "type:lightning" not in tags


def test_weapon_kind_and_hands_are_dropped() -> None:
    card = make_card(
        types=frozenset({"warrior", "weapon", "sword", "2h"}),
        classes=frozenset({"warrior"}),
    )
    tags = {t for t in inferred_tags(card) if t.startswith("type:")}
    assert tags == {"type:weapon"}


def test_unreviewed_type_word_gives_a_tag() -> None:
    card = make_card(types=frozenset({"action", "zorkword", "sword"}))
    tags = {t for t in inferred_tags(card) if t.startswith("type:")}
    assert tags == {"type:action", "type:zorkword"}


def test_equipment_slot_is_kept() -> None:
    card = make_card(types=frozenset({"generic", "equipment", "head"}))
    tags = {t for t in inferred_tags(card) if t.startswith("type:")}
    assert tags == {"type:equipment", "type:head"}


def test_generic_gives_no_generic_type_or_class_tag() -> None:
    tags = inferred_tags(make_card(types=frozenset({"generic", "action"})))
    assert "type:generic" not in tags
    assert not {t for t in tags if t.startswith(("class:", "talent:"))}


def test_named_hero_moniker_is_kept() -> None:
    card = make_card(
        types=frozenset({"scurv", "companion", "off-hand", "ally"}),
        named_heroes=frozenset({"scurv"}),
    )
    tags = {t for t in inferred_tags(card) if t.startswith("type:")}
    assert tags == {"type:scurv", "type:companion", "type:off-hand", "type:ally"}


def test_hybrid_has_both_class_tags() -> None:
    card = make_card(
        types=frozenset({"guardian", "warrior", "action"}),
        classes=frozenset({"guardian", "warrior"}),
        hybrid_supertypes=(frozenset({"guardian"}), frozenset({"warrior"})),
    )
    assert {"class:guardian", "class:warrior"} <= inferred_tags(card)


def test_numbered_keywords_give_both_forms() -> None:
    card = make_card(
        keywords=frozenset({"arcane-barrier-1", "ward-x", "heave-2", "go-again"})
    )
    kws = {t for t in inferred_tags(card) if t.startswith("kw:")}
    assert kws == {
        "kw:arcane-barrier",
        "kw:arcane-barrier-1",
        "kw:ward",
        "kw:ward-x",
        "kw:heave",
        "kw:heave-2",
        "kw:go-again",
    }


def test_keywords_differing_in_number_share_the_bare_tag() -> None:
    card = make_card(keywords=frozenset({"ward-1", "ward-2"}))
    kws = {t for t in inferred_tags(card) if t.startswith("kw:")}
    assert kws == {"kw:ward", "kw:ward-1", "kw:ward-2"}


def test_dropped_keywords_give_no_kw_tag() -> None:
    card = make_card(
        keywords=frozenset(
            {
                "boltyn-specialization",
                "dromai-or-fai-specialization",
                "essence-of-earth-and-ice",
                "attack",
                "attack-reaction",
                "instant",
                "legendary",
            }
        ),
        legendary=True,
    )
    assert not {t for t in inferred_tags(card) if t.startswith("kw:")}


def test_essence_fragments_dropped_only_on_essence_cards() -> None:
    bravo = make_card(
        keywords=frozenset({"ice", "and-lightning", "essence-of-earth"}),
        essence=frozenset({"earth", "ice", "lightning"}),
    )
    assert not {t for t in inferred_tags(bravo) if t.startswith("kw:")}
    other = make_card(keywords=frozenset({"earth"}))
    assert "kw:earth" in inferred_tags(other)
    assert is_play_keyword("ice")


@pytest.mark.parametrize(
    "slug",
    [
        "go-again",
        "channel-ice",
        "ice-bond",
        "earth-fusion",
        "earth-and/or-ice-fusion",
        "lightning-flow",
        "ward-x",
    ],
)
def test_real_keywords_with_supertype_words_are_kept(slug: str) -> None:
    assert is_play_keyword(slug)


@pytest.mark.slow
def test_pinned_type_words_are_all_decided(pinned_card_db: CardDatabase) -> None:
    """A new type word in a card-data update warns here until it is decided."""
    seen: set[str] = set()
    for card in pinned_card_db:
        seen |= card.types - card.classes - card.talents - card.named_heroes
    stale = DROPPED_TYPE_WORDS - seen
    assert not stale, f"not a plain type word in the data any more: {sorted(stale)}"
    terms = find_unreviewed((), pinned_card_db)
    warn_unreviewed(terms)


@pytest.mark.slow
def test_pinned_data_keywords(pinned_card_db: CardDatabase) -> None:
    """Dropped categories never leak into kw tags; real keywords survive."""
    kws: set[str] = set()
    for card in pinned_card_db:
        card_kws = {
            t.removeprefix("kw:") for t in inferred_tags(card) if t.startswith("kw:")
        }
        kws |= card_kws
        for kw in card_kws:
            assert not kw.endswith("-specialization"), kw
            assert not kw.startswith("essence-of"), kw
    assert not kws & {"legendary", "attack", "attack-reaction", "instant"}
    assert not kws & {"and-lightning"}
    # Fragments are dropped on Essence cards only.
    bravo = pinned_card_db.get(CardKey("Bravo, Star of the Show"))
    assert bravo.essence
    assert not any(t in {"kw:ice", "kw:and-lightning"} for t in inferred_tags(bravo))
    assert {
        "go-again",
        "arcane-barrier",
        "arcane-barrier-1",
        "ward",
        "ward-x",
        "channel-ice",
        "ice-bond",
        "earth-fusion",
        "lightning-flow",
    } <= kws


def test_keyword_way_tags() -> None:
    card = make_card(
        keywords=frozenset(
            {"go-again", "ward-1", "combo", "legendary", "dorinthea-specialization"}
        ),
        unconditional_keywords=frozenset({"go-again", "legendary"}),
        conditional_keywords=frozenset(
            {"go-again", "ward-1", "dorinthea-specialization"}
        ),
        reference_keywords=frozenset({"combo"}),
    )
    keyword_tags = {t for t in inferred_tags(card) if t.startswith("kw")}
    assert keyword_tags == {
        "kw:go-again",
        "kw-unconditional:go-again",
        "kw-conditional:go-again",
        "kw:ward",
        "kw:ward-1",
        "kw-conditional:ward",
    }
