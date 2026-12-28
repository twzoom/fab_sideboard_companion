"""Tests for the resolution pass."""

from collections import Counter
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import FlagLevel
from fab_sideboard_companion.domain.flags import fingerprint_of
from fab_sideboard_companion.domain.loadout import Loadout
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.tag_formula import TagFormula
from fab_sideboard_companion.domain.tags import DeckTags, TagRanking
from fab_sideboard_companion.engine.config import Configuration
from fab_sideboard_companion.engine.resolve import (
    CORE_CUT_SKIPPED,
    PROTECTED_SKIP,
    ResolveInputs,
    resolve_traced,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase

from tests.engine.helpers import (
    AURORA,
    CHEST,
    FLARE,
    HEAD,
    HERO,
    LANTERN,
    LIGHTNING,
    OCEAN,
    PLATING,
    SINK,
    SLOW,
    Setup,
    codes,
    rule,
    run,
    run_traced,
)
from tests.factories import cut, cut_tag, put, put_tag, swap_lines


def test_resolution_order(card_db: CardDatabase) -> None:
    out = cut(FLARE, 2), put(OCEAN, 2)
    back = cut(OCEAN), put(FLARE)  # needs the first swap's oceans
    both = Counter({LIGHTNING: 3, FLARE: 1, OCEAN: 1})
    # Lower priority first.
    _, final = run(card_db, [rule(*back, priority=1), rule(*out, priority=0)])
    assert final.match_deck == both
    assert not final.flags
    # The other way round, the second swap has nothing to cut.
    _, wrong = run(card_db, [rule(*out, priority=1), rule(*back, priority=0)])
    assert wrong.flags.errors
    # Ties by id.
    low = "00000000-0000-4000-8000-0000000000aa"
    high = "00000000-0000-4000-8000-0000000000bb"
    _, tie = run(card_db, [rule(*back, rule_id=high), rule(*out, rule_id=low)])
    assert tie.match_deck == both
    assert not tie.flags
    # Hero rules order by priority too.
    h_out = rule(*out, hero=AURORA, priority=0)
    h_back = rule(*back, hero=AURORA, priority=1)
    _, hero_final = run(card_db, [h_back, h_out])
    assert hero_final.match_deck == both
    assert not hero_final.flags
    # General rules run before hero rules whatever the priorities: the
    # general phase has only the general rule's effect.
    general = rule(cut(FLARE), priority=5)
    hero = rule(put(OCEAN), hero=AURORA, priority=-5)
    after_general, final = run(card_db, [hero, general])
    assert after_general.match_deck == Counter({LIGHTNING: 3, FLARE: 1})
    assert final.match_deck == both


def test_general_skip_info_flag(card_db: CardDatabase) -> None:
    hero = rule(cut(FLARE), hero=AURORA)
    named = rule(cut(FLARE), put(OCEAN), name="Anti flare")
    unnamed = rule(cut(FLARE, 2))
    _, final = run(card_db, [hero, named, unnamed])
    assert final.match_deck == Counter({LIGHTNING: 3, FLARE: 1})  # only the hero cut
    flags = sorted(final.flags, key=lambda f: f.subject)
    assert [f.level for f in flags] == [FlagLevel.INFO, FlagLevel.INFO]
    assert {f.code for f in flags} == {PROTECTED_SKIP}
    assert [f.subject for f in flags] == ["-2 Aether Flare (red)", "Anti flare"]
    assert "Anti flare skipped" in flags[1].message
    assert "Aether Flare (red)" in flags[1].message
    assert "-2 Aether Flare (red) skipped" in flags[0].message
    # One protected deck line skips all of the rule's deck lines (owner decision).
    mixed = rule(cut(FLARE), cut(LIGHTNING), name="Mixed")
    _, final = run(card_db, [hero, mixed])
    assert final.match_deck == Counter({LIGHTNING: 3, FLARE: 1})
    assert codes(final) == [PROTECTED_SKIP]
    # Protected adds: a general add of a card a hero rule names is skipped.
    hero_add = rule(put(OCEAN), hero=AURORA)
    general_add = rule(put(OCEAN))
    _, final = run(card_db, [hero_add, general_add])
    assert final.match_deck[OCEAN] == 1
    assert codes(final) == [PROTECTED_SKIP]


def test_general_tag_swap_skips_silently(card_db: CardDatabase) -> None:
    tags = DeckTags(
        rankings=frozenset(
            {TagRanking("slow", (FLARE, LIGHTNING)), TagRanking("fast", (OCEAN,))}
        )
    )
    hero = rule(cut(FLARE), hero=AURORA)
    swap = rule(cut_tag("slow"), put_tag("fast"))
    _, final = run(card_db, [hero, swap], tags=tags)
    # The hero cut takes one flare; the swap leaves the protected flare alone.
    assert final.match_deck == Counter({LIGHTNING: 2, FLARE: 1, OCEAN: 1})
    assert not final.flags


def test_combined_tag_line(card_db: CardDatabase) -> None:
    """A line on a combined tag picks its computed cards by its own ranking."""
    tags = (
        DeckTags()
        .add_role_tag(FLARE, "slow")
        .set_combined("Cuts", TagFormula(op="any", parts=("slow", "type:x")))
        .sync_rankings(
            {FLARE: frozenset(), LIGHTNING: frozenset({"type:x"}), OCEAN: frozenset()}
        )
    )
    line = rule(cut_tag("Cuts"), put(OCEAN))
    _, final = run(card_db, [line], tags=tags)
    assert final.match_deck == Counter({LIGHTNING: 3, FLARE: 1, OCEAN: 1})
    _, final = run(card_db, [line], tags=tags.move("Cuts", LIGHTNING, 0))
    assert final.match_deck == Counter({LIGHTNING: 2, FLARE: 2, OCEAN: 1})
    # A flag of a short line names the tag.
    _, short = run(card_db, [rule(cut_tag("Cuts", 9))], tags=tags)
    assert any("Cuts" in flag.message for flag in short.flags)


def test_general_loadout_skips(card_db: CardDatabase) -> None:
    loadout = Loadout(head=HEAD, chest=CHEST, hands=(LANTERN,))
    # The hero rule protects the head zone and the plating it swaps in.
    hero = rule(*swap_lines(HEAD, PLATING), hero=AURORA)
    # A general swap of the protected head piece, and one that takes the
    # protected plating, are both skipped.
    head = rule(*swap_lines(HEAD, PLATING))
    chest = rule(*swap_lines(CHEST, PLATING))
    _, final = run(card_db, [hero, head, chest], loadout=loadout)
    assert final.loadout == Loadout(chest=CHEST, hands=(LANTERN,), modular=(PLATING,))
    assert codes(final) == [PROTECTED_SKIP, PROTECTED_SKIP]


def test_core_cut_warning(card_db: CardDatabase) -> None:
    tags = DeckTags(core=frozenset({FLARE, OCEAN}))
    cutter = rule(cut(FLARE), hero=AURORA)
    _, final = run(card_db, [cutter], tags=tags)
    assert final.match_deck == Counter({LIGHTNING: 3, FLARE: 2})
    (flag,) = final.flags
    assert flag.level is FlagLevel.WARNING
    assert flag.code == CORE_CUT_SKIPPED
    assert "Aether Flare (red)" in flag.message

    # The whole swap is skipped, its adds too.
    swap = rule(cut(FLARE), put(OCEAN), hero=AURORA)
    _, final = run(card_db, [swap], tags=tags)
    assert final.match_deck == Counter({LIGHTNING: 3, FLARE: 2})
    assert codes(final) == [CORE_CUT_SKIPPED]

    # Adding a core card is allowed.
    add = rule(put(OCEAN), hero=AURORA)
    _, final = run(card_db, [add], tags=tags)
    assert final.match_deck[OCEAN] == 1
    assert not final.flags

    # A general cut of a core card is an Info skip.
    general = rule(cut(FLARE))
    _, final = run(card_db, [general], tags=tags)
    assert final.match_deck[FLARE] == 2
    (flag,) = final.flags
    assert flag.level is FlagLevel.INFO
    assert flag.code == PROTECTED_SKIP


def test_disabled_rule_ignored(card_db: CardDatabase) -> None:
    hero = rule(cut(FLARE), hero=AURORA)
    general = rule(cut(LIGHTNING))
    cut_flare = rule(cut(FLARE, 2))
    # A disabled general rule does nothing.
    _, final = run(card_db, [general], disabled=frozenset({general.id}))
    assert final.match_deck == Counter({LIGHTNING: 3, FLARE: 2})
    # A disabled hero rule does nothing and protects nothing.
    _, final = run(card_db, [hero, cut_flare], disabled=frozenset({hero.id}))
    assert final.match_deck == Counter({LIGHTNING: 3})
    assert not final.flags


def test_unmatched_general_rule_not_applied(card_db: CardDatabase) -> None:
    other = rule(cut(FLARE), condition=SLOW)
    elsewhere = rule(cut(FLARE), hero=CardKey("Kano"))
    _, final = run(card_db, [other, elsewhere])
    assert final.match_deck == Counter({LIGHTNING: 3, FLARE: 2})
    assert not final.flags


def test_deterministic(card_db: CardDatabase) -> None:
    tags = DeckTags(core=frozenset({LIGHTNING}))
    rules = [
        rule(cut(FLARE), priority=2),
        rule(cut(LIGHTNING), priority=1, name="Core cut"),
        rule(cut(FLARE), put(OCEAN)),
        rule(put(OCEAN), hero=AURORA, priority=3),
        rule(cut(FLARE), hero=AURORA, priority=-1),
        rule(cut(LIGHTNING), hero=AURORA),
    ]
    _, expected = run(card_db, rules, tags=tags)
    assert expected.flags
    orders = [rules[::-1], *(rules[i:] + rules[:i] for i in range(len(rules)))]
    for shuffled in orders:
        _, again = run(card_db, shuffled, tags=tags)
        assert again == expected


def test_skip_flag_fingerprints(card_db: CardDatabase) -> None:
    hero = rule(cut(FLARE), hero=AURORA)
    general = rule(cut(FLARE, 2), cut(LIGHTNING))
    _, final = run(card_db, [hero, general])
    (flag,) = final.flags
    assert flag.fingerprint == fingerprint_of(
        PROTECTED_SKIP, {"rule": general.id, "items": [FLARE]}
    )
    # Reordering or renaming the actions keeps the fingerprint.
    same = general.replace(name="Renamed")
    _, again = run(card_db, [hero, same])
    assert {f.fingerprint for f in again.flags} == {flag.fingerprint}

    tags = DeckTags(core=frozenset({FLARE}))
    core_cut = rule(cut(FLARE), hero=AURORA)
    _, final = run(card_db, [core_cut], tags=tags)
    (flag,) = final.flags
    assert flag.fingerprint == fingerprint_of(
        CORE_CUT_SKIPPED, {"rule": core_cut.id, "items": [FLARE]}
    )
    # A general cut of a core card names the core lock, not a hero rule.
    _, final = run(card_db, [rule(cut(FLARE))], tags=tags)
    (flag,) = final.flags
    assert "core cards are never cut" in flag.message
    assert "hero rule" not in flag.message


def test_core_reason_only_for_cuts(card_db: CardDatabase) -> None:
    tags = DeckTags(core=frozenset({OCEAN}))
    hero = rule(put(OCEAN), hero=AURORA)
    general = rule(put(OCEAN))
    _, final = run(card_db, [hero, general], tags=tags)
    (flag,) = final.flags
    assert "protected by a hero rule" in flag.message


def test_resolve_traced_records_applied_rules(card_db: CardDatabase) -> None:
    tags = DeckTags(
        rankings=frozenset({TagRanking("slow", (FLARE,)), TagRanking("fast", (OCEAN,))})
    )
    swap = rule(cut(LIGHTNING), put(OCEAN), name="Swap", priority=1)
    tag = rule(cut_tag("slow"), put_tag("fast"), priority=0)
    hero = rule(put(SINK), hero=AURORA)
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


def test_applied_rules_hold_the_configuration_around_them(
    card_db: CardDatabase,
) -> None:
    first = rule(cut(FLARE), priority=0)
    second = rule(cut(LIGHTNING), priority=1)
    traced = run_traced(card_db, [second, first])
    one, two = traced.applied
    assert one.before.match_deck[FLARE] == one.after.match_deck[FLARE] + 1
    assert one.before.match_deck[LIGHTNING] == one.after.match_deck[LIGHTNING]
    assert two.before == one.after
    assert two.after == traced.config


def test_resolve_traced_skipped_rules_are_not_applied(card_db: CardDatabase) -> None:
    hero = rule(cut(FLARE), hero=AURORA)
    skipped = rule(cut(FLARE))
    partial = rule(cut(FLARE), cut(LIGHTNING))
    traced = run_traced(card_db, [hero, skipped, partial])
    # One protected deck line skips the whole rule: it is not recorded.
    assert [a.rule_id for a in traced.applied] == [hero.id]


def test_swaps_of_a_rule_that_only_fit_together(card_db: CardDatabase) -> None:
    chest, dissolver = CardKey("Aether Ironweave"), CardKey("Adaptive Dissolver")
    pool = {CHEST: 1, PLATING: 1, chest: 1, dissolver: 1}
    decklist = DeckList(HERO, card_db, default_loadout=pool)
    # The new chest can't come in before the worn one has left.
    both = rule(*swap_lines(PLATING, chest), *swap_lines(CHEST, dissolver), hero=AURORA)
    start = Configuration({}, Loadout(chest=CHEST, modular=(PLATING,)))
    inputs = ResolveInputs(decklist, card_db, DeckTags(), (both,), Matchup(hero=AURORA))

    result = resolve_traced(start, inputs).config

    assert result.loadout == Loadout(chest=chest, modular=(dissolver,))
    assert not result.flags
