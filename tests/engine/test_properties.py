"""Property tests of the resolver on random decks, tags and rule sets (sample data)."""

from collections import Counter
from typing import TYPE_CHECKING

import pytest
from hypothesis import assume, event, given, settings, strategies as st

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import EquipZone
from fab_sideboard_companion.domain.loadout import (
    DerivedLoadout,
    derive_default,
    validate,
)
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    Condition,
    HeroScope,
    Line,
    Rule,
)
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine.actions import NOT_FULLY_APPLIED
from fab_sideboard_companion.engine.config import available_sideboard, default_config
from fab_sideboard_companion.engine.loadout_actions import MODULAR_DROPPED
from fab_sideboard_companion.engine.matching import applicable_rules, protected_set
from fab_sideboard_companion.engine.resolve import (
    PROTECTED_SKIP,
    ResolveInputs,
    resolve_traced,
)
from fab_sideboard_companion.engine.tags import inferred_tags
from tests.factories import cut, cut_tag, deck_swap, put, put_tag, swap_lines, tag_swap

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.flags import Flag
    from fab_sideboard_companion.engine.config import Configuration

HERO = CardKey("Dorinthea Ironsong")
OPPONENTS = (CardKey("Aurora, Shooting Star"), CardKey("Kano"))
ROLE_TAGS = ("slow", "fast")
AGGRO = Condition(opponent_tags=frozenset({"aggro"}))
SETTINGS = settings(max_examples=150, deadline=None)

type Data = st.DataObject


def deck_pool(db: CardDatabase) -> list[CardKey]:
    """Return the sample deck cards (pitchless and pitched), without the hero."""
    return sorted(card.key for card in db if card.counts_in_match_deck)[:10]


def equipment_pool(db: CardDatabase) -> list[CardKey]:
    """Return the sample loadout items."""
    return sorted(
        card.key
        for card in db
        if card.counts_toward_decklist and (card.is_equipment or card.is_weapon)
    )


def gear_groups(
    db: CardDatabase,
) -> tuple[dict[EquipZone, list[CardKey]], list[CardKey], list[CardKey]]:
    """Return the sample gear by zone, the hand items and the modular items."""
    zones: dict[EquipZone, list[CardKey]] = {zone: [] for zone in EquipZone}
    hands: list[CardKey] = []
    modular: list[CardKey] = []
    for key in equipment_pool(db):
        card = db.get(key)
        if card.hand_use is not None:
            hands.append(key)
        elif card.equip_zone is None:
            modular.append(key)
        else:
            zones[card.equip_zone].append(key)
    return zones, hands, modular


def draw_counts(
    data: Data, keys: list[CardKey], high: int, label: str
) -> dict[CardKey, int]:
    """Draw a small ``card -> count`` mapping over ``keys``."""
    return data.draw(
        st.dictionaries(st.sampled_from(keys), st.integers(1, high), max_size=6),
        label=label,
    )


def draw_group(
    data: Data, deck: list[CardKey], db: CardDatabase, kinds: tuple[int, ...]
) -> tuple[Line, ...]:
    """Draw lines that belong together: a deck change, a tag change or a swap."""
    kind = data.draw(st.sampled_from(kinds), label="kind")
    if kind == 0:
        outs = draw_counts(data, deck, 3, "outs")
        ins = {
            k: n for k, n in draw_counts(data, deck, 3, "ins").items() if k not in outs
        }
        assume(outs or ins)
        return deck_swap(outs, ins)
    if kind == 1:
        cut_name = data.draw(st.sampled_from(ROLE_TAGS), label="cut tag")
        add = data.draw(st.sampled_from((*ROLE_TAGS, "core")), label="add tag")
        count = data.draw(st.integers(1, 3), label="count")
        concentrate = data.draw(st.booleans(), label="concentrate")
        return tag_swap(cut_name, add, count, concentrate=concentrate)
    if kind == 2:
        count = data.draw(st.integers(1, 3), label="count")
        key = data.draw(st.sampled_from(deck), label="key")
        return (put(key, count),) if data.draw(st.booleans()) else (cut(key, count),)
    return draw_swap(data, db, kind)


def draw_swap(data: Data, db: CardDatabase, kind: int) -> tuple[Line, ...]:
    """Draw an equipment swap: zone pieces (3), hands items (4) or modular (5)."""
    zones, hand_gear, modular_gear = gear_groups(db)
    if kind == 3:
        roomy = [zone for zone in EquipZone if len(zones[zone]) >= 2]
        zone = data.draw(st.sampled_from(roomy), label="zone")
        out, into = data.draw(
            st.lists(st.sampled_from(zones[zone]), min_size=2, max_size=2, unique=True)
        )
        return swap_lines(out, into)
    if kind == 4:
        out, into = data.draw(
            st.lists(st.sampled_from(hand_gear), min_size=2, max_size=2, unique=True)
        )
        return swap_lines(out, into)
    pieces = [key for zone in EquipZone for key in zones[zone]]
    item = data.draw(st.sampled_from(modular_gear), label="modular")
    other = data.draw(st.sampled_from([*pieces, *modular_gear]), label="partner")
    assume(item != other)
    if data.draw(st.booleans(), label="wear"):
        return swap_lines(other, item)
    return swap_lines(item, other)


def merged(groups: list[tuple[Line, ...]]) -> tuple[Line, ...]:
    """Join line groups, leaving out a group that names a card an earlier one has."""
    used: set[CardKey] = set()
    lines: list[Line] = []
    for group in groups:
        keys = {line.key for line in group if line.key is not None}
        if keys & used:
            continue
        used |= keys
        lines.extend(group)
    return tuple(lines)


def draw_rules(
    data: Data,
    deck: list[CardKey],
    db: CardDatabase,
    kinds: tuple[int, ...] = (0, 1, 2, 3, 4, 5),
) -> list[Rule]:
    """Draw up to six general and hero rules with random priorities."""
    rules = []
    for i in range(data.draw(st.integers(1, 6), label="rule count")):
        lines = merged(
            [
                draw_group(data, deck, db, kinds)
                for _ in range(data.draw(st.integers(1, 3), label="line groups"))
            ]
        )
        is_hero = data.draw(st.booleans(), label="hero rule")
        rules.append(
            Rule(
                id=f"00000000-0000-4000-8000-{i:012d}",
                scope=HeroScope(hero=OPPONENTS[0]) if is_hero else GENERAL,
                condition=None if is_hero else AGGRO,
                lines=lines,
                priority=data.draw(st.integers(-3, 3), label="priority"),
            )
        )
    return rules


def draw_world(
    data: Data, db: CardDatabase, *, tight: bool = False
) -> tuple[DeckList, DeckTags, Configuration, Matchup]:
    """Draw a decklist, its tags, the default configuration and a matchup."""
    deck = deck_pool(db)
    main = draw_counts(data, deck, 3, "main")
    side = draw_counts(data, deck, 2, "side")
    zones, hand_gear, modular_gear = gear_groups(db)
    loadout: Counter[CardKey] = Counter()
    for zone in EquipZone:
        loadout.update(data.draw(st.lists(st.sampled_from(zones[zone]), max_size=1)))
    loadout.update(data.draw(st.lists(st.sampled_from(hand_gear), max_size=2)))
    # ``tight``: as many modular items as free zones, so a zone change pushes one out.
    free = 4 - sum(1 for zone in EquipZone if loadout.keys() & set(zones[zone]))
    size = (min(free, 3), min(free, 3)) if tight and free else (1, 3)
    loadout.update(
        data.draw(
            st.lists(st.sampled_from(modular_gear), min_size=size[0], max_size=size[1])
        )
    )
    side_gear: Counter[CardKey] = Counter()
    for zone in (
        EquipZone
    ):  # spare zone pieces a rule can equip, so modular items get pushed out
        side_gear.update(data.draw(st.lists(st.sampled_from(zones[zone]), max_size=1)))
    side_gear.update(data.draw(st.lists(st.sampled_from(hand_gear), max_size=1)))
    decklist = DeckList(
        HERO,
        db,
        main=main,
        side_cards=side,
        default_loadout=loadout,
        side_equipment=side_gear,
    )
    derived = derive_default(decklist.default_loadout, db, HERO)
    assume(isinstance(derived, DerivedLoadout))
    assert isinstance(derived, DerivedLoadout)
    cards = sorted(set(main) | set(side))
    tags = DeckTags()
    for key in cards:
        for role in ROLE_TAGS:
            if data.draw(st.booleans(), label=f"{key} {role}"):
                tags = tags.add_role_tag(key, role)
        if data.draw(st.integers(0, 3), label=f"{key} core") == 0:
            tags = tags.lock(key)
    for hero in OPPONENTS:
        tags = tags.add_opponent_tag(hero, "aggro")
    tags = tags.sync_rankings({k: inferred_tags(db.get(k)) for k in cards})
    return decklist, tags, default_config(decklist, derived), Matchup(hero=OPPONENTS[0])


def new_flags(result: Configuration, start: Configuration) -> list[Flag]:
    """Return the flags the resolution added to the start's."""
    return [f for f in result.flags if f not in start.flags]


def clean(result: Configuration, start: Configuration) -> bool:
    """Whether resolution raised no flag (nothing refused, nothing skipped)."""
    return not new_flags(result, start)


@pytest.mark.slow
@SETTINGS
@given(data=st.data())
def test_tag_lines_change_size_by_counts(card_db: CardDatabase, data: Data) -> None:
    """Fully applied tag lines change the match-deck count by their difference."""
    decklist, tags, start, matchup = draw_world(data, card_db)
    out = data.draw(st.integers(0, 3), label="out count")
    into = data.draw(st.integers(0, 3), label="in count")
    assume(out or into)
    lines = []
    if out:
        lines.append(
            cut_tag(
                data.draw(st.sampled_from(ROLE_TAGS)),
                out,
                concentrate=data.draw(st.booleans()),
            )
        )
    if into:
        lines.append(put_tag(data.draw(st.sampled_from(ROLE_TAGS)), into))
    rule = Rule(
        id="00000000-0000-4000-8000-000000000001",
        scope=GENERAL,
        condition=AGGRO,
        lines=tuple(lines),
        priority=0,
    )
    result = resolve_traced(
        start, ResolveInputs(decklist, card_db, tags, (rule,), matchup)
    ).config
    if clean(result, start):
        assert result.match_deck_count - start.match_deck_count == into - out
    else:
        assert all(f.code == NOT_FULLY_APPLIED for f in new_flags(result, start))


@pytest.mark.slow
@SETTINGS
@given(data=st.data())
def test_card_lines_change_size_by_counts(card_db: CardDatabase, data: Data) -> None:
    """Fully applied card lines change the size by their added minus cut counts."""
    decklist, tags, start, matchup = draw_world(data, card_db)
    main = start.match_deck
    side = available_sideboard(start, decklist)
    assume(main or side)
    outs = {k: data.draw(st.integers(0, n), label=f"out {k}") for k, n in main.items()}
    outs = {k: n for k, n in outs.items() if n}
    ins = {
        k: data.draw(st.integers(0, n), label=f"in {k}")
        for k, n in side.items()
        if k not in outs
    }
    ins = {k: n for k, n in ins.items() if n}
    assume(outs or ins)
    rule = Rule(
        id="00000000-0000-4000-8000-000000000001",
        scope=GENERAL,
        condition=AGGRO,
        lines=deck_swap(outs, ins),
        priority=0,
    )
    result = resolve_traced(
        start, ResolveInputs(decklist, card_db, tags, (rule,), matchup)
    ).config
    expected = sum(ins.values()) - sum(outs.values())
    if clean(result, start):
        assert result.match_deck_count - start.match_deck_count == expected
    else:
        assert {f.code for f in new_flags(result, start)} <= {
            NOT_FULLY_APPLIED,
            PROTECTED_SKIP,
        }


@pytest.mark.slow
@SETTINGS
@given(data=st.data())
def test_protected_never_picked(card_db: CardDatabase, data: Data) -> None:
    """General rules leave protected cards alone; no rule cuts a core card."""
    decklist, tags, start, matchup = draw_world(data, card_db)
    rules = tuple(draw_rules(data, deck_pool(card_db), card_db))
    inputs = ResolveInputs(decklist, card_db, tags, rules, matchup)
    _, hero = applicable_rules(rules, matchup, tags, card_db)
    protected = protected_set(hero, tags, card_db)
    traced = resolve_traced(start, inputs)
    after_general, final = traced.after_general, traced.config
    before = start.match_deck
    for key in protected.cuts:
        assert after_general.match_deck[key] >= before[key], key
    for key in protected.adds:
        assert after_general.match_deck[key] <= before[key], key
    for key in tags.core:
        assert final.match_deck[key] >= before[key], key


@pytest.mark.slow
@settings(max_examples=300, deadline=None)  # modular drops are rare (about 5%)
@given(data=st.data())
def test_loadout_within_slots(card_db: CardDatabase, data: Data) -> None:
    """Whatever the rules do, the loadout stays legal for the deck's hero."""
    decklist, tags, start, matchup = draw_world(data, card_db, tight=True)
    rules = tuple(
        draw_rules(data, deck_pool(card_db), card_db, kinds=(2, 3, 3, 3, 4, 5, 5))
    )
    inputs = ResolveInputs(decklist, card_db, tags, rules, matchup)
    final = resolve_traced(start, inputs).config
    assert not validate(final.loadout, card_db, decklist.hero)
    codes = {f.code for f in new_flags(final, start)}
    event(f"modular dropped: {MODULAR_DROPPED in codes}")
    event(f"loadout changed: {final.loadout != start.loadout}")


@pytest.mark.slow
@SETTINGS
@given(data=st.data())
def test_resolve_deterministic(card_db: CardDatabase, data: Data) -> None:
    """Resolving twice, the rule list reversed, gives equal configurations."""
    decklist, tags, start, matchup = draw_world(data, card_db)
    rules = tuple(draw_rules(data, deck_pool(card_db), card_db))
    first = resolve_traced(
        start, ResolveInputs(decklist, card_db, tags, rules, matchup)
    ).config
    again = resolve_traced(
        start, ResolveInputs(decklist, card_db, tags, rules[::-1], matchup)
    ).config
    assert first == again
