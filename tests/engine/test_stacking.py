"""Tests for stacking warnings."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import FlagLevel
from fab_sideboard_companion.domain.flags import fingerprint_of
from fab_sideboard_companion.domain.rules import (
    AddCut,
    ConcreteSwap,
    RulePair,
    TagSwap,
)
from fab_sideboard_companion.domain.tags import DeckTags, TagRanking
from fab_sideboard_companion.engine.stacking import (
    STACKING,
    StackingFlag,
    stacking_flags,
)
from tests.engine.test_resolve import (
    AURORA,
    FLARE,
    LIGHTNING,
    OCEAN,
    SINK,
    Setup,
    rule,
    run_traced,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.rules import Rule


def stack(
    card_db: CardDatabase,
    rules: list[Rule],
    tags: DeckTags | None = None,
    *,
    side_cards: dict[CardKey, int] | None = None,
) -> tuple[StackingFlag, ...]:
    """Resolve ``rules`` and return the stacking warnings."""
    setup = Setup(tags or DeckTags(), side_cards=side_cards or {OCEAN: 2})
    traced = run_traced(card_db, rules, setup)
    return stacking_flags(traced.applied)


def pairs(flags: tuple[StackingFlag, ...]) -> set[RulePair]:
    """Return the pairs of ``flags``."""
    return {f.pair for f in flags}


def test_stacking_warning_pair_fingerprint(card_db: CardDatabase) -> None:
    a = rule(ConcreteSwap.of({FLARE: 1}, {OCEAN: 1}), priority=0)
    b = rule(AddCut(key=FLARE, delta=-1), priority=1)
    (found,) = stack(card_db, [a, b])
    assert found.pair == RulePair.of(a.id, b.id)
    assert found.flag.level is FlagLevel.WARNING
    assert found.flag.code == STACKING
    expected = fingerprint_of(STACKING, frozenset({a.id, b.id}))
    assert found.flag.fingerprint == expected
    # Swapped priorities (other application order) keep the fingerprint.
    a2 = rule(ConcreteSwap.of({FLARE: 1}, {OCEAN: 1}), priority=1, rule_id=a.id)
    b2 = rule(AddCut(key=FLARE, delta=-1), priority=0, rule_id=b.id)
    (again,) = stack(card_db, [a2, b2])
    assert again.flag.fingerprint == expected
    # So does another shared card.
    a3 = rule(ConcreteSwap.of({LIGHTNING: 1}, {OCEAN: 1}), rule_id=a.id)
    b3 = rule(AddCut(key=LIGHTNING, delta=-1), priority=1, rule_id=b.id)
    (other,) = stack(card_db, [a3, b3])
    assert other.flag.fingerprint == expected
    assert other.flag.message != found.flag.message


def test_shared_tag_stacks(card_db: CardDatabase) -> None:
    tags = DeckTags(
        rankings=frozenset(
            {TagRanking("slow", (FLARE, LIGHTNING)), TagRanking("fast", (OCEAN, SINK))}
        )
    )
    a = rule(TagSwap(cut_tag="slow", add_tag="fast", count=1), priority=0)
    b = rule(TagSwap(cut_tag="slow", add_tag="fast", count=1), priority=1)
    flags = stack(card_db, [a, b], tags, side_cards={OCEAN: 1, SINK: 1})
    assert pairs(flags) == {RulePair.of(a.id, b.id)}
    assert "tag slow" in flags[0].flag.message


def test_tag_swap_pick_stacks_with_concrete_swap(card_db: CardDatabase) -> None:
    tags = DeckTags(
        rankings=frozenset({TagRanking("slow", (FLARE,)), TagRanking("fast", (OCEAN,))})
    )
    tag = rule(TagSwap(cut_tag="slow", add_tag="fast", count=1), priority=0)
    swap = rule(ConcreteSwap.of({FLARE: 1}, {OCEAN: 1}), priority=1)
    flags = stack(card_db, [tag, swap], tags)
    assert pairs(flags) == {RulePair.of(tag.id, swap.id)}


def test_tags_match_exactly(card_db: CardDatabase) -> None:
    tags = DeckTags(
        rankings=frozenset(
            {
                TagRanking("slow", (FLARE,)),
                TagRanking("Slow", (LIGHTNING,)),
                TagRanking("fast", (OCEAN,)),
                TagRanking("Fast", (SINK,)),
            }
        )
    )
    a = rule(TagSwap(cut_tag="slow", add_tag="fast", count=1), priority=0)
    b = rule(TagSwap(cut_tag="Slow", add_tag="Fast", count=1), priority=1)
    flags = stack(card_db, [a, b], tags, side_cards={OCEAN: 1, SINK: 1})
    assert flags == ()


def test_cut_of_an_already_removed_card_still_stacks(card_db: CardDatabase) -> None:
    first = rule(AddCut(key=FLARE, delta=-2), priority=0)
    second = rule(AddCut(key=FLARE, delta=-1), priority=1)
    flags = stack(card_db, [first, second])
    assert pairs(flags) == {RulePair.of(first.id, second.id)}


def test_no_shared_item_no_flag(card_db: CardDatabase) -> None:
    a = rule(AddCut(key=FLARE, delta=-1))
    b = rule(AddCut(key=LIGHTNING, delta=-1))
    assert stack(card_db, [a, b]) == ()


def test_skipped_rule_does_not_stack(card_db: CardDatabase) -> None:
    hero = rule(AddCut(key=FLARE, delta=-1), hero=AURORA)
    skipped = rule(AddCut(key=FLARE, delta=-1))
    assert stack(card_db, [hero, skipped]) == ()


def test_three_rules_make_three_pairs(card_db: CardDatabase) -> None:
    rules = [rule(AddCut(key=FLARE, delta=-1), priority=i) for i in range(3)]
    flags = stack(card_db, rules)
    assert len(flags) == 3
    assert pairs(flags) == {
        RulePair.of(rules[0].id, rules[1].id),
        RulePair.of(rules[0].id, rules[2].id),
        RulePair.of(rules[1].id, rules[2].id),
    }
    assert len({f.flag.fingerprint for f in flags}) == 3


def test_message_names_rules(card_db: CardDatabase) -> None:
    named = rule(AddCut(key=FLARE, delta=-1), name="Cut flares", priority=0)
    unnamed = rule(AddCut(key=FLARE, delta=-1), priority=1)
    (found,) = stack(card_db, [named, unnamed])
    assert "Cut flares" in found.flag.message
    assert "-1 Aether Flare (red)" in found.flag.message
    assert found.flag.subject == "Cut flares"
