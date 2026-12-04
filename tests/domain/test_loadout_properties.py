"""Property tests for default-loadout derivation and the empty-slot warnings."""

import itertools
from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.hero_slots import slot_rules
from fab_sideboard_companion.domain.loadout import (
    DerivedLoadout,
    Loadout,
    NeedsChoice,
    derive_default,
    empty_slot_flags,
    hands_after_adding,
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


def group_of(key: CardKey, db: CardDatabase) -> str:
    """Return the slot group of ``key``: a zone name, "hands" or "modular"."""
    card = db.get(key)
    if card.hand_use is not None:
        return "hands"
    return "modular" if card.equip_zone is None else card.equip_zone.value


def largest_hands(
    hands: Counter[CardKey], db: CardDatabase, hero: CardKey
) -> Counter[CardKey] | None:
    """Return the unique largest legal sub-multiset of ``hands``, if non-empty."""
    cap = slot_rules(db.get(hero)).weapon_zones + 1
    legal = []
    for size in range(cap + 1):
        for combo in itertools.combinations_with_replacement(sorted(hands), size):
            sub = Counter(combo)
            if sub <= hands and not validate(Loadout(hands=combo), db, hero):
                legal.append(sub)
    best = [s for s in legal if not any(s != t and s <= t for t in legal)]
    return best[0] if len(best) == 1 and best[0] else None


def check_trimmed(
    result: DerivedLoadout | NeedsChoice,
    main: Counter[CardKey],
    db: CardDatabase,
    hero: CardKey,
) -> None:
    """Spares are exactly the copies a forced selection leaves out."""
    groups: dict[str, Counter[CardKey]] = {}
    for key, count in main.items():
        groups.setdefault(group_of(key, db), Counter())[key] = count
    expected: Counter[CardKey] = Counter()
    for name, held in groups.items():
        if name == "hands":
            if validate(Loadout(hands=tuple(held.elements())), db, hero):
                best = largest_hands(held, db, hero)
                if best is not None:
                    expected += held - best
        elif name != "modular" and len(held) == 1:
            expected += Counter({next(iter(held)): held.total() - 1})
    if isinstance(result, DerivedLoadout):
        assert Counter(result.spares) == expected
    else:
        contested: Counter[CardKey] = Counter()
        for conflict in result.options:
            contested |= Counter(conflict.candidates)
        assert main - Counter(result.fixed) - contested == expected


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
            st.dictionaries(st.sampled_from(items), st.integers(1, 3), max_size=8),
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
            assert Counter(result.spares) == main - Counter(result.loadout.items)
            check_warnings(result.loadout, main, card_db, hero)
        else:
            assert isinstance(result, NeedsChoice)
            assert result.options
            union: Counter[CardKey] = Counter()
            for conflict in result.options:
                union |= Counter(conflict.candidates)
            assert not set(result.fixed) & set(union)
            assert Counter(result.fixed) + union <= main
        if chosen is None:
            check_trimmed(result, main, card_db, hero)
        if isinstance(result, DerivedLoadout):
            gone = (stale,) if chosen and stale and stale not in main else ()
            assert result.dropped == gone


@settings(deadline=None)
@given(data=st.data())
def test_clicking_hand_items_keeps_the_hands_legal(
    card_db: CardDatabase, data: st.DataObject
) -> None:
    """Whatever is clicked in turn, the hands stay legal and hold the click."""
    hero = data.draw(st.sampled_from(HEROES))
    hand = [k for k in loadout_items(card_db) if card_db.get(k).hand_use is not None]
    held: tuple[CardKey, ...] = ()
    for key in data.draw(st.lists(st.sampled_from(hand), max_size=6)):
        if validate(Loadout(hands=(key,)), card_db, hero):
            continue
        held = hands_after_adding(held, key, card_db, hero)
        assert key in held
        assert not validate(Loadout(hands=held), card_db, hero)
