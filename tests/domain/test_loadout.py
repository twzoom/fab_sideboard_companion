"""Tests for the Loadout model and slot validation."""

import pytest

from fab_sideboard_companion.cards.database import CardDatabase, UnknownCardError
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import EquipZone, Pitch
from fab_sideboard_companion.domain.loadout import (
    HANDS_OVERFULL,
    MODULAR_OVERFLOW,
    NOT_LOADOUT_ITEM,
    TOO_MANY_QUIVERS,
    WRONG_ZONE,
    ZONE_OVERFULL,
    Loadout,
    ModularAssignment,
    assign_modular,
    validate,
)

HEAD = CardKey("Teklo Base Head")
CHEST = CardKey("Alluvion Constellas")
CHEST_2 = CardKey("Aether Ironweave")
ARMS = CardKey("Aether Bindings of the Third Age")
LEGS = CardKey("Achilles Accelerator")
PLATING = CardKey("Adaptive Plating")
ANOTHOS = CardKey("Anothos")  # 2H hammer
BALL_BREAKER = CardKey("Ball Breaker")  # 1H
PARRY_BLADE = CardKey("Parry Blade")  # 1H weapon + equipment
LANTERN = CardKey("Arcane Lantern")  # off-hand
QUIVER = CardKey("Driftwood Quiver")
BOW = CardKey("Dreadbore")  # 2H bow
EVO_RECALL = CardKey("Evo Recall", Pitch.BLUE)  # Instant equipment (deck card)
NITRO = CardKey("Nitro Mechanoid")  # back face
BALL_LIGHTNING = CardKey("Ball Lightning", Pitch.RED)


def codes(loadout: Loadout, db: CardDatabase) -> list[str]:
    """Return the flag codes of a validation, in flag order."""
    flags = validate(loadout, db)
    assert len(flags.errors) == len(flags)  # loadout checks only raise errors
    return [flag.code for flag in flags]


@pytest.mark.parametrize(
    ("loadout", "expected"),
    [
        pytest.param(
            Loadout(HEAD, CHEST, ARMS, LEGS, hands=(BALL_BREAKER, LANTERN)),
            [],
            id="legal-full",
        ),
        pytest.param(Loadout(), [], id="legal-empty"),
        pytest.param(Loadout(hands=(ANOTHOS,)), [], id="legal-2h"),
        pytest.param(Loadout(hands=(PARRY_BLADE, BALL_BREAKER)), [], id="legal-two-1h"),
        pytest.param(
            Loadout(hands=(ANOTHOS, BALL_BREAKER)), [HANDS_OVERFULL], id="2h-plus-1h"
        ),
        pytest.param(
            Loadout(hands=(BALL_BREAKER, PARRY_BLADE, LANTERN)),
            [HANDS_OVERFULL],
            id="three-1h",
        ),
        pytest.param(
            Loadout(head=HEAD, chest=HEAD), [ZONE_OVERFULL], id="two-head-items"
        ),
        pytest.param(
            Loadout(chest=CHEST, arms=CHEST_2), [ZONE_OVERFULL], id="two-chest-items"
        ),
        pytest.param(Loadout(arms=HEAD), [WRONG_ZONE], id="head-item-in-arms"),
        pytest.param(Loadout(head=ANOTHOS), [WRONG_ZONE], id="weapon-in-zone"),
        pytest.param(Loadout(hands=(HEAD,)), [WRONG_ZONE], id="head-in-hands"),
        pytest.param(Loadout(hands=(PLATING,)), [WRONG_ZONE], id="modular-in-hands"),
        pytest.param(Loadout(hands=(BOW, QUIVER)), [], id="quiver-beside-bow"),
        pytest.param(Loadout(hands=(QUIVER,)), [], id="quiver-alone"),
        pytest.param(
            Loadout(hands=(QUIVER, BALL_BREAKER)), [], id="quiver-and-1h-share"
        ),
        pytest.param(
            Loadout(hands=(ANOTHOS, QUIVER)),
            [HANDS_OVERFULL],
            id="quiver-needs-a-bow-not-any-2h",
        ),
        pytest.param(
            Loadout(hands=(BOW, QUIVER, BALL_BREAKER)),
            [HANDS_OVERFULL],
            id="bow-quiver-1h",
        ),
        pytest.param(
            Loadout(hands=(BOW, QUIVER, QUIVER)),
            [HANDS_OVERFULL, TOO_MANY_QUIVERS],
            id="two-quivers",
        ),
        pytest.param(
            Loadout(head=HEAD, modular=(PLATING,)), [], id="modular-fills-free-zone"
        ),
        pytest.param(Loadout(legs=PLATING), [], id="modular-placed-explicitly"),
        pytest.param(
            Loadout(HEAD, CHEST, ARMS, LEGS, modular=(PLATING,)),
            [MODULAR_OVERFLOW],
            id="modular-no-free-zone",
        ),
        pytest.param(
            Loadout(HEAD, CHEST, ARMS, modular=(PLATING, PLATING)),
            [MODULAR_OVERFLOW],
            id="too-many-modular",
        ),
        pytest.param(Loadout(modular=(HEAD,)), [WRONG_ZONE], id="zoned-as-modular"),
        pytest.param(Loadout(head=EVO_RECALL), [NOT_LOADOUT_ITEM], id="deck-equipment"),
        pytest.param(Loadout(hands=(NITRO,)), [NOT_LOADOUT_ITEM], id="back-face"),
        pytest.param(
            Loadout(modular=(BALL_LIGHTNING,)), [NOT_LOADOUT_ITEM], id="deck-card"
        ),
    ],
)
def test_loadout_slots(
    card_db: CardDatabase, loadout: Loadout, expected: list[str]
) -> None:
    """Zones hold one item, hands one 2H or two 1H/off-hand (+ a bow's quiver)."""
    assert codes(loadout, card_db) == expected


def test_modular_assignment_is_deterministic() -> None:
    """Modular items take free zones in zone order; leftovers are reported."""
    loadout = Loadout(head=HEAD, arms=ARMS, modular=(PLATING, PLATING))
    assert assign_modular(loadout) == ModularAssignment(
        placed=((PLATING, EquipZone.CHEST), (PLATING, EquipZone.LEGS)), unplaced=()
    )
    full = Loadout(HEAD, CHEST, ARMS, modular=(PLATING, PLATING))
    assert assign_modular(full) == ModularAssignment(
        placed=((PLATING, EquipZone.LEGS),), unplaced=(PLATING,)
    )


def test_fingerprint_follows_condition(card_db: CardDatabase) -> None:
    """Hand order does not matter; different cards give a different flag."""
    a = validate(Loadout(hands=(ANOTHOS, BALL_BREAKER)), card_db)
    b = validate(Loadout(hands=(BALL_BREAKER, ANOTHOS)), card_db)
    c = validate(Loadout(hands=(ANOTHOS, PARRY_BLADE)), card_db)
    assert a == b
    assert a.errors[0].fingerprint != c.errors[0].fingerprint
    assert a.errors[0].subject == "hands"


def test_loadout_views() -> None:
    """Zones, free zones and items reflect the slots; hands are sorted."""
    loadout = Loadout(head=HEAD, legs=LEGS, hands=(LANTERN, BALL_BREAKER))
    assert loadout == Loadout(head=HEAD, legs=LEGS, hands=(BALL_BREAKER, LANTERN))
    assert loadout.zone(EquipZone.HEAD) == HEAD
    assert loadout.zone(EquipZone.CHEST) is None
    assert loadout.zones == {EquipZone.HEAD: HEAD, EquipZone.LEGS: LEGS}
    assert loadout.free_zones == (EquipZone.CHEST, EquipZone.ARMS)
    assert loadout.items == (HEAD, LEGS, LANTERN, BALL_BREAKER)


def test_unknown_card_raises(card_db: CardDatabase) -> None:
    """Cards missing from the database raise, like other lookups."""
    with pytest.raises(UnknownCardError):
        validate(Loadout(head=CardKey("No Such Helm")), card_db)
