"""Tests for rule suggestions from observed patterns (#37)."""

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch, PlanKind
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    AddCut,
    ConcreteSwap,
    Condition,
    HeroScope,
    Rule,
    TagSwap,
)
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine.suggestions import (
    MissingTag,
    SharedCardTag,
    SharedOpponentTag,
    suggest_rules,
)

H1, H2, H3, H4 = (CardKey(f"Hero {n}") for n in "1234")
IN = CardKey("In Card", Pitch.RED)
IN2 = CardKey("In Two", Pitch.RED)
OUT1 = CardKey("Out One", Pitch.RED)
OUT2 = CardKey("Out Two", Pitch.BLUE)
OUT3 = CardKey("Out Three", Pitch.YELLOW)
CARD_TAGS = {
    IN: frozenset({"anti-aggro"}),
    IN2: frozenset({"anti-aggro"}),
    OUT1: frozenset({"slow"}),
    OUT2: frozenset({"slow"}),
    OUT3: frozenset({"slow", "core"}),
}
_ids = iter(range(1, 1000))


def _hero_rule(
    hero: CardKey, ins: dict[CardKey, int], outs: dict[CardKey, int]
) -> Rule:
    return Rule(
        id=f"00000000-0000-4000-8000-{next(_ids):012d}",
        scope=HeroScope(hero=hero),
        actions=(ConcreteSwap.of(outs=outs, ins=ins),),
        priority=0,
    )


def _tags(**by_tag: list[CardKey]) -> DeckTags:
    tags = DeckTags()
    for tag, heroes in by_tag.items():
        for hero in heroes:
            tags = tags.add_opponent_tag(hero, tag.replace("_", "-"))
    return tags


def _matchups(*heroes: CardKey) -> list[Matchup]:
    return [Matchup(hero=h) for h in heroes]


def test_arcane_heavy_pattern() -> None:
    rules = [_hero_rule(h, {IN: 2}, {OUT1: 1}) for h in (H1, H2, H3)]
    tags = _tags(arcane_heavy=[H1, H2, H3])
    found = suggest_rules(rules, _matchups(H1, H2, H3, H4), tags, CARD_TAGS)
    shared = [s for s in found if isinstance(s, SharedOpponentTag)]
    assert len(shared) == 1
    assert shared[0].tag == "arcane-heavy"
    assert shared[0].card == IN
    assert shared[0].heroes == (H1, H2, H3)
    assert shared[0].condition == Condition(opponent_tags=frozenset({"arcane-heavy"}))
    assert shared[0].action == ConcreteSwap.of(ins={IN: 2})


def test_partial_pattern_gives_no_suggestion() -> None:
    rules = [_hero_rule(h, {IN: 1}, {}) for h in (H1, H2)]
    tags = _tags(arcane_heavy=[H1, H2, H3])
    found = suggest_rules(rules, _matchups(H1, H2, H3), tags, CARD_TAGS)
    assert not [s for s in found if isinstance(s, SharedOpponentTag)]


def test_existing_general_rule_suppresses_suggestion() -> None:
    general = Rule(
        id="00000000-0000-4000-8000-999999999999",
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"arcane-heavy"})),
        actions=(ConcreteSwap.of(ins={IN: 1}),),
        priority=0,
    )
    rules = [general, *(_hero_rule(h, {IN: 1}, {}) for h in (H1, H2))]
    found = suggest_rules(
        rules, _matchups(H1, H2), _tags(arcane_heavy=[H1, H2]), CARD_TAGS
    )
    assert not found


def test_slow_cuts_pattern() -> None:
    rules = [
        _hero_rule(H1, {IN: 2}, {OUT1: 1, OUT2: 1}),
        _hero_rule(H2, {IN2: 3}, {OUT1: 2, OUT3: 1}),
    ]
    tags = _tags(aggro=[H1, H2])
    found = suggest_rules(rules, _matchups(H1, H2), tags, CARD_TAGS)
    shared = [s for s in found if isinstance(s, SharedCardTag)]
    assert [(s.cut_tag, s.add_tag) for s in shared] == [("slow", "anti-aggro")]
    assert shared[0].action == TagSwap(cut_tag="slow", add_tag="anti-aggro", count=2)
    assert shared[0].heroes == (H1, H2)


def test_core_tag_is_never_a_cut_tag() -> None:
    rules = [_hero_rule(h, {IN: 1}, {OUT3: 1}) for h in (H1, H2)]
    found = suggest_rules(rules, _matchups(H1, H2), _tags(aggro=[H1, H2]), CARD_TAGS)
    assert all(
        not (isinstance(s, SharedCardTag) and s.cut_tag == "core") for s in found
    )


def test_missing_tag_suggestion() -> None:
    rules = [_hero_rule(h, {IN: 1}, {}) for h in (H1, H2, H3)]
    tags = _tags(aggro=[H1, H2], slow=[H3])
    found = suggest_rules(rules, _matchups(H1, H2, H3), tags, CARD_TAGS)
    assert [s for s in found if isinstance(s, MissingTag)] == [
        MissingTag(card=IN, heroes=(H1, H2, H3))
    ]


def test_missing_tag_needs_three_heroes_and_no_common_tag() -> None:
    two = [_hero_rule(h, {IN: 1}, {}) for h in (H1, H2)]
    assert not suggest_rules(two, _matchups(H1, H2), DeckTags(), CARD_TAGS)
    three = [_hero_rule(h, {IN: 1}, {}) for h in (H1, H2, H3)]
    tags = _tags(aggro=[H1, H2, H3])
    found = suggest_rules(three, _matchups(H1, H2, H3), tags, CARD_TAGS)
    assert not [s for s in found if isinstance(s, MissingTag)]


def test_disabled_and_archived_swaps_are_ignored() -> None:
    rules = [_hero_rule(h, {IN: 1}, {}) for h in (H1, H2)]
    tags = _tags(aggro=[H1, H2])
    off = [
        Matchup(hero=H1, disabled_rule_ids=frozenset({rules[0].id})),
        Matchup(hero=H2),
    ]
    assert not suggest_rules(rules, off, tags, CARD_TAGS)
    archived = [Matchup(hero=H1, archived=True), Matchup(hero=H2)]
    assert not suggest_rules(rules, archived, tags, CARD_TAGS)


def test_empty_deck() -> None:
    assert suggest_rules([], [], DeckTags(), {}) == ()


def test_tagged_hero_without_matchup_is_not_counted() -> None:
    rules = [_hero_rule(h, {IN: 1}, {}) for h in (H1, H2)]
    tags = _tags(arcane_heavy=[H1, H2, H3])
    found = suggest_rules(rules, _matchups(H1, H2), tags, CARD_TAGS)
    assert [s.tag for s in found if isinstance(s, SharedOpponentTag)] == [
        "arcane-heavy"
    ]


def test_card_tag_pattern_needs_a_shared_add_tag() -> None:
    plain = {IN: frozenset({"a"}), IN2: frozenset({"b"}), OUT1: frozenset({"slow"})}
    rules = [_hero_rule(H1, {IN: 1}, {OUT1: 1}), _hero_rule(H2, {IN2: 1}, {OUT1: 1})]
    found = suggest_rules(rules, _matchups(H1, H2), _tags(aggro=[H1, H2]), plain)
    assert not [s for s in found if isinstance(s, SharedCardTag)]


def test_counts_are_the_smallest_across_heroes_and_summed_per_hero() -> None:
    rules = [
        _hero_rule(H1, {IN: 1}, {OUT1: 1}),
        _hero_rule(H1, {IN: 2}, {OUT2: 2}),
        _hero_rule(H2, {IN: 2}, {OUT1: 1}),
    ]
    found = suggest_rules(rules, _matchups(H1, H2), _tags(aggro=[H1, H2]), CARD_TAGS)
    card = next(s for s in found if isinstance(s, SharedOpponentTag))
    assert card.action == ConcreteSwap.of(ins={IN: 2})
    swap = next(s for s in found if isinstance(s, SharedCardTag))
    assert swap.action.count == 1


def test_existing_tag_swap_suppresses_card_tag_suggestion() -> None:
    general = Rule(
        id="00000000-0000-4000-8000-999999999998",
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"aggro"})),
        actions=(TagSwap(cut_tag="slow", add_tag="anti-aggro", count=1),),
        priority=0,
    )
    rules = [general, *(_hero_rule(h, {IN: 1}, {OUT1: 1}) for h in (H1, H2))]
    found = suggest_rules(rules, _matchups(H1, H2), _tags(aggro=[H1, H2]), CARD_TAGS)
    assert not [s for s in found if isinstance(s, SharedCardTag)]


def test_other_tags_general_rule_does_not_suppress() -> None:
    general = Rule(
        id="00000000-0000-4000-8000-999999999997",
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"slow"})),
        actions=(ConcreteSwap.of(ins={IN: 1}),),
        priority=0,
    )
    rules = [general, *(_hero_rule(h, {IN: 1}, {}) for h in (H1, H2))]
    found = suggest_rules(rules, _matchups(H1, H2), _tags(aggro=[H1, H2]), CARD_TAGS)
    assert [s.tag for s in found if isinstance(s, SharedOpponentTag)] == ["aggro"]


def test_result_order_is_fixed() -> None:
    rules = [_hero_rule(h, {IN: 1, IN2: 1}, {OUT1: 1}) for h in (H1, H2)]
    found = suggest_rules(rules, _matchups(H1, H2), _tags(aggro=[H1, H2]), CARD_TAGS)
    kinds = [type(s) for s in found]
    assert kinds == [SharedOpponentTag, SharedOpponentTag, SharedCardTag]
    assert [s.card for s in found if isinstance(s, SharedOpponentTag)] == [IN, IN2]


def test_add_cut_counts_as_swap() -> None:
    def add_cut(hero: CardKey, *deltas: tuple[CardKey, int]) -> Rule:
        return Rule(
            id=f"00000000-0000-4000-8000-{next(_ids):012d}",
            scope=HeroScope(hero=hero),
            actions=tuple(AddCut(key=k, delta=d) for k, d in deltas),
            priority=0,
        )

    rules = [add_cut(h, (IN, 2), (OUT1, -1)) for h in (H1, H2)]
    # A card added and cut again nets to nothing.
    rules += [add_cut(h, (IN2, 1), (IN2, -1)) for h in (H1, H2)]
    tags = _tags(arcane_heavy=[H1, H2])
    found = suggest_rules(rules, _matchups(H1, H2), tags, CARD_TAGS)
    assert [s.card for s in found if isinstance(s, SharedOpponentTag)] == [IN]
    assert [s.cut_tag for s in found if isinstance(s, SharedCardTag)] == ["slow"]


def test_plans_count_hero_once() -> None:
    rules = [_hero_rule(h, {IN: 2}, {OUT1: 1}) for h in (H1, H2, H3)]
    tags = _tags(arcane_heavy=[H1, H2, H3])
    first = Matchup(hero=H1, kind=PlanKind.FIRST)
    one = suggest_rules(rules, [*_matchups(H1), first], tags, CARD_TAGS)
    assert not [s for s in one if isinstance(s, SharedOpponentTag)]
    found = suggest_rules(rules, [*_matchups(H1, H2, H3), first], tags, CARD_TAGS)
    (shared,) = (s for s in found if isinstance(s, SharedOpponentTag))
    assert shared.heroes == (H1, H2, H3)


def test_card_tag_within_one_plan() -> None:
    cut = _hero_rule(H1, {}, {OUT1: 1})
    add = _hero_rule(H1, {IN: 1}, {})
    others = [_hero_rule(h, {IN: 1}, {OUT1: 1}) for h in (H2, H3)]
    tags = _tags(aggro=[H1, H2, H3])
    split = [
        Matchup(hero=H1, disabled_rule_ids=frozenset({add.id})),
        Matchup(hero=H1, kind=PlanKind.FIRST, disabled_rule_ids=frozenset({cut.id})),
        *_matchups(H2, H3),
    ]
    rules = [cut, add, *others]
    found = suggest_rules(rules, split, tags, CARD_TAGS)
    assert not [s for s in found if isinstance(s, SharedCardTag)]
    whole = suggest_rules(rules, _matchups(H1, H2, H3), tags, CARD_TAGS)
    assert [s.heroes for s in whole if isinstance(s, SharedCardTag)] == [(H1, H2, H3)]


def test_target_matchups_are_no_part_of_a_pattern() -> None:
    target = CardKey("@tag:arcane-heavy")
    rules = [_hero_rule(h, {IN: 2}, {OUT1: 1}) for h in (H1, H2, target)]
    tags = _tags(arcane_heavy=[H1, H2, H3])
    found = suggest_rules(rules, _matchups(H1, H2, H3, target), tags, CARD_TAGS)
    assert not [s for s in found if isinstance(s, SharedOpponentTag)]
