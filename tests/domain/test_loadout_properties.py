"""Property tests for default-loadout derivation and the empty-slot warnings."""

from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.loadout import (
    DerivedLoadout,
    Loadout,
    NeedsChoice,
    derive_default,
    empty_slot_flags,
    validate,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase

HEROES = (
    CardKey("Dorinthea Ironsong"),
    CardKey("Kayo, Armed and Dangerous"),  # 1 weapon zone
    CardKey("Bolfar, Bear Hands"),  # can't equip weapons
    CardKey("Gravy Bones, Shipwrecked Looter"),
)
POLLY = CardKey("Polly Cranka")  # Perched companion: off-hand loadout equipment
DISSOLVER = CardKey("Adaptive Dissolver")  # second modular item: items shift


def loadout_items(db: CardDatabase) -> list[CardKey]:
    """Every loadout item (equipment or weapon in the loadout) in the fixture."""
    return sorted(
        card.key
        for card in db
        if card.counts_toward_decklist and (card.is_equipment or card.is_weapon)
    )


def added(loadout: Loadout, key: CardKey, db: CardDatabase) -> Loadout | None:
    """Add ``key`` where its card data puts it; ``None`` if its zone is taken."""
    card = db.get(key)
    if card.hand_use is not None:
        return replace(loadout, hands=(*loadout.hands, key))
    if card.equip_zone is None:
        return replace(loadout, modular=(*loadout.modular, key))
    if loadout.zone(card.equip_zone) is not None:
        return None
    return loadout.with_zone(card.equip_zone, key)


def check_warnings(
    loadout: Loadout, main: Counter[CardKey], db: CardDatabase, hero: CardKey
) -> None:
    """Spare keys named by a warning are exactly those that can be added."""
    flags = empty_slot_flags(loadout, main, db, hero)
    text = " | ".join(flag.message for flag in flags)
    spare = main - Counter(loadout.items)
    addable = set()
    for key in spare:
        bigger = added(loadout, key, db)
        if bigger is not None and not validate(bigger, db, hero):
            addable.add(key)
    named = {key for key in spare if str(key) in text}
    # An equipped key is named as the bow or the modular item that moves.
    assert addable <= named
    assert named - set(loadout.items) <= addable


@pytest.mark.slow
@settings(max_examples=300, deadline=None)
@given(data=st.data())
def test_derivation_properties(card_db: CardDatabase, data: st.DataObject) -> None:
    """Derived loadouts are legal sub-multisets; warnings and options add up."""
    items = loadout_items(card_db)
    assert {POLLY, DISSOLVER} <= set(items)
    hero = data.draw(st.sampled_from(HEROES), label="hero")
    main = Counter(
        data.draw(
            st.dictionaries(st.sampled_from(items), st.integers(1, 2), max_size=8),
            label="main",
        )
    )
    choice = Counter(
        {
            key: count
            for key in sorted(main)
            if (count := data.draw(st.integers(0, main[key]), label=str(key)))
        }
    )
    stale = data.draw(st.sampled_from([None, *items]), label="stale")
    if stale is not None and stale not in main:
        choice[stale] += 1
    for chosen in (None, choice):
        result = derive_default(main, card_db, hero, chosen)
        if isinstance(result, DerivedLoadout):
            assert not validate(result.loadout, card_db, hero)
            assert Counter(result.loadout.items) <= main
            check_warnings(result.loadout, main, card_db, hero)
        else:
            assert isinstance(result, NeedsChoice)
            assert result.options
            union: Counter[CardKey] = Counter()
            for conflict in result.options:
                union |= Counter(conflict.candidates)
            assert not set(result.fixed) & set(union)
            covered = Counter(result.fixed) + union
            # Only spare copies of an already covered key may be left out.
            assert covered <= main
            assert set(covered) == set(main)
        expected_dropped = (stale,) if chosen and stale and stale not in main else ()
        assert result.dropped == expected_dropped
