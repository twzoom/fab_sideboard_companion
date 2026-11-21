"""Tests for the resolution pass."""

from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import EquipZone, FlagLevel, Pitch
from fab_sideboard_companion.domain.flags import fingerprint_of
from fab_sideboard_companion.domain.loadout import Loadout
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
from fab_sideboard_companion.engine.config import Configuration
from fab_sideboard_companion.engine.resolve import (
    CORE_CUT_SKIPPED,
    PROTECTED_SKIP,
    ResolveInputs,
    TracedResolution,
    resolve,
    resolve_phases,
    resolve_traced,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.rules import Action

HERO = CardKey("Dorinthea Ironsong")
AURORA = CardKey("Aurora, Shooting Star")
LIGHTNING = CardKey("Ball Lightning", Pitch.RED)
FLARE = CardKey("Aether Flare", Pitch.RED)
OCEAN = CardKey("A Drop in the Ocean", Pitch.BLUE)
HEAD = CardKey("Teklo Base Head")
CHEST = CardKey("Alluvion Constellas")
ARMS = CardKey("Aether Bindings of the Third Age")
PLATING = CardKey("Adaptive Plating")
LANTERN = CardKey("Arcane Lantern")
SINK = CardKey("Sink Below", Pitch.RED)
AGGRO = Condition(opponent_tags=frozenset({"aggro"}))
SLOW = Condition(opponent_tags=frozenset({"slow"}))

_ids = iter(range(1, 10_000))


def rule(
    *actions: Action,
    hero: CardKey | None = None,
    priority: int = 0,
    name: str | None = None,
    condition: Condition = AGGRO,
    rule_id: str | None = None,
) -> Rule:
    """Build a rule: general with ``condition``, or scoped to ``hero``."""
    n = next(_ids)
    return Rule(
        id=rule_id or f"00000000-0000-4000-8000-{n:012d}",
        name=name,
        scope=GENERAL if hero is None else HeroScope(hero=hero),
        condition=condition if hero is None else None,
        actions=actions,
        priority=priority,
    )


@dataclass(frozen=True)
class Setup:
    """Optional parts of the sample resolution (see ``run_traced``)."""

    tags: DeckTags = field(default_factory=DeckTags)
    loadout: Loadout = field(default_factory=Loadout)
    matchup: Matchup = field(default_factory=lambda: Matchup(hero=AURORA))
    side_cards: dict[CardKey, int] = field(default_factory=lambda: {OCEAN: 2})


def run_traced(
    card_db: CardDatabase, rules: list[Rule], setup: Setup | None = None
) -> TracedResolution:
    """Resolve ``rules`` against the sample deck with the applied-rule records."""
    setup = setup or Setup()
    decklist = DeckList(
        HERO,
        card_db,
        main={LIGHTNING: 3, FLARE: 2},
        side_cards=setup.side_cards,
        default_loadout={HEAD: 1, CHEST: 1, ARMS: 1, PLATING: 1, LANTERN: 1},
    )
    tags = setup.tags.add_opponent_tag(AURORA, "aggro")
    start = Configuration(decklist.main, setup.loadout)
    inputs = ResolveInputs(decklist, card_db, tags, tuple(rules), setup.matchup)
    return resolve_traced(start, inputs)


def run(
    card_db: CardDatabase,
    rules: list[Rule],
    *,
    tags: DeckTags | None = None,
    loadout: Loadout | None = None,
    disabled: frozenset[str] = frozenset(),
) -> tuple[Configuration, Configuration]:
    """Resolve ``rules`` against the sample deck; return the two phases."""
    setup = Setup(
        tags or DeckTags(),
        loadout or Loadout(),
        Matchup(hero=AURORA, disabled_rule_ids=disabled),
    )
    traced = run_traced(card_db, rules, setup)
    return traced.after_general, traced.config


def codes(config: Configuration) -> list[str]:
    """Return the flag codes of ``config``."""
    return sorted(flag.code for flag in config.flags)


def test_resolution_order(card_db: CardDatabase) -> None:
    out = ConcreteSwap.of({FLARE: 2}, {OCEAN: 2})
    back = ConcreteSwap.of({OCEAN: 1}, {FLARE: 1})  # needs the first swap's oceans
    both = Counter({LIGHTNING: 3, FLARE: 1, OCEAN: 1})
    # Lower priority first.
    _, final = run(card_db, [rule(back, priority=1), rule(out, priority=0)])
    assert final.match_deck == both
    assert not final.flags
    # The other way round, the second swap has nothing to cut.
    _, wrong = run(card_db, [rule(out, priority=1), rule(back, priority=0)])
    assert wrong.flags.errors
    # Ties by id.
    low = "00000000-0000-4000-8000-0000000000aa"
    high = "00000000-0000-4000-8000-0000000000bb"
    _, tie = run(card_db, [rule(back, rule_id=high), rule(out, rule_id=low)])
    assert tie.match_deck == both
    assert not tie.flags
    # Hero rules order by priority too.
    h_out = rule(out, hero=AURORA, priority=0)
    h_back = rule(back, hero=AURORA, priority=1)
    _, hero_final = run(card_db, [h_back, h_out])
    assert hero_final.match_deck == both
    assert not hero_final.flags
    # General rules run before hero rules whatever the priorities: the
    # general phase has only the general rule's effect.
    general = rule(AddCut(key=FLARE, delta=-1), priority=5)
    hero = rule(AddCut(key=OCEAN, delta=1), hero=AURORA, priority=-5)
    after_general, final = run(card_db, [hero, general])
    assert after_general.match_deck == Counter({LIGHTNING: 3, FLARE: 1})
    assert final.match_deck == both


def test_general_skip_info_flag(card_db: CardDatabase) -> None:
    hero = rule(AddCut(key=FLARE, delta=-1), hero=AURORA)
    named = rule(ConcreteSwap.of({FLARE: 1}, {OCEAN: 1}), name="Anti flare")
    unnamed = rule(AddCut(key=FLARE, delta=-2))
    _, final = run(card_db, [hero, named, unnamed])
    assert final.match_deck == Counter({LIGHTNING: 3, FLARE: 1})  # only the hero cut
    flags = sorted(final.flags, key=lambda f: f.subject)
    assert [f.level for f in flags] == [FlagLevel.INFO, FlagLevel.INFO]
    assert {f.code for f in flags} == {PROTECTED_SKIP}
    assert [f.subject for f in flags] == ["-2 Aether Flare (red)", "Anti flare"]
    assert "Anti flare skipped" in flags[1].message
    assert "Aether Flare (red)" in flags[1].message
    assert "-2 Aether Flare (red) skipped" in flags[0].message
    # One skipped action leaves the rule's other actions running.
    mixed = rule(
        AddCut(key=FLARE, delta=-1), AddCut(key=LIGHTNING, delta=-1), name="Mixed"
    )
    _, final = run(card_db, [hero, mixed])
    assert final.match_deck == Counter({LIGHTNING: 2, FLARE: 1})
    assert codes(final) == [PROTECTED_SKIP]
    # Protected adds: a general add of a card a hero rule names is skipped.
    hero_add = rule(AddCut(key=OCEAN, delta=1), hero=AURORA)
    general_add = rule(AddCut(key=OCEAN, delta=1))
    _, final = run(card_db, [hero_add, general_add])
    assert final.match_deck[OCEAN] == 1
    assert codes(final) == [PROTECTED_SKIP]


def test_general_tag_swap_skips_silently(card_db: CardDatabase) -> None:
    tags = DeckTags(
        rankings=frozenset(
            {TagRanking("slow", (FLARE, LIGHTNING)), TagRanking("fast", (OCEAN,))}
        )
    )
    hero = rule(AddCut(key=FLARE, delta=-1), hero=AURORA)
    swap = rule(TagSwap(cut_tag="slow", add_tag="fast", count=1))
    _, final = run(card_db, [hero, swap], tags=tags)
    # The hero cut takes one flare; the swap leaves the protected flare alone.
    assert final.match_deck == Counter({LIGHTNING: 2, FLARE: 1, OCEAN: 1})
    assert not final.flags


def test_general_loadout_skips(card_db: CardDatabase) -> None:
    loadout = Loadout(head=HEAD, chest=CHEST, hands=(LANTERN,))
    hero = rule(
        ZoneChange(zone=EquipZone.HEAD, item=HEAD),
        HandsChange(items=(LANTERN,)),
        hero=AURORA,
    )
    general = rule(
        ZoneChange(zone=EquipZone.HEAD, item=None),
        HandsChange(items=()),
        ZoneChange(zone=EquipZone.CHEST, item=None),
    )
    _, final = run(card_db, [hero, general], loadout=loadout)
    assert final.loadout == Loadout(head=HEAD, hands=(LANTERN,))
    assert codes(final) == [PROTECTED_SKIP, PROTECTED_SKIP]

    # A hero-protected modular item does not protect the zone it sits in.
    worn = Loadout(chest=CHEST, arms=ARMS, modular=(PLATING,))
    hero = rule(ModularChange(item=PLATING, wear=True, count=1), hero=AURORA)
    fill = rule(ZoneChange(zone=EquipZone.HEAD, item=HEAD))
    _, final = run(card_db, [hero, fill], loadout=worn)
    assert final.loadout.head == HEAD
    assert final.loadout.modular == (PLATING,)
    assert not final.flags
    # A general change of the modular item itself is skipped.
    remove = rule(ModularChange(item=PLATING, wear=False, count=1))
    _, final = run(card_db, [hero, remove], loadout=worn)
    assert final.loadout.modular == (PLATING,)
    assert codes(final) == [PROTECTED_SKIP]


def test_core_cut_warning(card_db: CardDatabase) -> None:
    tags = DeckTags(core=frozenset({FLARE, OCEAN}))
    cut = rule(AddCut(key=FLARE, delta=-1), hero=AURORA)
    _, final = run(card_db, [cut], tags=tags)
    assert final.match_deck == Counter({LIGHTNING: 3, FLARE: 2})
    (flag,) = final.flags
    assert flag.level is FlagLevel.WARNING
    assert flag.code == CORE_CUT_SKIPPED
    assert "Aether Flare (red)" in flag.message

    # The whole swap is skipped, its adds too.
    swap = rule(ConcreteSwap.of({FLARE: 1}, {OCEAN: 1}), hero=AURORA)
    _, final = run(card_db, [swap], tags=tags)
    assert final.match_deck == Counter({LIGHTNING: 3, FLARE: 2})
    assert codes(final) == [CORE_CUT_SKIPPED]

    # Adding a core card is allowed.
    add = rule(AddCut(key=OCEAN, delta=1), hero=AURORA)
    _, final = run(card_db, [add], tags=tags)
    assert final.match_deck[OCEAN] == 1
    assert not final.flags

    # A general cut of a core card is an Info skip.
    general = rule(AddCut(key=FLARE, delta=-1))
    _, final = run(card_db, [general], tags=tags)
    assert final.match_deck[FLARE] == 2
    (flag,) = final.flags
    assert flag.level is FlagLevel.INFO
    assert flag.code == PROTECTED_SKIP


def test_disabled_rule_ignored(card_db: CardDatabase) -> None:
    hero = rule(AddCut(key=FLARE, delta=-1), hero=AURORA)
    general = rule(AddCut(key=LIGHTNING, delta=-1))
    cut_flare = rule(AddCut(key=FLARE, delta=-2))
    # A disabled general rule does nothing.
    _, final = run(card_db, [general], disabled=frozenset({general.id}))
    assert final.match_deck == Counter({LIGHTNING: 3, FLARE: 2})
    # A disabled hero rule does nothing and protects nothing.
    _, final = run(card_db, [hero, cut_flare], disabled=frozenset({hero.id}))
    assert final.match_deck == Counter({LIGHTNING: 3})
    assert not final.flags


def test_unmatched_general_rule_not_applied(card_db: CardDatabase) -> None:
    other = rule(AddCut(key=FLARE, delta=-1), condition=SLOW)
    elsewhere = rule(AddCut(key=FLARE, delta=-1), hero=CardKey("Kano"))
    _, final = run(card_db, [other, elsewhere])
    assert final.match_deck == Counter({LIGHTNING: 3, FLARE: 2})
    assert not final.flags


def test_deterministic(card_db: CardDatabase) -> None:
    tags = DeckTags(core=frozenset({LIGHTNING}))
    rules = [
        rule(AddCut(key=FLARE, delta=-1), priority=2),
        rule(AddCut(key=LIGHTNING, delta=-1), priority=1, name="Core cut"),
        rule(ConcreteSwap.of({FLARE: 1}, {OCEAN: 1})),
        rule(AddCut(key=OCEAN, delta=1), hero=AURORA, priority=3),
        rule(AddCut(key=FLARE, delta=-1), hero=AURORA, priority=-1),
        rule(AddCut(key=LIGHTNING, delta=-1), hero=AURORA),
    ]
    _, expected = run(card_db, rules, tags=tags)
    assert expected.flags
    orders = [rules[::-1], *(rules[i:] + rules[:i] for i in range(len(rules)))]
    for shuffled in orders:
        _, again = run(card_db, shuffled, tags=tags)
        assert again == expected


def test_resolve_returns_the_final_phase(card_db: CardDatabase) -> None:
    decklist = DeckList(HERO, card_db, main={LIGHTNING: 2})
    start = Configuration({LIGHTNING: 2}, Loadout())
    tags = DeckTags().add_opponent_tag(AURORA, "aggro")
    rules = [rule(AddCut(key=LIGHTNING, delta=-1))]
    inputs = ResolveInputs(decklist, card_db, tags, tuple(rules), Matchup(hero=AURORA))
    assert resolve(start, inputs) == resolve_phases(start, inputs)[1]
    assert resolve(start, inputs).match_deck == Counter({LIGHTNING: 1})


def test_skip_flag_fingerprints(card_db: CardDatabase) -> None:
    hero = rule(AddCut(key=FLARE, delta=-1), hero=AURORA)
    general = rule(AddCut(key=FLARE, delta=-2), AddCut(key=LIGHTNING, delta=-1))
    _, final = run(card_db, [hero, general])
    (flag,) = final.flags
    assert flag.fingerprint == fingerprint_of(
        PROTECTED_SKIP, {"rule": general.id, "items": [FLARE]}
    )
    # Reordering or renaming the actions keeps the fingerprint.
    same = general.replace(actions=general.actions[::-1], name="Renamed")
    _, again = run(card_db, [hero, same])
    assert {f.fingerprint for f in again.flags} == {flag.fingerprint}

    tags = DeckTags(core=frozenset({FLARE}))
    core_cut = rule(AddCut(key=FLARE, delta=-1), hero=AURORA)
    _, final = run(card_db, [core_cut], tags=tags)
    (flag,) = final.flags
    assert flag.fingerprint == fingerprint_of(
        CORE_CUT_SKIPPED, {"rule": core_cut.id, "items": [FLARE]}
    )
    # A general cut of a core card names the core lock, not a hero rule.
    _, final = run(card_db, [rule(AddCut(key=FLARE, delta=-1))], tags=tags)
    (flag,) = final.flags
    assert "core cards are never cut" in flag.message
    assert "hero rule" not in flag.message


def test_core_reason_only_for_cuts(card_db: CardDatabase) -> None:
    tags = DeckTags(core=frozenset({OCEAN}))
    hero = rule(AddCut(key=OCEAN, delta=1), hero=AURORA)
    general = rule(AddCut(key=OCEAN, delta=1))
    _, final = run(card_db, [hero, general], tags=tags)
    (flag,) = final.flags
    assert "protected by a hero rule" in flag.message


def test_resolve_traced_records_applied_rules(card_db: CardDatabase) -> None:
    tags = DeckTags(
        rankings=frozenset({TagRanking("slow", (FLARE,)), TagRanking("fast", (OCEAN,))})
    )
    swap = rule(ConcreteSwap.of({LIGHTNING: 1}, {OCEAN: 1}), name="Swap", priority=1)
    tag = rule(TagSwap(cut_tag="slow", add_tag="fast", count=1), priority=0)
    hero = rule(AddCut(key=SINK, delta=1), hero=AURORA)
    traced = run_traced(
        card_db, [hero, swap, tag], Setup(tags, side_cards={OCEAN: 2, SINK: 1})
    )
    assert [a.rule_id for a in traced.applied] == [tag.id, swap.id, hero.id]
    by_id = {a.rule_id: a for a in traced.applied}
    assert by_id[swap.id].label == "Swap"
    assert by_id[swap.id].cards == frozenset({LIGHTNING, OCEAN})
    assert by_id[swap.id].tags == frozenset()
    assert by_id[tag.id].tags == frozenset({"slow", "fast"})
    assert by_id[tag.id].cards == frozenset({FLARE, OCEAN})
    assert by_id[hero.id].cards == frozenset({SINK})


def test_resolve_traced_skipped_rules_are_not_applied(card_db: CardDatabase) -> None:
    hero = rule(AddCut(key=FLARE, delta=-1), hero=AURORA)
    skipped = rule(AddCut(key=FLARE, delta=-1))
    partial = rule(AddCut(key=FLARE, delta=-1), AddCut(key=LIGHTNING, delta=-1))
    traced = run_traced(card_db, [hero, skipped, partial])
    assert [a.rule_id for a in traced.applied] == [partial.id, hero.id]
    assert traced.applied[0].cards == frozenset({LIGHTNING})
