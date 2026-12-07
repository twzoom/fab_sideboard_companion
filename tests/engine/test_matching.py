"""Tests for rule matching, rule labels and the protected set."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import EquipZone, Pitch
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    AddCut,
    ConcreteSwap,
    Condition,
    HandsChange,
    HeroScope,
    ModularChange,
    Rule,
    TagSwap,
    ZoneChange,
)
from fab_sideboard_companion.domain.tags import DeckTags, TagRanking
from fab_sideboard_companion.engine.matching import (
    ProtectedSet,
    applicable_rules,
    applies,
    protected_set,
    rule_label,
)
from tests.factories import make_card

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card
    from fab_sideboard_companion.domain.rules import Action

A = CardKey("A", Pitch.RED)
B = CardKey("B", Pitch.BLUE)
C = CardKey("C", Pitch.RED)
D = CardKey("D", Pitch.YELLOW)
E = CardKey("E", Pitch.RED)
PLATING = CardKey("Adaptive Plating", Pitch.WHITE)
HERO = CardKey("Hero", Pitch.WHITE)
OTHER = CardKey("Other", Pitch.WHITE)
AURORA = CardKey("Aurora, Shooting Star", Pitch.WHITE)

_ids = iter(range(1, 1000))


def _rule(
    *actions: Action,
    hero: CardKey | None = None,
    condition: Condition | None = None,
    name: str | None = None,
    priority: int = 0,
    rule_id: str | None = None,
) -> Rule:
    n = next(_ids)
    return Rule(
        id=rule_id or f"00000000-0000-4000-8000-{n:012d}",
        name=name,
        scope=GENERAL if hero is None else HeroScope(hero=hero),
        condition=(condition or _tags("x")) if hero is None else None,
        actions=actions or (AddCut(key=A, delta=-1),),
        priority=priority,
    )


def _tags(*names: str) -> Condition:
    return Condition(opponent_tags=frozenset(names))


def _supers(*names: str) -> Condition:
    return Condition(classes_talents=frozenset(names))


def test_tag_class_and_combined_conditions() -> None:
    wizard = make_card("Hero", Pitch.WHITE, classes=frozenset({"wizard"}))
    icy = make_card("Hero", Pitch.WHITE, talents=frozenset({"ice"}))
    plain = make_card("Hero", Pitch.WHITE)
    aggro = frozenset({"aggro"})
    no_tags: frozenset[str] = frozenset()

    def check(condition: Condition, tags: frozenset[str], card: Card) -> bool:
        return applies(_rule(condition=condition), HERO, tags, card)

    assert check(_tags("aggro"), aggro, plain)
    assert not check(_tags("aggro"), no_tags, wizard)

    assert check(_supers("wizard"), no_tags, wizard)
    assert not check(_supers("wizard"), aggro, plain)

    assert check(_supers("ice"), no_tags, icy)
    assert not check(_supers("ice"), no_tags, wizard)

    both = Condition(
        opponent_tags=frozenset({"aggro"}), classes_talents=frozenset({"ice"})
    )
    assert check(both, aggro, plain)  # the tag suffices
    assert check(both, no_tags, icy)  # the talent suffices
    assert not check(both, no_tags, wizard)

    # An Essence-only match: no lightning class or talent of its own.
    essence = make_card("Hero", Pitch.WHITE, essence=frozenset({"lightning"}))
    assert check(_supers("lightning"), no_tags, essence)
    assert not check(_supers("lightning"), no_tags, plain)

    # Hero scope: true for its own hero only.
    mine = _rule(hero=HERO)
    assert applies(mine, HERO, no_tags, plain)
    assert not applies(mine, OTHER, no_tags, plain)


def test_essence_match_on_sample_hero(card_db: CardDatabase) -> None:
    aurora = card_db.get(AURORA)
    assert "lightning" not in aurora.classes | aurora.talents
    rule = _rule(condition=_supers("lightning"))
    assert applies(rule, AURORA, frozenset(), aurora)


def test_applicable_rules(card_db: CardDatabase) -> None:
    tags = DeckTags().add_opponent_tag(AURORA, "aggro")
    late = _rule(condition=_tags("aggro"), priority=5)
    tie_b = _rule(
        condition=_tags("aggro"), rule_id="00000000-0000-4000-8000-0000000000bb"
    )
    tie_a = _rule(
        condition=_tags("aggro"), rule_id="00000000-0000-4000-8000-0000000000aa"
    )
    disabled = _rule(condition=_tags("aggro"))
    no_match = _rule(condition=_tags("slow"))
    hero_late = _rule(hero=AURORA, priority=2)
    hero_first = _rule(hero=AURORA, priority=-1)
    hero_off = _rule(hero=AURORA)
    elsewhere = _rule(hero=OTHER)
    rules = [
        late,
        tie_b,
        hero_late,
        no_match,
        tie_a,
        disabled,
        hero_off,
        elsewhere,
        hero_first,
    ]
    matchup = Matchup(
        hero=AURORA, disabled_rule_ids=frozenset({disabled.id, hero_off.id})
    )
    general, hero = applicable_rules(rules, matchup, tags, card_db)
    assert general == [tie_a, tie_b, late]
    assert hero == [hero_first, hero_late]


def test_rule_label() -> None:
    ball = CardKey("Ball Lightning", Pitch.RED)
    drop = CardKey("A Drop in the Ocean", Pitch.BLUE)
    swap = ConcreteSwap.of({ball: 2}, {drop: 2})
    tag = TagSwap(cut_tag="slow", add_tag="anti-aggro", count=2)
    conc = TagSwap(cut_tag="slow", add_tag="fast", count=1, concentrate=True)
    items: dict[str, Action] = {
        "-2 Ball Lightning (red), +2 A Drop in the Ocean (blue)": swap,
        "-2 tagged slow, +2 tagged anti-aggro": tag,
        "-1 tagged slow (concentrate), +1 tagged fast": conc,
        "-2 tagged go again (conditional), +2 tagged red": TagSwap(
            cut_tag="kw-conditional:go-again", add_tag="pitch:1", count=2
        ),
        "+1 A (red)": AddCut(key=A, delta=1),
        "-3 Ball Lightning (red)": AddCut(key=ball, delta=-3),
        "head: Plating": ZoneChange(zone=EquipZone.HEAD, item=CardKey("Plating")),
        "head: empty": ZoneChange(zone=EquipZone.HEAD, item=None),
        "hands: Y": HandsChange(items=(CardKey("Y"),)),
        "hands: empty": HandsChange(items=()),
        "wear 1 Adaptive Plating": ModularChange(item=PLATING, wear=True, count=1),
        "remove 2 Adaptive Plating": ModularChange(item=PLATING, wear=False, count=2),
    }
    for text, action in items.items():
        rule = _rule(action)
        assert rule_label(rule) == text
        assert rule_label(rule) == text  # stable across calls
    both = _rule(swap, tag)
    assert rule_label(both) == (
        "-2 Ball Lightning (red), +2 A Drop in the Ocean (blue); "
        "-2 tagged slow, +2 tagged anti-aggro"
    )
    assert rule_label(_rule(swap, name="Arcane plan")) == "Arcane plan"
    clash = _rule(TagSwap(cut_tag="red", add_tag="pitch:1", count=2))
    assert rule_label(clash) == "-2 tagged red, +2 tagged red"
    assert rule_label(clash, {"red"}) == "-2 tagged red, +2 tagged red (pitch:1)"


def test_protection_sides() -> None:
    tags = DeckTags(
        core=frozenset({E}),
        rankings=frozenset(
            {TagRanking("slow", (A, B)), TagRanking("anti-aggro", (C, D))}
        ),
    )
    assert protected_set([], tags) == ProtectedSet(cuts=frozenset({E}))

    tag_rule = _rule(TagSwap(cut_tag="slow", add_tag="anti-aggro", count=1), hero=HERO)
    result = protected_set([tag_rule], tags)
    assert result.cuts == {E, A, B}
    assert result.adds == {C, D}
    assert result.modular == frozenset()
    assert not result.hands

    ours = CardKey("Ours", Pitch.RED)
    theirs = CardKey("Theirs", Pitch.RED)
    solo = CardKey("Solo", Pitch.BLUE)
    loadout = _rule(
        ConcreteSwap.of({ours: 1}, {theirs: 1}),
        AddCut(key=solo, delta=-1),
        ZoneChange(zone=EquipZone.CHEST, item=None),
        ZoneChange(zone=EquipZone.LEGS, item=CardKey("Boots")),
        HandsChange(items=()),
        ModularChange(item=PLATING, wear=True, count=1),
        hero=HERO,
    )
    result = protected_set([loadout], tags)
    assert result.cuts == {E, ours, theirs, solo}
    assert result.adds == {ours, theirs, solo}
    assert result.zones == {EquipZone.CHEST, EquipZone.LEGS}
    assert result.hands
    assert result.modular == {PLATING}


def test_target_rules(card_db: CardDatabase) -> None:
    aggro = CardKey("@tag:aggro")
    wizard = CardKey("@class:wizard")
    by_tag = _rule(condition=_tags("aggro", "other"))
    other_tag = _rule(condition=_tags("slow"))
    by_class = _rule(condition=_supers("wizard"))
    own = _rule(hero=aggro)
    heroes_rule = _rule(hero=HERO)
    rules = (by_tag, other_tag, by_class, own, heroes_rule)
    # A hero tagged like the target doesn't widen what applies.
    tags = DeckTags().add_opponent_tag(HERO, "aggro")

    def found(key: CardKey) -> tuple[list[Rule], list[Rule]]:
        return applicable_rules(rules, Matchup(hero=key), tags, card_db)

    assert found(aggro) == ([by_tag], [own])
    assert found(wizard) == ([by_class], [])
