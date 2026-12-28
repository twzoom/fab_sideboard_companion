"""Tests for rule suggestions from observed patterns."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch, PlanKind
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    Condition,
    HeroScope,
    Rule,
    Side,
    shared_swap_line,
)
from fab_sideboard_companion.domain.tag_formula import TagFormula
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine.suggestions import (
    MissingTag,
    RepeatedSwap,
    SharedCardTag,
    SharedOpponentTag,
    plan_swaps,
    suggest_rules,
)
from tests.factories import cut, deck_swap, put, tag_swap

if TYPE_CHECKING:
    from fab_sideboard_companion.engine.suggestions import Suggestion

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
        lines=(*deck_swap(outs=outs, ins=ins),),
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
    assert shared[0].lines == deck_swap(ins={IN: 2})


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
        lines=(*deck_swap(ins={IN: 1}),),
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
    assert shared[0].lines == tag_swap("slow", "anti-aggro", 2)
    assert shared[0].heroes == (H1, H2)


def test_combined_tag_wins_a_tie() -> None:
    """The combined tag is on both cards brought in, like ``anti-aggro``."""
    rules = [_hero_rule(h, {IN: 1, IN2: 1}, {OUT1: 2}) for h in (H1, H2)]
    # Sorts after "anti-aggro": only the tie rule can put it first.
    formula = TagFormula(op="all", parts=("anti-aggro",))
    tags = _tags(aggro=[H1, H2]).set_combined("starters", formula)

    def add_tags(on: tuple[CardKey, ...]) -> list[str]:
        card_tags = {
            key: found | ({"starters"} if key in on else set())
            for key, found in CARD_TAGS.items()
        }
        found = suggest_rules(rules, _matchups(H1, H2), tags, card_tags)
        return [s.add_tag for s in found if isinstance(s, SharedCardTag)]

    assert add_tags((IN, IN2)) == ["starters"]
    # On fewer of the cards it loses to the larger count.
    assert add_tags((IN,)) == ["anti-aggro"]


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
    assert card.lines == deck_swap(ins={IN: 2})
    swap = next(s for s in found if isinstance(s, SharedCardTag))
    assert {line.count for line in swap.lines} == {1}


def test_existing_tag_swap_suppresses_card_tag_suggestion() -> None:
    general = Rule(
        id="00000000-0000-4000-8000-999999999998",
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"aggro"})),
        lines=(*tag_swap("slow", "anti-aggro", 1),),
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
        lines=(*deck_swap(ins={IN: 1}),),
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


def test_added_and_cut_copies_net_over_rules() -> None:
    def add_cut(hero: CardKey, *deltas: tuple[CardKey, int]) -> Rule:
        return Rule(
            id=f"00000000-0000-4000-8000-{next(_ids):012d}",
            scope=HeroScope(hero=hero),
            lines=tuple(put(k, d) if d > 0 else cut(k, -d) for k, d in deltas),
            priority=0,
        )

    rules = [add_cut(h, (IN, 2), (OUT1, -1)) for h in (H1, H2)]
    # A card one rule adds and another cuts again nets to nothing.
    rules += [add_cut(h, (IN2, d)) for h in (H1, H2) for d in (1, -1)]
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


def _shared(card: CardKey, count: int, *heroes: CardKey) -> Rule:
    return Rule(
        id=f"00000000-0000-4000-8000-{next(_ids):012d}",
        scope=GENERAL,
        condition=Condition(heroes=frozenset(heroes)),
        lines=(*deck_swap(ins={card: count}),),
        priority=0,
    )


def test_shared_swap_counts_toward_patterns() -> None:
    rules = [_shared(IN, 2, H1, H2), _hero_rule(H3, {IN: 2}, {})]
    tags = _tags(arcane_heavy=[H1, H2, H3])

    found = suggest_rules(rules, _matchups(H1, H2, H3), tags, CARD_TAGS)

    (shared,) = [s for s in found if isinstance(s, SharedOpponentTag)]
    assert shared.heroes == (H1, H2, H3)
    assert shared.lines == deck_swap(ins={IN: 2})
    untagged = suggest_rules(rules, _matchups(H1, H2, H3), DeckTags(), CARD_TAGS)
    assert [s for s in untagged if isinstance(s, MissingTag)] == [
        MissingTag(IN, (H1, H2, H3))
    ]
    # The shared swap and H3's own line become one shared swap.
    (merged,) = _repeated(untagged)
    assert merged.heroes == (H1, H2, H3)


def test_shared_swap_not_read_where_off_or_overridden() -> None:
    shared = _shared(IN, 2, H1, H2, H3)
    own = _hero_rule(H2, {IN: 1}, {})  # a hero line of the card wins
    off = Matchup(hero=H3, disabled_rule_ids=frozenset({shared.id}))
    tags = _tags(arcane_heavy=[H1, H2, H3])

    found = suggest_rules(
        [shared, own], [Matchup(hero=H1), Matchup(hero=H2), off], tags, CARD_TAGS
    )

    assert not [s for s in found if isinstance(s, SharedOpponentTag)]
    swaps = plan_swaps([shared, own], [Matchup(hero=H1), Matchup(hero=H2), off])
    assert [swaps[m].ins[IN] for m in sorted(swaps)] == [2, 1, 0]


def _repeated(found: tuple[Suggestion, ...]) -> list[RepeatedSwap]:
    return [s for s in found if isinstance(s, RepeatedSwap)]


def test_repeated_swap_for_ins_and_cuts() -> None:
    rules = [_hero_rule(h, {IN: 2}, {OUT1: 1}) for h in (H1, H2, H3)]
    found = suggest_rules(rules, _matchups(H1, H2, H3, H4), DeckTags(), CARD_TAGS)
    add_two, cut_one = _repeated(found)
    assert (cut_one.card, cut_one.side, cut_one.count) == (OUT1, Side.REMOVE, 1)
    assert (add_two.card, add_two.side, add_two.count) == (IN, Side.ADD, 2)
    assert add_two.heroes == (H1, H2, H3)
    assert add_two.condition == Condition(heroes=frozenset({H1, H2, H3}))
    assert add_two.lines == deck_swap(ins={IN: 2})
    assert cut_one.lines == deck_swap(outs={OUT1: 1})
    as_rule = Rule(
        id="00000000-0000-4000-8000-000000000001",
        scope=GENERAL,
        condition=add_two.condition,
        lines=add_two.lines,
        priority=0,
    )
    assert shared_swap_line(as_rule) is not None


def test_repeated_swap_needs_three_heroes_with_the_same_count() -> None:
    two = [_hero_rule(h, {IN: 2}, {}) for h in (H1, H2)]
    assert not _repeated(suggest_rules(two, _matchups(H1, H2), DeckTags(), CARD_TAGS))
    mixed = [_hero_rule(h, {IN: n}, {}) for h, n in ((H1, 2), (H2, 2), (H3, 1))]
    found = suggest_rules(mixed, _matchups(H1, H2, H3), DeckTags(), CARD_TAGS)
    assert not _repeated(found)


def test_repeated_swap_is_not_offered_when_one_shared_swap_has_them_all() -> None:
    shared = _shared(IN, 2, H1, H2, H3)
    matchups = _matchups(H1, H2, H3, H4)
    assert not _repeated(suggest_rules([shared], matchups, DeckTags(), CARD_TAGS))
    more = [shared, _hero_rule(H4, {IN: 2}, {})]
    (found,) = _repeated(suggest_rules(more, matchups, DeckTags(), CARD_TAGS))
    assert found.heroes == (H1, H2, H3, H4)
    other_side = _shared(IN, 2, H1, H2, H3)
    flipped = other_side.replace(lines=deck_swap(outs={IN: 2}))
    rules = [flipped, *(_hero_rule(h, {IN: 2}, {}) for h in (H1, H2, H3))]
    found = _repeated(
        suggest_rules(rules, _matchups(H1, H2, H3), DeckTags(), CARD_TAGS)
    )
    assert [s.side for s in found] == [Side.ADD]


def test_repeated_swap_counts_a_hero_once_with_its_smallest_count() -> None:
    rules = [_hero_rule(h, {IN: 2}, {}) for h in (H1, H2, H3)]
    first = Matchup(hero=H3, kind=PlanKind.FIRST)
    other = _hero_rule(H3, {IN: 1}, {})
    off = Matchup(hero=H3, disabled_rule_ids=frozenset({other.id}))
    both = [*rules, other]
    found = suggest_rules(both, [*_matchups(H1, H2), off, first], DeckTags(), CARD_TAGS)
    # H3's plans: one with 2 (other rule off), one with 2 + 1 = 3 (both on).
    assert [(s.count, s.heroes) for s in _repeated(found)] == [(2, (H1, H2, H3))]


def test_repeated_swap_defers_to_the_same_tag_suggestion() -> None:
    rules = [_hero_rule(h, {IN: 2}, {OUT1: 1}) for h in (H1, H2, H3)]
    tags = _tags(arcane_heavy=[H1, H2, H3])
    found = suggest_rules(rules, _matchups(H1, H2, H3), tags, CARD_TAGS)
    assert [(s.card, s.side) for s in _repeated(found)] == [(OUT1, Side.REMOVE)]


def test_repeated_swap_stays_when_a_hero_rule_overrides_the_shared_swap() -> None:
    shared = _shared(IN, 1, H1, H2, H3)
    own = [_hero_rule(h, {IN: 2}, {}) for h in (H1, H2, H3)]
    found = suggest_rules([shared, *own], _matchups(H1, H2, H3), DeckTags(), CARD_TAGS)
    assert [(s.count, s.heroes) for s in _repeated(found)] == [(2, (H1, H2, H3))]


def test_no_missing_tag_when_a_shared_swap_covers_the_heroes() -> None:
    matchups = _matchups(H1, H2, H3, H4)

    def missing(rules: list[Rule]) -> list[tuple[CardKey, ...]]:
        found = suggest_rules(rules, matchups, DeckTags(), CARD_TAGS)
        return [s.heroes for s in found if isinstance(s, MissingTag)]

    # Any count covers them.
    assert not missing([_shared(IN, 1, H1, H2, H3)])
    # One more hero than the rule lists: offered again.
    more = [_shared(IN, 1, H1, H2, H3), _hero_rule(H4, {IN: 1}, {})]
    assert missing(more) == [(H1, H2, H3, H4)]
    # A hero rule of the card keeps the shared swap unread in it.
    own = [_shared(IN, 1, H1, H2, H3), _hero_rule(H1, {IN: 2}, {})]
    assert missing(own) == [(H1, H2, H3)]
