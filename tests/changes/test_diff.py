"""Tests for the decklist diff shown on a sync (T25)."""

import copy
import dataclasses
import pickle
from collections import Counter
from typing import TYPE_CHECKING, cast

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes.diff import (
    ZONE_PAIRS,
    CardChange,
    DecklistDiff,
    Move,
    ZoneCount,
    diff,
)
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList, DeckZone
from fab_sideboard_companion.domain.enums import Pitch

if TYPE_CHECKING:
    from typing import Unpack

    from fab_sideboard_companion.domain.decklist import ZoneCounts

DASH = CardKey("Dash, Inventor Extraordinaire")
PUFFIN = CardKey("Puffin")
BALL_RED = CardKey("Ball Lightning", Pitch.RED)
BALL_YELLOW = CardKey("Ball Lightning", Pitch.YELLOW)
BALL_BLUE = CardKey("Ball Lightning", Pitch.BLUE)
BALL_WHITE = CardKey("Ball Lightning")  # synthetic, see ``with_white_ball``
SINGULARITY = CardKey("Singularity", Pitch.RED)
COPPER_COG = CardKey("Copper Cog", Pitch.BLUE)
BATTERY_PACK = CardKey("Evo Battery Pack", Pitch.YELLOW)  # Action equipment
HEAD = CardKey("Teklo Base Head")
BLASTER = CardKey("Teklo Blaster")
LEGS = CardKey("Achilles Accelerator")
ARAKNI = CardKey("Arakni, Redback")
LEVIA = CardKey("Levia, Redeemed")

MAIN = DeckZone.MAIN
LOADOUT = DeckZone.DEFAULT_LOADOUT
SIDE = DeckZone.SIDE_CARDS
SIDE_EQUIPMENT = DeckZone.SIDE_EQUIPMENT
DEMI = DeckZone.DEMI_HEROES


def deck(
    db: CardDatabase, hero: CardKey = DASH, **zones: Unpack[ZoneCounts]
) -> DeckList:
    """Build a decklist for ``hero``."""
    return DeckList(hero, db, **zones)


def with_white_ball(card_db: CardDatabase) -> CardDatabase:
    """Return the sample database plus a pitchless copy of Ball Lightning."""
    white = card_db.get(BALL_RED).model_copy(update={"key": BALL_WHITE})
    return CardDatabase({**{card.key: card for card in card_db}, white.key: white})


def with_battery_pack_as_equipment(card_db: CardDatabase) -> CardDatabase:
    """Return the sample database with Evo Battery Pack reclassified as a head."""
    head = card_db.get(HEAD).model_copy(update={"key": BATTERY_PACK})
    return CardDatabase({**{card.key: card for card in card_db}, head.key: head})


def test_partial_move_detected(card_db: CardDatabase) -> None:
    """3 main becoming 2 main + 1 side is a move of 1, not a count change."""
    result = diff(
        deck(card_db, main={BALL_RED: 3}),
        deck(card_db, main={BALL_RED: 2}, side_cards={BALL_RED: 1}),
    )
    assert result.changes == (
        CardChange(BALL_RED, (ZoneCount(MAIN, 3, 2), ZoneCount(SIDE, 0, 1))),
    )
    assert result.moves == (Move(BALL_RED, MAIN, SIDE, 1),)
    assert not result.added
    assert not result.cut
    assert not result.count_changed
    assert not result.rezoned
    assert result.changes[0].residual == ()
    assert result.human_summary() == (
        "Ball Lightning (red): 1 copy moved from main to sideboard",
    )


def test_add_cut_count(card_db: CardDatabase) -> None:
    """A new key is added, a gone key cut, a changed total a count change."""
    result = diff(
        deck(card_db, main={SINGULARITY: 3, COPPER_COG: 2}),
        deck(card_db, main={SINGULARITY: 2, BALL_RED: 1}),
    )
    assert result.added == (CardChange(BALL_RED, (ZoneCount(MAIN, 0, 1),)),)
    assert result.cut == (CardChange(COPPER_COG, (ZoneCount(MAIN, 2, 0),)),)
    assert result.count_changed == (CardChange(SINGULARITY, (ZoneCount(MAIN, 3, 2),)),)
    assert not result.moves
    assert (result.count_changed[0].before, result.count_changed[0].after) == (3, 2)
    assert result.human_summary() == (
        "Ball Lightning (red): added, 1 copy in main",
        "Copper Cog (blue): cut, 2 copies from main",
        "Singularity (red): 2 copies, was 3; -1 in main",
    )


ZONE_KEYS = [
    pytest.param(MAIN, SINGULARITY, id="main"),
    pytest.param(LOADOUT, HEAD, id="default_loadout"),
    pytest.param(SIDE, SINGULARITY, id="side_cards"),
    pytest.param(SIDE_EQUIPMENT, LEGS, id="side_equipment"),
    pytest.param(DEMI, ARAKNI, id="demi_heroes"),
]


@pytest.mark.parametrize(("zone", "key"), ZONE_KEYS)
def test_added_in_each_zone(
    card_db: CardDatabase, zone: DeckZone, key: CardKey
) -> None:
    """A key new to any zone is added there."""
    result = diff(deck(card_db), DeckList(DASH, card_db, **{zone.value: {key: 2}}))
    assert result.added == (CardChange(key, (ZoneCount(zone, 0, 2),)),)
    assert result.changes == result.added
    assert (result.cut, result.count_changed, result.moves) == ((), (), ())


@pytest.mark.parametrize(("zone", "key"), ZONE_KEYS)
def test_cut_in_each_zone(card_db: CardDatabase, zone: DeckZone, key: CardKey) -> None:
    """A key gone from any zone is cut from there."""
    result = diff(DeckList(DASH, card_db, **{zone.value: {key: 2}}), deck(card_db))
    assert result.cut == (CardChange(key, (ZoneCount(zone, 2, 0),)),)
    assert result.changes == result.cut
    assert (result.added, result.count_changed, result.moves) == ((), (), ())


@pytest.mark.parametrize(("zone", "key"), ZONE_KEYS)
def test_count_changed_in_each_zone(
    card_db: CardDatabase, zone: DeckZone, key: CardKey
) -> None:
    """Another total in the same zone is a count change with that residual."""
    result = diff(
        DeckList(DASH, card_db, **{zone.value: {key: 1}}),
        DeckList(DASH, card_db, **{zone.value: {key: 3}}),
    )
    assert result.count_changed == (CardChange(key, (ZoneCount(zone, 1, 3),)),)
    assert result.count_changed[0].residual == ((zone, 2),)
    assert result.changes == result.count_changed
    assert (result.added, result.cut, result.moves) == ((), (), ())


@pytest.mark.parametrize(
    ("old", "new", "move", "line"),
    [
        (
            {"default_loadout": {HEAD: 1}},
            {"side_equipment": {HEAD: 1}},
            Move(HEAD, LOADOUT, SIDE_EQUIPMENT, 1),
            (
                "Teklo Base Head: 1 copy moved from main-deck equipment to sideboard "
                "equipment"
            ),
        ),
        (
            {"side_equipment": {HEAD: 1}},
            {"default_loadout": {HEAD: 1}},
            Move(HEAD, SIDE_EQUIPMENT, LOADOUT, 1),
            (
                "Teklo Base Head: 1 copy moved from sideboard equipment to main-deck "
                "equipment"
            ),
        ),
    ],
    ids=["to_sideboard", "to_loadout"],
)
def test_equipment_moves(
    card_db: CardDatabase,
    old: ZoneCounts,
    new: ZoneCounts,
    move: Move,
    line: str,
) -> None:
    """Equipment between main-deck and sideboard equipment moves."""
    result = diff(deck(card_db, **old), deck(card_db, **new))
    assert result.moves == (move,)
    assert (result.added, result.cut, result.count_changed) == ((), (), ())
    assert result.human_summary() == (line,)


def test_side_to_main_move(card_db: CardDatabase) -> None:
    """Sideboard copies going to main are a move the other way."""
    result = diff(
        deck(card_db, main={SINGULARITY: 1}, side_cards={SINGULARITY: 2}),
        deck(card_db, main={SINGULARITY: 3}),
    )
    assert result.moves == (Move(SINGULARITY, SIDE, MAIN, 2),)
    assert not result.count_changed
    assert result.human_summary() == (
        "Singularity (red): 2 copies moved from sideboard to main",
    )


def test_move_plus_count_change(card_db: CardDatabase) -> None:
    """3 main -> 1 main + 1 side: a move of 1 and a count change 3 -> 2."""
    result = diff(
        deck(card_db, main={BALL_RED: 3}),
        deck(card_db, main={BALL_RED: 1}, side_cards={BALL_RED: 1}),
    )
    (change,) = result.changes
    assert change.moves == (Move(BALL_RED, MAIN, SIDE, 1),)
    assert result.count_changed == (change,)
    assert change.residual == ((MAIN, -1),)
    assert result.human_summary() == (
        "Ball Lightning (red): 1 copy moved from main to sideboard",
        "Ball Lightning (red): 2 copies, was 3; -1 in main",
    )


def test_new_copies_stay_where_they_are(card_db: CardDatabase) -> None:
    """2 main -> 2 main + 1 side is only a count change, gained in the side."""
    result = diff(
        deck(card_db, main={BALL_RED: 2}),
        deck(card_db, main={BALL_RED: 2}, side_cards={BALL_RED: 1}),
    )
    (change,) = result.changes
    assert change.zones == (ZoneCount(MAIN, 2, 2), ZoneCount(SIDE, 0, 1))
    assert change.changed_zones == (ZoneCount(SIDE, 0, 1),)
    assert not result.moves
    assert result.count_changed == (change,)
    assert result.human_summary() == (
        "Ball Lightning (red): 3 copies, was 2; +1 in sideboard",
    )


def test_move_back_plus_more_copies(card_db: CardDatabase) -> None:
    """1 main + 2 side -> 3 main + 1 side: 1 moved to main, 1 more in main."""
    result = diff(
        deck(card_db, main={SINGULARITY: 1}, side_cards={SINGULARITY: 2}),
        deck(card_db, main={SINGULARITY: 3}, side_cards={SINGULARITY: 1}),
    )
    (change,) = result.changes
    assert change.moves == (Move(SINGULARITY, SIDE, MAIN, 1),)
    assert change.residual == ((MAIN, 1),)
    assert result.human_summary() == (
        "Singularity (red): 1 copy moved from sideboard to main",
        "Singularity (red): 4 copies, was 3; +1 in main",
    )


def test_demi_heroes(card_db: CardDatabase) -> None:
    """Demi-Heroes are added, cut or recounted, never moved."""
    result = diff(
        deck(card_db, demi_heroes={LEVIA: 1, ARAKNI: 1}),
        deck(card_db, demi_heroes={ARAKNI: 2}),
    )
    assert result.cut == (CardChange(LEVIA, (ZoneCount(DEMI, 1, 0),)),)
    assert result.count_changed == (CardChange(ARAKNI, (ZoneCount(DEMI, 1, 2),)),)
    assert not result.moves
    assert result.human_summary() == (
        "Levia, Redeemed: cut, 1 copy from Demi-Heroes",
        "Arakni, Redback: 2 copies, was 1; +1 in Demi-Heroes",
    )


def test_hero_change(card_db: CardDatabase) -> None:
    """A different hero is reported first; the cards are compared as usual."""
    result = diff(
        deck(card_db, main={COPPER_COG: 2}),
        deck(card_db, PUFFIN, main={COPPER_COG: 2}),
    )
    assert result.hero_changed == (DASH, PUFFIN)
    assert not result.changes
    assert not result.is_empty
    assert result.human_summary() == (
        "Hero changed from Dash, Inventor Extraordinaire to Puffin",
    )


def test_identical_decklists_give_empty_diff(card_db: CardDatabase) -> None:
    """Equal decklists (built separately) have no changes and no summary."""
    zones: ZoneCounts = {
        "main": {SINGULARITY: 3, BATTERY_PACK: 1},
        "default_loadout": {HEAD: 1, BLASTER: 1},
        "side_cards": {SINGULARITY: 1},
        "side_equipment": {LEGS: 1},
        "demi_heroes": {ARAKNI: 1},
    }
    result = diff(deck(card_db, **zones), deck(card_db, **zones))
    assert result == DecklistDiff()
    assert result.is_empty
    assert result.human_summary() == ()


def test_white_and_red_kept_apart(card_db: CardDatabase) -> None:
    """The white and red versions of a name are separate keys, white first."""
    db = with_white_ball(card_db)
    result = diff(
        deck(db, main={BALL_WHITE: 2, BALL_RED: 1}),
        deck(db, main={BALL_RED: 2}, side_cards={BALL_WHITE: 1}),
    )
    assert [change.key for change in result.changes] == [BALL_WHITE, BALL_RED]
    white, red = result.changes
    assert white.moves == (Move(BALL_WHITE, MAIN, SIDE, 1),)
    assert white.residual == ((MAIN, -1),)
    assert red.zones == (ZoneCount(MAIN, 1, 2),)
    assert result.human_summary() == (
        "Ball Lightning: 1 copy moved from main to sideboard",
        "Ball Lightning: 1 copy, was 2; -1 in main",
        "Ball Lightning (red): 2 copies, was 1; +1 in main",
    )


def test_deterministic_order(card_db: CardDatabase) -> None:
    """Changes are sorted by name, then pitch, whatever the input order."""
    old = deck(card_db, main={SINGULARITY: 1, BALL_BLUE: 1, BALL_RED: 1})
    new_zones: ZoneCounts = {
        "main": {BALL_YELLOW: 1, COPPER_COG: 1},
        "side_cards": {BALL_BLUE: 1, BALL_RED: 2},
    }
    reordered: ZoneCounts = {
        "side_cards": {BALL_RED: 2, BALL_BLUE: 1},
        "main": {COPPER_COG: 1, BALL_YELLOW: 1},
    }
    result = diff(old, deck(card_db, **new_zones))
    assert [change.key for change in result.changes] == [
        BALL_RED,
        BALL_YELLOW,
        BALL_BLUE,
        COPPER_COG,
        SINGULARITY,
    ]
    assert diff(old, deck(card_db, **reordered)) == result
    assert result.moves == (
        Move(BALL_RED, MAIN, SIDE, 1),
        Move(BALL_BLUE, MAIN, SIDE, 1),
    )


def test_reclassified_card_is_not_a_move(card_db: CardDatabase) -> None:
    """A key going from main to the loadout (new card data) changes zones only."""
    loadout_db = with_battery_pack_as_equipment(card_db)
    result = diff(
        deck(card_db, main={BATTERY_PACK: 2}),
        deck(loadout_db, default_loadout={BATTERY_PACK: 2}),
    )
    (change,) = result.changes
    assert change.zones == (ZoneCount(MAIN, 2, 0), ZoneCount(LOADOUT, 0, 2))
    assert not result.moves
    assert (result.added, result.cut, result.count_changed) == ((), (), ())
    assert result.rezoned == (change,)
    assert result.human_summary() == (
        (
            "Evo Battery Pack (yellow): 2 copies, zones changed: -2 in main, "
            "+2 in main-deck equipment"
        ),
    )


def test_reclassified_into_the_other_pair_is_not_a_move(
    card_db: CardDatabase,
) -> None:
    """Main -> sideboard equipment crosses pairs: no move, a count change."""
    loadout_db = with_battery_pack_as_equipment(card_db)
    result = diff(
        deck(card_db, main={BATTERY_PACK: 2}),
        deck(loadout_db, side_equipment={BATTERY_PACK: 1}),
    )
    assert not result.moves
    assert result.human_summary() == (
        (
            "Evo Battery Pack (yellow): 1 copy, was 2; -2 in main, "
            "+1 in sideboard equipment"
        ),
    )


def test_human_summary_groups(card_db: CardDatabase) -> None:
    """Lines come grouped: hero, added, cut, moved, count changes."""
    old = deck(
        card_db,
        main={SINGULARITY: 2, BALL_RED: 3, BALL_YELLOW: 2},
        default_loadout={HEAD: 1, BLASTER: 1},
        side_cards={SINGULARITY: 1},
        demi_heroes={ARAKNI: 1},
    )
    new = deck(
        card_db,
        PUFFIN,
        main={BALL_RED: 1, BALL_YELLOW: 2, COPPER_COG: 2},
        default_loadout={BLASTER: 1},
        side_cards={BALL_RED: 1, BALL_YELLOW: 1, COPPER_COG: 1},
        side_equipment={HEAD: 1, LEGS: 1},
        demi_heroes={ARAKNI: 1, LEVIA: 1},
    )
    assert diff(old, new).human_summary() == (
        "Hero changed from Dash, Inventor Extraordinaire to Puffin",
        "Achilles Accelerator: added, 1 copy in sideboard equipment",
        "Copper Cog (blue): added, 3 copies: 2 in main, 1 in sideboard",
        "Levia, Redeemed: added, 1 copy in Demi-Heroes",
        "Singularity (red): cut, 3 copies: 2 from main, 1 from sideboard",
        "Ball Lightning (red): 1 copy moved from main to sideboard",
        (
            "Teklo Base Head: 1 copy moved from main-deck equipment to sideboard "
            "equipment"
        ),
        "Ball Lightning (red): 2 copies, was 3; -1 in main",
        "Ball Lightning (yellow): 3 copies, was 2; +1 in sideboard",
    )


def test_diff_is_immutable_value(card_db: CardDatabase) -> None:
    """The diff and its parts are frozen and hashable."""
    result = diff(deck(card_db, main={BALL_RED: 3}), deck(card_db))
    for value, attr in (
        (result, "changes"),
        (result.changes[0], "key"),
        (result.changes[0].zones[0], "after"),
        (result, "is_empty"),
    ):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(value, attr, None)
    assert hash(result) == hash(diff(deck(card_db, main={BALL_RED: 3}), deck(card_db)))


def test_diff_rejects_unsorted_changes() -> None:
    """Direct construction must keep the sorted, one-entry-per-key order."""
    red = CardChange(BALL_RED, (ZoneCount(MAIN, 0, 1),))
    blue = CardChange(BALL_BLUE, (ZoneCount(MAIN, 0, 1),))
    with pytest.raises(ValueError, match="sorted by key"):
        DecklistDiff(changes=(blue, red))
    with pytest.raises(ValueError, match="sorted by key"):
        DecklistDiff(changes=(red, red))
    with pytest.raises(ValueError, match="two different heroes"):
        DecklistDiff(hero_changed=(DASH, DASH))


def test_zone_count_rejects_bad_values() -> None:
    """A zone count needs a ``DeckZone`` and counts of 0 or more."""
    with pytest.raises(ValueError, match="must not be negative"):
        ZoneCount(MAIN, -1, 2)
    with pytest.raises(ValueError, match="must not be negative"):
        ZoneCount(MAIN, 2, -1)
    with pytest.raises(TypeError, match="must be a DeckZone"):
        ZoneCount(cast("DeckZone", "main"), 1, 2)


@pytest.mark.parametrize(
    ("zones", "match"),
    [
        pytest.param((), "at least one zone", id="empty"),
        pytest.param(
            (ZoneCount(SIDE, 0, 1), ZoneCount(MAIN, 1, 0)),
            "DeckZone order",
            id="unordered",
        ),
        pytest.param(
            (ZoneCount(MAIN, 0, 2), ZoneCount(MAIN, 1, 0)),
            "DeckZone order",
            id="repeated",
        ),
        pytest.param(
            (ZoneCount(MAIN, 1, 2), ZoneCount(SIDE, 0, 0)),
            "zone with no copies",
            id="zero_zone",
        ),
        pytest.param((ZoneCount(MAIN, 2, 2),), "no zone that changed", id="no_delta"),
    ],
)
def test_card_change_rejects_bad_zones(
    zones: tuple[ZoneCount, ...], match: str
) -> None:
    """A change must list each zone once, in order, with copies and a delta."""
    with pytest.raises(ValueError, match=match):
        CardChange(BALL_RED, zones)


def test_card_change_and_diff_need_tuples() -> None:
    """Lists are rejected, so a rebuilt change stays hashable and immutable."""
    zones = [ZoneCount(MAIN, 0, 1)]
    with pytest.raises(TypeError, match="zones must be a tuple"):
        CardChange(BALL_RED, cast("tuple[ZoneCount, ...]", zones))
    change = CardChange(BALL_RED, tuple(zones))
    with pytest.raises(TypeError, match="changes must be a tuple"):
        DecklistDiff(changes=cast("tuple[CardChange, ...]", [change]))


@pytest.mark.parametrize(
    ("source", "target", "count", "match"),
    [
        pytest.param(MAIN, SIDE, 0, "at least 1", id="zero"),
        pytest.param(MAIN, SIDE, -1, "at least 1", id="negative"),
        pytest.param(MAIN, LOADOUT, 1, "zone pair", id="across_pairs"),
        pytest.param(MAIN, MAIN, 1, "zone pair", id="same_zone"),
        pytest.param(DEMI, MAIN, 1, "zone pair", id="demi_heroes"),
    ],
)
def test_move_rejects_bad_values(
    source: DeckZone, target: DeckZone, count: int, match: str
) -> None:
    """A move needs at least one copy and a ``ZONE_PAIRS`` pair."""
    with pytest.raises(ValueError, match=match):
        Move(BALL_RED, source, target, count)


# Absent zones are drawn often so added and cut keys come up; move-only keys
# stay rare at random, so the examples below pin them.
_ZONE_COUNTS = st.one_of(
    st.just((0, 0)), st.tuples(st.integers(0, 4), st.integers(0, 4))
)
_ABSENT = dict.fromkeys(DeckZone, (0, 0))


@settings(max_examples=500, deadline=None, derandomize=True)
@given(st.fixed_dictionaries(dict.fromkeys(DeckZone, _ZONE_COUNTS)))
@example({**_ABSENT, MAIN: (3, 2), SIDE: (0, 1)})
@example({**_ABSENT, MAIN: (1, 3), SIDE: (2, 0)})
@example({**_ABSENT, LOADOUT: (1, 0), SIDE_EQUIPMENT: (1, 2)})
@example(
    {**_ABSENT, MAIN: (2, 1), SIDE: (0, 1), LOADOUT: (0, 1), SIDE_EQUIPMENT: (1, 0)}
)
def test_card_change_arithmetic(counts: dict[DeckZone, tuple[int, int]]) -> None:
    """Moves and residual explain every zone's delta, maximally and exactly."""
    zones = tuple(
        ZoneCount(zone, *counts[zone]) for zone in DeckZone if any(counts[zone])
    )
    if not any(count.delta for count in zones):
        return
    change = CardChange(BALL_RED, zones)
    by_zone = {count.zone: count for count in zones}
    explained: Counter[DeckZone] = Counter()
    for move in change.moves:
        explained[move.source] -= move.count
        explained[move.target] += move.count
        assert move.count <= by_zone[move.source].before
        assert move.count <= by_zone[move.target].after
    for zone, delta in change.residual:
        explained[zone] += delta
    for zone in DeckZone:
        assert explained[zone] == (by_zone[zone].delta if zone in by_zone else 0)
    residual = dict(change.residual)
    assert sum(residual.values()) == change.after - change.before
    for first, second in ZONE_PAIRS:
        assert residual.get(first, 0) * residual.get(second, 0) >= 0
    if change.is_added or change.is_cut:
        assert change.moves == ()
    moved_only = bool(change.moves) and not change.residual
    kinds = [
        change.is_added,
        change.is_cut,
        change.is_count_changed,
        change.is_rezoned,
        moved_only,
    ]
    assert kinds.count(True) == 1
    assert DecklistDiff(changes=(change,)).human_summary()


def test_diff_dataclasses_are_frozen_with_slots(card_db: CardDatabase) -> None:
    """All four diff dataclasses use slots and reject every assignment."""
    zone_count = ZoneCount(MAIN, 3, 2)
    change = CardChange(BALL_RED, (zone_count,))
    values = (
        zone_count,
        Move(BALL_RED, MAIN, SIDE, 1),
        change,
        diff(deck(card_db, main={BALL_RED: 3}), deck(card_db)),
    )
    for value in values:
        assert "__slots__" in vars(type(value))
        assert not hasattr(value, "__dict__")
        for clone in (value, copy.copy(value), copy.deepcopy(value)):
            assert clone == value
        assert pickle.loads(pickle.dumps(value)) == value
        attrs = [f.name for f in dataclasses.fields(value)]
        attrs += [
            name
            for name, member in vars(type(value)).items()
            if isinstance(member, property)
        ]
        for attr in (*attrs, "undeclared"):
            with pytest.raises((dataclasses.FrozenInstanceError, AttributeError)):
                setattr(value, attr, None)
