"""Tests for equipment swaps (``apply_swap``, ``apply_swaps``)."""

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
from fab_sideboard_companion.domain.rule_pairs import Swap
from fab_sideboard_companion.domain.rules import Line, Side
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine.actions import NOT_FULLY_APPLIED
from fab_sideboard_companion.engine.config import ActionContext, Configuration
from fab_sideboard_companion.engine.loadout_actions import (
    MODULAR_DROPPED,
    apply_swap,
    apply_swaps,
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


def swap(out: CardKey, *into: CardKey, count: int = 1) -> Swap:
    """Return the swap of ``count`` copies of ``out`` for one copy of each ``into``."""
    removed = Line.card(Side.REMOVE, out, count)
    added = tuple(Line.card(Side.ADD, key, count, out) for key in into)
    return Swap(out, removed, added)


@pytest.mark.parametrize(
    ("hands", "out", "into", "after"),
    [
        ((LANTERN,), LANTERN, ANOTHOS, (ANOTHOS,)),
        ((LANTERN,), LANTERN, BALL_BREAKER, (BALL_BREAKER,)),
        ((BALL_BREAKER, LANTERN), LANTERN, POLLY, (BALL_BREAKER, POLLY)),
        ((LANTERN, LANTERN), LANTERN, BALL_BREAKER, (BALL_BREAKER, LANTERN)),
        ((BALL_BREAKER,), BALL_BREAKER, ANOTHOS, (ANOTHOS,)),
    ],
)
def test_hands_swap_applies(
    card_db: CardDatabase,
    hands: tuple[CardKey, ...],
    out: CardKey,
    into: CardKey,
    after: tuple[CardKey, ...],
) -> None:
    config, ctx = setup(card_db, Loadout(head=HEAD, hands=hands))
    result = apply_swap(config, swap(out, into), ctx)
    assert result.loadout.hands == tuple(sorted(after))
    assert result.loadout.head == HEAD
    assert not result.flags


@pytest.mark.parametrize(
    ("hands", "out", "into", "hero"),
    [
        ((LANTERN, BALL_BREAKER), BALL_BREAKER, ANOTHOS, HERO),  # 2H beside an off-hand
        ((LANTERN,), LANTERN, BALL_BREAKER, BOLFAR),  # can't equip weapons
        ((LANTERN,), LANTERN, COMPASS, HERO),  # not in the decklist
        ((POLLY, LANTERN), LANTERN, POLLY, HERO),  # one copy only
        ((LANTERN,), BALL_BREAKER, ANOTHOS, HERO),  # the removed item is not worn
    ],
)
def test_hands_swap_refused(
    card_db: CardDatabase,
    hands: tuple[CardKey, ...],
    out: CardKey,
    into: CardKey,
    hero: CardKey,
) -> None:
    config, ctx = setup(card_db, Loadout(hands=hands), hero)
    result = apply_swap(config, swap(out, into), ctx)
    assert refused(config, result)
    assert result.loadout.hands == tuple(sorted(hands))


def test_swap_counts(card_db: CardDatabase) -> None:
    config, ctx = setup(card_db, Loadout(hands=(LANTERN, LANTERN)))
    both = apply_swap(config, swap(LANTERN, BALL_BREAKER, count=2), ctx)
    assert both.loadout.hands == (BALL_BREAKER, BALL_BREAKER)
    # Three copies are not worn.
    assert refused(config, apply_swap(config, swap(LANTERN, POLLY, count=3), ctx))
    # The removed copies are free again: the same card can't be both, but a
    # pooled copy of the removed item is not needed for the added one.
    one = apply_swap(config, swap(LANTERN, BALL_BREAKER), ctx)
    assert one.loadout.hands == tuple(sorted((BALL_BREAKER, LANTERN)))


def test_zone_swap(card_db: CardDatabase) -> None:
    config, ctx = setup(card_db, Loadout(head=HEAD, chest=CHEST))
    replaced = apply_swap(config, swap(CHEST, CHEST_2), ctx)
    assert replaced.loadout == Loadout(head=HEAD, chest=CHEST_2)
    assert not replaced.flags
    for out, into in (
        (CHEST, HEAD),  # no free copy: it is worn in the head slot
        (CHEST, COMPASS),  # not in the decklist
        (LEGS, CHEST_2),  # the removed item is not worn
    ):
        assert refused(config, apply_swap(config, swap(out, into), ctx)), (out, into)
    # A zone swap is deterministic.
    assert apply_swap(config, swap(CHEST, CHEST_2), ctx) == replaced


def test_zone_swap_into_an_occupied_zone_is_refused(card_db: CardDatabase) -> None:
    config, ctx = setup(card_db, Loadout(head=HEAD, chest=CHEST, hands=(LANTERN,)))
    # A hand item for a zone piece: the head zone is already taken.
    assert refused(config, apply_swap(config, swap(LANTERN, HEAD), ctx))


def test_swap_moves_modular(card_db: CardDatabase) -> None:
    # Plating sits in the head zone (first free); a chest piece swapped for a
    # head piece frees the chest and leaves the plating a place.
    config, ctx = setup(card_db, Loadout(chest=CHEST, arms=ARMS, modular=(PLATING,)))
    assert assign_modular(config.loadout).placed == ((PLATING, EquipZone.HEAD),)
    result = apply_swap(config, swap(CHEST, HEAD), ctx)
    assert not result.flags
    assert result.loadout.head == HEAD
    assert assign_modular(result.loadout).unplaced == ()


def test_swap_drops_unplaced_modular(card_db: CardDatabase) -> None:
    """A swap that leaves a modular item no zone drops it, with a warning.

    No paired swap does that (a zone piece for a zone piece frees one zone for
    one taken), so this feeds the safety net an unpaired swap.
    """
    full = Loadout(
        chest=CHEST, arms=ARMS, legs=LEGS, hands=(LANTERN,), modular=(PLATING,)
    )
    config, ctx = setup(card_db, full)
    result = apply_swap(config, swap(LANTERN, HEAD), ctx)
    assert result.loadout == Loadout(head=HEAD, chest=CHEST, arms=ARMS, legs=LEGS)
    (flag,) = result.flags
    assert flag.level is FlagLevel.WARNING
    assert flag.code == MODULAR_DROPPED
    assert flag.subject == MODULAR_SUBJECT
    assert flag.fingerprint == fingerprint_of(
        MODULAR_DROPPED, {"rule": "rule-1", "zone": None, "dropped": [PLATING]}
    )


def test_swap_not_blamed_for_existing_overflow(card_db: CardDatabase) -> None:
    # Already no room for the plating: the swap drops nothing; validate refuses.
    config, ctx = setup(
        card_db,
        Loadout(head=HEAD, chest=CHEST, arms=ARMS, legs=LEGS, modular=(PLATING,)),
    )
    assert refused(config, apply_swap(config, swap(CHEST, CHEST_2), ctx))


def test_modular_item_swaps(card_db: CardDatabase) -> None:
    # A modular item takes a zone piece's place and the reverse.
    config, ctx = setup(card_db, Loadout(head=HEAD, chest=CHEST, arms=ARMS))
    worn = apply_swap(config, swap(HEAD, PLATING), ctx)
    assert not worn.flags
    assert worn.loadout.modular == (PLATING,)
    assert worn.loadout.head is None
    assert assign_modular(worn.loadout).placed == ((PLATING, EquipZone.HEAD),)
    back = apply_swap(worn, swap(PLATING, HEAD), ctx)
    assert back.loadout == config.loadout
    two = apply_swap(config, swap(HEAD, DISSOLVER), ctx)
    swapped = apply_swap(two, swap(DISSOLVER, PLATING), ctx)
    assert swapped.loadout.modular == (PLATING,)
    # No modular item is worn to swap out.
    assert refused(config, apply_swap(config, swap(PLATING, DISSOLVER), ctx))


def test_modular_copies_swap_by_count(card_db: CardDatabase) -> None:
    pool = {**POOL, PLATING: 3}
    decklist = DeckList(HERO, card_db, default_loadout=pool)
    ctx = ActionContext(decklist, card_db, DeckTags(), "loadout rule", "rule-1")
    config = Configuration({}, Loadout(modular=(PLATING, PLATING)), None)
    one = apply_swap(config, swap(PLATING, HEAD), ctx)
    assert one.loadout.modular == (PLATING,)
    assert one.loadout.head == HEAD
    assert not one.flags
    assert refused(config, apply_swap(config, swap(PLATING, HEAD, count=3), ctx))


def test_swap_over_a_preferred_modular(card_db: CardDatabase) -> None:
    """The removed piece's zone is the preferred zone of an added modular item."""
    config, ctx = setup(card_db, Loadout(head=HEAD, chest=CHEST))
    result = apply_swap(config, swap(CHEST, PLATING), ctx)
    assert result.loadout.preferred == ((EquipZone.CHEST, PLATING),)
    assert assign_modular(result.loadout).placed == ((PLATING, EquipZone.CHEST),)


@pytest.mark.parametrize("turned", [False, True], ids=["in order", "turned"])
def test_swaps_that_only_fit_together(card_db: CardDatabase, *, turned: bool) -> None:
    config, ctx = setup(card_db, Loadout(chest=CHEST, modular=(PLATING,)))
    # The chest piece can't come in before the worn one has left.
    swaps = [swap(PLATING, CHEST_2), swap(CHEST, DISSOLVER)]
    assert refused(config, apply_swap(config, swaps[0], ctx))

    result = apply_swaps(config, swaps[::-1] if turned else swaps, ctx)

    assert result.loadout == Loadout(chest=CHEST_2, modular=(DISSOLVER,))
    assert not result.flags


def test_a_hands_setup_that_only_fits_together(card_db: CardDatabase) -> None:
    config, ctx = setup(card_db, Loadout(hands=(BALL_BREAKER, LANTERN)))
    swaps = [swap(BALL_BREAKER, BOW), swap(LANTERN, QUIVER)]
    assert refused(config, apply_swap(config, swaps[0], ctx))

    result = apply_swaps(config, swaps, ctx)

    assert result.loadout == Loadout(hands=(BOW, QUIVER))
    assert not result.flags


def test_swaps_that_never_fit_leave_the_others(card_db: CardDatabase) -> None:
    config, ctx = setup(card_db, Loadout(chest=CHEST, hands=(LANTERN,)))
    swaps = [swap(HEAD, PLATING), swap(CHEST, CHEST_2)]  # no head piece is worn

    result = apply_swaps(config, swaps, ctx)

    assert result.loadout == Loadout(chest=CHEST_2, hands=(LANTERN,))
    (flag,) = result.flags.errors
    assert f"only 0 of {HEAD} worn" in flag.message
