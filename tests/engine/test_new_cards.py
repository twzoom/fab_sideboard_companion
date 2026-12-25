"""Tests for suggesting matchups for a new sideboard card."""

import datetime as dt
from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING, TypedDict, Unpack

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import (
    Format,
    HandUse,
    Pitch,
    PlanKind,
)
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    Condition,
    HeroScope,
    Line,
    Rule,
)
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine.deck_resolution import DeckInputs, resolve_deck
from fab_sideboard_companion.engine.new_cards import new_card_matches
from tests.factories import (
    FILLERS,
    FUTURE,
    FUTURE_HEAD,
    LOADOUT_BLADE_A,
    LOADOUT_BLADE_B,
    LOADOUT_CHEST,
    LOADOUT_HEAD,
    SIDE_FILLERS,
    SPARE_HEAD,
    UNDATED,
    cc_legal_heroes,
    clean_card_db,
    clean_decklist,
    cut,
    deck_swap,
    make_card,
    put,
    swap_lines,
    tag_swap,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fab_sideboard_companion.engine.new_cards import PlanMatch

TODAY = dt.date(2026, 12, 3)
BRAVO = CardKey("Bravo, Star of the Show")
DORI = CardKey("Dorinthea Ironsong")
GRAVY = CardKey("Gravy Bones, Shipwrecked Looter")
KAYO = CardKey("Kayo, Armed and Dangerous")
HEROES = (BRAVO, DORI, GRAVY, KAYO)
GONE = CardKey("Gone Hero")
OTHER, NEW = SIDE_FILLERS[0], SIDE_FILLERS[1]
CUT, TWIN = FILLERS[0], FILLERS[1]
SPARE_BLADE = CardKey("Spare Blade")
GREAT_BLADE = CardKey("Great Blade")
PLATE = CardKey("Spare Plate")
WORN_PLATE = CardKey("Worn Plate")


@pytest.fixture
def db(card_db: CardDatabase) -> CardDatabase:
    base = cc_legal_heroes(clean_card_db(card_db), *(h.name for h in HEROES))
    weapon = frozenset({"weapon"})
    equipment = frozenset({"equipment"})
    extra = [
        make_card(
            SPARE_BLADE.name, Pitch.WHITE, types=weapon, hand_use=HandUse.ONE_HANDED
        ),
        make_card(
            GREAT_BLADE.name, Pitch.WHITE, types=weapon, hand_use=HandUse.TWO_HANDED
        ),
        make_card(PLATE.name, Pitch.WHITE, types=equipment),
        make_card(WORN_PLATE.name, Pitch.WHITE, types=equipment),
    ]
    cards = {card.key: card for card in base} | {card.key: card for card in extra}
    for key in (NEW, OTHER):
        cards[key] = cards[key].model_copy(update={"keywords": frozenset({"dash"})})
    return CardDatabase(cards, version=base.version)


def rule(
    number: int, *lines: Line, hero: CardKey | None = None, tag: str = "aggro"
) -> Rule:
    return Rule(
        id=f"00000000-0000-4000-8000-{number:012d}",
        scope=GENERAL if hero is None else HeroScope(hero=hero),
        condition=None if hero else Condition(opponent_tags=frozenset({tag})),
        lines=lines,
        priority=number,
    )


def aggro(*heroes: CardKey, tags: DeckTags | None = None) -> DeckTags:
    tags = tags or DeckTags()
    for hero in heroes or (BRAVO,):
        tags = tags.add_opponent_tag(hero, "aggro")
    return tags


def roles(*pairs: tuple[CardKey, str], tags: DeckTags | None = None) -> DeckTags:
    tags = tags or aggro()
    for key, name in pairs:
        tags = tags.add_role_tag(key, name)
    return tags


def decklist(db: CardDatabase, **side_equipment: int) -> DeckList:
    clean = clean_decklist(db)
    extra = {
        SPARE_BLADE: side_equipment.get("blade", 0),
        GREAT_BLADE: side_equipment.get("great", 0),
        PLATE: side_equipment.get("plate", 0),
    }
    return DeckList(
        clean.hero,
        db,
        main=clean.main,
        side_cards=clean.side_cards,
        default_loadout=clean.default_loadout,
        side_equipment=dict(clean.side_equipment)
        | {key: n for key, n in extra.items() if n},
    )


class _Changes(TypedDict, total=False):
    decklist: DeckList
    loadout_choice: Counter[CardKey]
    matchups: tuple[Matchup, ...]


def matches(
    db: CardDatabase,
    key: CardKey,
    rules: Iterable[Rule],
    tags: DeckTags,
    dismissed: tuple[PlanKey, ...] = (),
    **changes: Unpack[_Changes],
) -> tuple[PlanMatch, ...]:
    """Match ``key`` in the sample deck; ``changes`` replace inputs fields."""
    inputs = DeckInputs(
        deck_id=1,
        name="Test",
        format=Format.CC,
        decklist=decklist(db),
        loadout_choice=None,
        tags=tags,
        rules=tuple(rules),
        matchups=tuple(Matchup(hero=h) for h in HEROES),
        pair_acks=frozenset(),
    )
    inputs = replace(inputs, **changes)
    results = resolve_deck(inputs, db, today=TODAY)
    return new_card_matches(inputs, results, db, key, dismissed)


def slow_swap(count: int = 1, add: str = "wall") -> tuple[Line, ...]:
    return tag_swap("slow", add, count)


# OTHER ranks above NEW (CardKey order), so a one-copy tag swap never picks NEW.
def ranked(add: str = "wall") -> DeckTags:
    tags = roles((OTHER, add), (CUT, "slow"))
    return tags.add_role_tag(NEW, add)


def test_tag_swap_add_tag(db: CardDatabase) -> None:
    (found,) = matches(db, NEW, [rule(1, *slow_swap())], ranked())

    assert found.plan.hero == BRAVO
    (reason,) = found.reasons
    assert reason.tags == ("wall",)
    assert reason.twin is None


def test_inferred_add_tag(db: CardDatabase) -> None:
    swap = tag_swap("slow", "kw:dash", 1)

    (found,) = matches(db, NEW, [rule(1, *swap)], roles((CUT, "slow")))

    assert found.reasons[0].tags == ("kw:dash",)


def test_cut_tag_ignored(db: CardDatabase) -> None:
    tags = roles((NEW, "slow"), (OTHER, "wall"), (CUT, "slow"))

    assert matches(db, NEW, [rule(1, *slow_swap())], tags) == ()


def test_tag_swap_count(db: CardDatabase) -> None:
    tags = ranked()

    (one,) = matches(db, NEW, [rule(1, *slow_swap(1))], tags)
    # NEW joins below three other sideboard copies, so a swap of three never
    # picks it; it has two sideboard copies itself.
    others = roles((OTHER, "wall"), (FUTURE, "wall"), (UNDATED, "wall"), (CUT, "slow"))
    others = others.sync_rankings({key: frozenset() for key in decklist(db).card_keys})
    (capped,) = matches(
        db, NEW, [rule(1, *slow_swap(3))], others.add_role_tag(NEW, "wall")
    )

    assert one.reasons[0].lines == deck_swap(ins={NEW: 1})
    assert capped.reasons[0].lines == deck_swap(ins={NEW: 2})


@pytest.mark.parametrize(
    "lines",
    [deck_swap(outs={CUT: 3}, ins={TWIN: 3}), (put(TWIN, 3),)],
)
def test_role_twin(db: CardDatabase, lines: tuple[Line, ...]) -> None:
    tags = roles((TWIN, "wall"), (NEW, "wall"))

    (found,) = matches(db, NEW, [rule(1, *lines)], tags)

    (reason,) = found.reasons
    assert (reason.twin, reason.tags) == (TWIN, ("wall",))
    # NEW has two sideboard copies.
    assert reason.lines == deck_swap(ins={NEW: 2})


def test_inferred_twin_ignored(db: CardDatabase) -> None:
    swap = deck_swap(outs={CUT: 1}, ins={OTHER: 1})

    assert matches(db, NEW, [rule(1, *swap)], aggro()) == ()


def test_a_cut_card_is_no_twin(db: CardDatabase) -> None:
    tags = roles((TWIN, "wall"), (NEW, "wall"))

    assert matches(db, NEW, [rule(1, cut(TWIN))], tags) == ()


def test_reason_order(db: CardDatabase) -> None:
    tags = ranked().add_role_tag(TWIN, "wall").add_role_tag(CUT, "wall")
    later = rule(2, put(TWIN))
    first = rule(
        1,
        *deck_swap(ins={TWIN: 1, CUT: 2}),
    )
    own = rule(3, *slow_swap(), hero=BRAVO)

    (found,) = matches(db, NEW, [own, later, first], tags)

    assert [r.rule for r in found.reasons] == [first, later, own]
    low = min(CUT, TWIN)
    assert found.reasons[0].twin == low
    assert found.reasons[0].lines == deck_swap(ins={NEW: 2 if low == CUT else 1})


def test_excluded(db: CardDatabase) -> None:
    tags = ranked().add_role_tag(TWIN, "wall")
    tags = aggro(BRAVO, DORI, GRAVY, tags=tags)
    general = rule(1, put(TWIN))
    naming = rule(2, cut(NEW), hero=GRAVY)
    matchups = (
        Matchup(hero=BRAVO, archived=True),
        Matchup(hero=DORI, disabled_rule_ids=frozenset({general.id})),
        Matchup(hero=GRAVY, disabled_rule_ids=frozenset({naming.id})),
        Matchup(hero=KAYO),
    )

    assert matches(db, NEW, [general, naming], tags, matchups=matchups) == ()


def test_dismissed_and_held(db: CardDatabase) -> None:
    tags = aggro(BRAVO, DORI, tags=ranked().add_role_tag(TWIN, "wall"))
    general = rule(1, put(TWIN))
    brings = rule(2, *deck_swap(outs={CUT: 1}, ins={NEW: 1}), tag="go")
    tags = tags.add_opponent_tag(DORI, "go")

    assert matches(db, NEW, [general, brings], tags, dismissed=(PlanKey(BRAVO),)) == ()


def test_a_card_outside_the_sideboard_matches_nothing(db: CardDatabase) -> None:
    tags = roles((TWIN, "wall"), (CUT, "wall"))

    assert matches(db, CUT, [rule(1, put(TWIN))], tags) == ()


def test_gone_hero_skipped(db: CardDatabase) -> None:
    tags = aggro(BRAVO, GONE, tags=ranked().add_role_tag(TWIN, "wall"))
    matchups = (Matchup(hero=GONE), Matchup(hero=BRAVO))

    found = matches(db, NEW, [rule(1, put(TWIN))], tags, matchups=matchups)

    assert [m.plan.hero for m in found] == [BRAVO]


FUTURE_TWIN = swap_lines(LOADOUT_HEAD, FUTURE_HEAD)
"""A rule that wears a head piece the new head piece shares a role with."""


def test_equipment_zone(db: CardDatabase) -> None:
    tags = roles((SPARE_HEAD, "wall"), (FUTURE_HEAD, "wall"))

    (found,) = matches(db, SPARE_HEAD, [rule(1, *FUTURE_TWIN)], tags)

    assert found.reasons[0].lines == swap_lines(LOADOUT_HEAD, SPARE_HEAD)
    assert found.reasons[0].twin == FUTURE_HEAD


def test_pitchless_equipment(db: CardDatabase) -> None:
    assert SPARE_HEAD.pitch is Pitch.WHITE
    tags = roles((SPARE_HEAD, "wall"), (FUTURE_HEAD, "wall"))

    assert matches(db, SPARE_HEAD, [rule(1, *FUTURE_TWIN)], tags)


def test_equipment_that_cannot_take_the_place(db: CardDatabase) -> None:
    tags = roles((SPARE_HEAD, "wall"), (SPARE_BLADE, "wall"))
    blade = swap_lines(LOADOUT_BLADE_A, SPARE_BLADE)

    # A head piece can't take a weapon's place; a tag line names no item.
    assert matches(db, SPARE_HEAD, [rule(1, *blade), rule(2, *slow_swap())], tags) == ()


def test_equipment_fits_what_the_line_replaces(db: CardDatabase) -> None:
    tags = roles((SPARE_HEAD, "wall"), (WORN_PLATE, "wall"))

    # A head piece could swap with the modular plate, but the plate took a chest.
    chest = rule(1, *swap_lines(LOADOUT_CHEST, WORN_PLATE))
    assert matches(db, SPARE_HEAD, [chest], tags) == ()
    head = rule(1, *swap_lines(LOADOUT_HEAD, WORN_PLATE))
    (found,) = matches(db, SPARE_HEAD, [head], tags)
    assert found.reasons[0].lines == swap_lines(LOADOUT_HEAD, SPARE_HEAD)


@pytest.mark.parametrize(
    "lines",
    [
        swap_lines(CardKey("Gone Piece"), FUTURE_HEAD),
        swap_lines(LOADOUT_HEAD, CardKey("Gone Piece")),
    ],
    ids=["replaced", "worn"],
)
def test_equipment_line_gone_from_the_card_data(
    db: CardDatabase, lines: tuple[Line, ...]
) -> None:
    tags = roles(
        (SPARE_HEAD, "wall"), (FUTURE_HEAD, "wall"), (CardKey("Gone Piece"), "wall")
    )

    assert matches(db, SPARE_HEAD, [rule(1, *lines)], tags) == ()


def test_equipment_weapon(db: CardDatabase) -> None:
    tags = roles((SPARE_BLADE, "wall"), (GREAT_BLADE, "wall"))
    great = swap_lines(LOADOUT_BLADE_B, GREAT_BLADE)

    (found,) = matches(
        db, SPARE_BLADE, [rule(1, *great)], tags, decklist=decklist(db, blade=1)
    )

    assert found.reasons[0].lines == swap_lines(LOADOUT_BLADE_B, SPARE_BLADE)


def test_equipment_count_is_capped_by_the_copies(db: CardDatabase) -> None:
    tags = roles((SPARE_BLADE, "wall"), (GREAT_BLADE, "wall"))
    two = swap_lines(LOADOUT_BLADE_B, GREAT_BLADE, 2)

    (found,) = matches(
        db, SPARE_BLADE, [rule(1, *two)], tags, decklist=decklist(db, blade=1)
    )

    assert found.reasons[0].lines == swap_lines(LOADOUT_BLADE_B, SPARE_BLADE, 1)


def test_equipment_modular(db: CardDatabase) -> None:
    tags = roles((PLATE, "wall"), (WORN_PLATE, "wall"))
    wear = swap_lines(LOADOUT_CHEST, WORN_PLATE)

    (found,) = matches(
        db, PLATE, [rule(1, *wear)], tags, decklist=decklist(db, plate=1)
    )

    (reason,) = found.reasons
    assert reason.lines == swap_lines(LOADOUT_CHEST, PLATE)


def test_a_loadout_holding_the_item_is_not_suggested(db: CardDatabase) -> None:
    # A general rule: the hero-rule exclusion does not mask the held check.
    tags = roles((SPARE_HEAD, "wall"), (FUTURE_HEAD, "wall"))
    worn = swap_lines(LOADOUT_HEAD, SPARE_HEAD)

    assert matches(db, SPARE_HEAD, [rule(1, *worn), rule(2, *FUTURE_TWIN)], tags) == ()


def test_spare_equipment_is_in_the_sideboard(db: CardDatabase) -> None:
    # An export without a split lists every arena card as main equipment: what
    # the saved choice leaves out is sideboard equipment all the same.
    clean = clean_decklist(db)
    spare = DeckList(
        clean.hero,
        db,
        main=clean.main,
        side_cards=clean.side_cards,
        default_loadout=clean.default_loadout + Counter([SPARE_HEAD]),
    )
    tags = roles((SPARE_HEAD, "wall"), (FUTURE_HEAD, "wall"))

    (found,) = matches(
        db,
        SPARE_HEAD,
        [rule(1, *FUTURE_TWIN)],
        tags,
        decklist=spare,
        loadout_choice=clean.default_loadout,
    )

    assert found.reasons[0].lines == swap_lines(LOADOUT_HEAD, SPARE_HEAD)


PLAIN_BRAVO = Matchup(hero=BRAVO)
FIRST_BRAVO = Matchup(hero=BRAVO, kind=PlanKind.FIRST)


def test_plans_are_matched_and_dismissed_one_by_one(db: CardDatabase) -> None:
    both = (PLAIN_BRAVO, FIRST_BRAVO)
    rules = [rule(1, *slow_swap())]
    found = matches(db, NEW, rules, ranked(), matchups=both)
    assert [m.plan for m in found] == [PLAIN_BRAVO.key, FIRST_BRAVO.key]
    (left,) = matches(
        db, NEW, rules, ranked(), dismissed=(PLAIN_BRAVO.key,), matchups=both
    )
    assert left.plan == FIRST_BRAVO.key


def test_plans_rule_off_here_and_on_elsewhere_does_not_suppress(
    db: CardDatabase,
) -> None:
    own = Rule(
        id="00000000-0000-4000-8000-000000000077",
        scope=HeroScope(hero=BRAVO),
        lines=(put(NEW),),
        priority=0,
    )
    plain = PLAIN_BRAVO.replace(disabled_rule_ids=frozenset({own.id}))
    found = matches(
        db, NEW, [rule(1, *slow_swap()), own], ranked(), matchups=(plain, FIRST_BRAVO)
    )
    assert [m.plan for m in found] == [plain.key]


def test_target_matchup_is_suggested(db: CardDatabase) -> None:
    target = CardKey("@tag:aggro")

    (found,) = matches(
        db, NEW, [rule(1, *slow_swap())], ranked(), matchups=(Matchup(hero=target),)
    )

    assert found.plan.hero == target
