"""Tests for the loadout actions (zone, hands, modular)."""

from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import EquipZone, FlagLevel
from fab_sideboard_companion.domain.flags import fingerprint_of
from fab_sideboard_companion.domain.loadout import (
    MODULAR_SUBJECT,
    Loadout,
    assign_modular,
)
from fab_sideboard_companion.domain.rules import (
    HandsChange,
    ModularChange,
    ZoneChange,
)
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine.actions import NOT_FULLY_APPLIED
from fab_sideboard_companion.engine.config import ActionContext, Configuration
from fab_sideboard_companion.engine.loadout_actions import (
    MODULAR_DROPPED,
    apply_hands_change,
    apply_modular_change,
    apply_zone_change,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase

HERO = CardKey("Dorinthea Ironsong")
BOLFAR = CardKey("Bolfar, Bear Hands")  # can't equip weapons
HEAD = CardKey("Teklo Base Head")
CHEST = CardKey("Alluvion Constellas")
CHEST_2 = CardKey("Aether Ironweave")
ARMS = CardKey("Aether Bindings of the Third Age")
LEGS = CardKey("Achilles Accelerator")
PLATING = CardKey("Adaptive Plating")  # modular
DISSOLVER = CardKey("Adaptive Dissolver")  # modular, sorts before Plating
ANOTHOS = CardKey("Anothos")  # 2H hammer
TALISHAR = CardKey("Talishar, the Lost Prince")  # 2H
BALL_BREAKER = CardKey("Ball Breaker")  # 1H
LANTERN = CardKey("Arcane Lantern")  # off-hand
COMPASS = CardKey("Compass of Sunken Depths")  # off-hand
POLLY = CardKey("Polly Cranka")  # perched companion
BOW = CardKey("Dreadbore")  # 2H bow
QUIVER = CardKey("Driftwood Quiver")
POOL = {
    HEAD: 1,
    CHEST: 1,
    CHEST_2: 1,
    ARMS: 1,
    LEGS: 1,
    PLATING: 1,
    DISSOLVER: 1,
    ANOTHOS: 1,
    TALISHAR: 1,
    BALL_BREAKER: 2,
    LANTERN: 2,
    POLLY: 1,
    BOW: 1,
    QUIVER: 2,
}


def setup(
    card_db: CardDatabase, loadout: Loadout, hero: CardKey = HERO
) -> tuple[Configuration, ActionContext]:
    """Return a configuration holding ``loadout`` and a context with ``POOL``."""
    decklist = DeckList(hero, card_db, default_loadout=POOL)
    ctx = ActionContext(decklist, card_db, DeckTags(), "loadout rule", "rule-1")
    return Configuration({}, loadout, None), ctx


def refused(before: Configuration, after: Configuration) -> bool:
    """Return whether ``after`` is ``before`` plus one not-applied Error flag."""
    (flag,) = after.flags.errors
    return (
        flag.code == NOT_FULLY_APPLIED
        and flag.level is FlagLevel.ERROR
        and after.loadout == before.loadout
        and after.match_deck == before.match_deck
    )


@pytest.mark.parametrize(
    "items",
    [
        [ANOTHOS],
        [BOW, QUIVER],
        [BALL_BREAKER, BALL_BREAKER],
        [BALL_BREAKER, LANTERN],
        [BALL_BREAKER, POLLY],
        [QUIVER],
        [QUIVER, BALL_BREAKER],
        [LANTERN, LANTERN],
        [],
    ],
)
def test_hands_setup_applies(card_db: CardDatabase, items: list[CardKey]) -> None:
    config, ctx = setup(card_db, Loadout(head=HEAD, hands=(LANTERN,)))
    result = apply_hands_change(config, HandsChange(items=tuple(items)), ctx)
    assert result.loadout.hands == tuple(sorted(items))
    assert result.loadout.head == HEAD
    assert not result.flags


@pytest.mark.parametrize(
    ("items", "hero"),
    [
        ([ANOTHOS, TALISHAR], HERO),
        ([ANOTHOS, BALL_BREAKER], HERO),
        ([QUIVER, QUIVER], HERO),
        ([HEAD], HERO),
        ([BALL_BREAKER], BOLFAR),
        ([COMPASS], HERO),  # not in the decklist
        ([POLLY, POLLY], HERO),  # one copy only
    ],
)
def test_hands_setup_refused(
    card_db: CardDatabase, items: list[CardKey], hero: CardKey
) -> None:
    config, ctx = setup(card_db, Loadout(hands=(LANTERN,)), hero)
    result = apply_hands_change(config, HandsChange(items=tuple(items)), ctx)
    assert refused(config, result)
    assert result.loadout.hands == (LANTERN,)


def test_hands_setup_checked(card_db: CardDatabase) -> None:
    config, ctx = setup(card_db, Loadout(hands=(LANTERN,)))
    same = apply_hands_change(config, HandsChange(items=(LANTERN,)), ctx)
    assert same == config  # the result already holds: no flag
    again = apply_hands_change(config, HandsChange(items=(LANTERN, LANTERN)), ctx)
    assert again.loadout.hands == (LANTERN, LANTERN)
    # A card worn in the hands doesn't block other cards for the hands.
    busy, ctx = setup(card_db, Loadout(hands=(BALL_BREAKER,), modular=(PLATING,)))
    result = apply_hands_change(busy, HandsChange(items=(ANOTHOS,)), ctx)
    assert result.loadout.hands == (ANOTHOS,)


def test_empty_zone(card_db: CardDatabase) -> None:
    config, ctx = setup(card_db, Loadout(head=HEAD, chest=CHEST))
    emptied = apply_zone_change(config, ZoneChange(zone=EquipZone.HEAD, item=None), ctx)
    assert emptied.loadout == Loadout(chest=CHEST)
    assert not emptied.flags
    again = apply_zone_change(emptied, ZoneChange(zone=EquipZone.HEAD, item=None), ctx)
    assert again == emptied
    same = apply_zone_change(config, ZoneChange(zone=EquipZone.CHEST, item=CHEST), ctx)
    assert same == config
    replaced = apply_zone_change(
        config, ZoneChange(zone=EquipZone.CHEST, item=CHEST_2), ctx
    )
    assert replaced.loadout == Loadout(head=HEAD, chest=CHEST_2)
    assert not replaced.flags
    for zone, item in (
        (EquipZone.ARMS, HEAD),  # another zone
        (EquipZone.HEAD, PLATING),  # zone-less modular item
        (EquipZone.HEAD, ANOTHOS),  # a weapon
        (EquipZone.HEAD, COMPASS),  # not in the decklist
        (EquipZone.CHEST, HEAD),  # no free copy: it is worn in the head slot
    ):
        result = apply_zone_change(config, ZoneChange(zone=zone, item=item), ctx)
        assert refused(config, result), (zone, item)


def test_zone_change_fills_an_empty_zone(card_db: CardDatabase) -> None:
    config, ctx = setup(card_db, Loadout())
    result = apply_zone_change(config, ZoneChange(zone=EquipZone.LEGS, item=LEGS), ctx)
    assert result.loadout == Loadout(legs=LEGS)


def test_zone_change_moves_modular(card_db: CardDatabase) -> None:
    # Plating sits in the head zone (first free); filling it moves it to legs.
    config, ctx = setup(card_db, Loadout(chest=CHEST, arms=ARMS, modular=(PLATING,)))
    assert assign_modular(config.loadout).placed == ((PLATING, EquipZone.HEAD),)
    result = apply_zone_change(config, ZoneChange(zone=EquipZone.HEAD, item=HEAD), ctx)
    assert not result.flags
    assert result.loadout.head == HEAD
    assert assign_modular(result.loadout).placed == ((PLATING, EquipZone.LEGS),)
    # With no other free zone the plating drops out, with a warning.
    full, ctx = setup(
        card_db, Loadout(chest=CHEST, arms=ARMS, legs=LEGS, modular=(PLATING,))
    )
    result = apply_zone_change(full, ZoneChange(zone=EquipZone.HEAD, item=HEAD), ctx)
    assert result.loadout == Loadout(head=HEAD, chest=CHEST, arms=ARMS, legs=LEGS)
    (flag,) = result.flags
    assert flag.level is FlagLevel.WARNING
    assert flag.code == MODULAR_DROPPED
    assert flag.subject == MODULAR_SUBJECT
    assert flag.fingerprint == fingerprint_of(
        MODULAR_DROPPED,
        {
            "rule": "rule-1",
            "zone": "head",
            "dropped": [PLATING],
        },
    )


def test_zone_change_drops_only_unplaced_modular(card_db: CardDatabase) -> None:
    # Two worn modular items, free zones head and legs; filling head leaves one.
    config, ctx = setup(
        card_db, Loadout(chest=CHEST, arms=ARMS, modular=(DISSOLVER, PLATING))
    )
    assert not assign_modular(config.loadout).unplaced
    change = ZoneChange(zone=EquipZone.HEAD, item=HEAD)
    result = apply_zone_change(config, change, ctx)
    assert result.loadout.modular == (DISSOLVER,)
    assert assign_modular(result.loadout).placed == ((DISSOLVER, EquipZone.LEGS),)
    (flag,) = result.flags
    assert flag.code == MODULAR_DROPPED
    assert flag.fingerprint == fingerprint_of(
        MODULAR_DROPPED, {"rule": "rule-1", "zone": "head", "dropped": [PLATING]}
    )
    assert apply_zone_change(config, change, ctx) == result


def test_zone_change_not_blamed_for_existing_overflow(card_db: CardDatabase) -> None:
    # Already no room for the plating: the change drops nothing; validate refuses.
    config, ctx = setup(
        card_db,
        Loadout(head=HEAD, chest=CHEST, arms=ARMS, legs=LEGS, modular=(PLATING,)),
    )
    result = apply_zone_change(
        config, ZoneChange(zone=EquipZone.CHEST, item=CHEST_2), ctx
    )
    assert refused(config, result)


def test_modular_wear_needs_free_zone(card_db: CardDatabase) -> None:
    config, ctx = setup(card_db, Loadout(head=HEAD, chest=CHEST, arms=ARMS))
    worn = apply_modular_change(
        config, ModularChange(item=PLATING, wear=True, count=1), ctx
    )
    assert not worn.flags
    assert worn.loadout.modular == (PLATING,)
    assert assign_modular(worn.loadout).placed == ((PLATING, EquipZone.LEGS),)
    again = apply_modular_change(
        worn, ModularChange(item=PLATING, wear=True, count=1), ctx
    )
    assert again == worn
    removed = apply_modular_change(
        worn, ModularChange(item=PLATING, wear=False, count=1), ctx
    )
    assert removed.loadout == config.loadout
    assert not removed.flags
    nothing = apply_modular_change(config, modular(1, wear=False), ctx)
    assert refused(config, nothing)  # nothing worn to remove

    full, ctx = setup(card_db, Loadout(head=HEAD, chest=CHEST, arms=ARMS, legs=LEGS))
    result = apply_modular_change(
        full, ModularChange(item=PLATING, wear=True, count=1), ctx
    )
    assert refused(full, result)
    assert not result.loadout.modular


def test_modular_change_refuses_other_items(card_db: CardDatabase) -> None:
    config, ctx = setup(card_db, Loadout())
    for item in (HEAD, COMPASS):  # zoned equipment; not in the decklist
        for wear in (True, False):
            result = apply_modular_change(
                config, ModularChange(item=item, wear=wear, count=1), ctx
            )
            assert refused(config, result), (item, wear)
    worn, ctx = setup(card_db, Loadout(head=HEAD))
    result = apply_modular_change(
        worn, ModularChange(item=HEAD, wear=False, count=1), ctx
    )
    assert refused(worn, result)


def modular(count: int, *, wear: bool) -> ModularChange:
    """Return a change of ``count`` Adaptive Plating copies."""
    return ModularChange(item=PLATING, wear=wear, count=count)


def test_modular_remove_count(card_db: CardDatabase) -> None:
    pool = {**POOL, PLATING: 3}
    decklist = DeckList(HERO, card_db, default_loadout=pool)
    ctx = ActionContext(decklist, card_db, DeckTags(), "loadout rule", "rule-1")
    config = Configuration({}, Loadout(modular=(PLATING, PLATING)), None)
    one = apply_modular_change(config, modular(1, wear=False), ctx)
    assert one.loadout.modular == (PLATING,)
    assert not one.flags
    both = apply_modular_change(config, modular(2, wear=False), ctx)
    assert both.loadout.modular == ()
    assert not both.flags
    assert refused(config, apply_modular_change(config, modular(3, wear=False), ctx))
    none = Configuration({}, Loadout(), None)
    assert refused(none, apply_modular_change(none, modular(1, wear=False), ctx))


def test_modular_wear_count(card_db: CardDatabase) -> None:
    pool = {**POOL, PLATING: 2}
    decklist = DeckList(HERO, card_db, default_loadout=pool)
    ctx = ActionContext(decklist, card_db, DeckTags(), "loadout rule", "rule-1")
    half = Loadout(head=HEAD, chest=CHEST)
    none = Configuration({}, half, None)
    two = apply_modular_change(none, modular(2, wear=True), ctx)
    assert two.loadout.modular == (PLATING, PLATING)
    assert not two.flags
    assert assign_modular(two.loadout).placed == (
        (PLATING, EquipZone.ARMS),
        (PLATING, EquipZone.LEGS),
    )
    one = Configuration({}, replace(half, modular=(PLATING,)), None)
    assert apply_modular_change(one, modular(2, wear=True), ctx).loadout == (
        two.loadout
    )
    assert apply_modular_change(one, modular(1, wear=True), ctx) == one
    assert apply_modular_change(two, modular(1, wear=True), ctx) == two
    assert apply_modular_change(two, modular(2, wear=True), ctx) == two
    # Only one free copy in the pool.
    single = DeckList(HERO, card_db, default_loadout={**POOL, PLATING: 1})
    one_copy = replace(ctx, decklist=single)
    assert refused(none, apply_modular_change(none, modular(2, wear=True), one_copy))
    # Only one free zone.
    tight = Configuration({}, Loadout(head=HEAD, chest=CHEST, arms=ARMS), None)
    assert refused(tight, apply_modular_change(tight, modular(2, wear=True), ctx))


@pytest.mark.parametrize(
    ("filled", "worn", "dropped"),
    [
        pytest.param((), (PLATING,), (), id="the-preferred-copy-moves"),
        pytest.param(
            ((EquipZone.ARMS, ARMS), (EquipZone.LEGS, LEGS)),
            (DISSOLVER, PLATING),
            (PLATING,),
            id="the-last-in-name-order-drops-although-preferred",
        ),
    ],
)
def test_zone_change_over_a_preferred_modular(
    card_db: CardDatabase,
    filled: tuple[tuple[EquipZone, CardKey], ...],
    worn: tuple[CardKey, ...],
    dropped: tuple[CardKey, ...],
) -> None:
    """A rule treats a chosen slot like any other: it only places the others."""
    loadout = Loadout(modular=worn, preferred=((EquipZone.HEAD, PLATING),))
    for zone, item in filled:
        loadout = loadout.with_zone(zone, item)
    config, ctx = setup(card_db, loadout)
    result = apply_zone_change(config, ZoneChange(zone=EquipZone.HEAD, item=HEAD), ctx)
    after = result.loadout
    assert after.head == HEAD
    assert assign_modular(after).unplaced == ()
    assert sorted(after.modular) == sorted(set(worn) - set(dropped))
    assert [flag.code for flag in result.flags] == [MODULAR_DROPPED] * bool(dropped)
