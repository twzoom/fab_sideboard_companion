"""Tests for the causes of a sync, dual resolution and attribution."""

import datetime as dt
import itertools
from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes import causes as causes_module
from fab_sideboard_companion.changes.causes import (
    Cause,
    CauseKind,
    Choice,
    ZoneDelta,
    allowed_choices,
    analyze,
    apply_causes,
    classify,
    undo_causes,
)
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList, DeckZone
from fab_sideboard_companion.domain.enums import Format, Pitch
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    ConcreteSwap,
    Condition,
    Rule,
    TagSwap,
)
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine.deck_resolution import (
    DeckInputs,
    LoadoutChoiceNeededError,
    resolve_deck,
    sync_tags,
)
from fab_sideboard_companion.engine.matchup import ResolvedMatchup
from tests.factories import (
    BANNED_HEAD,
    FILLERS,
    LOADOUT_ARMS,
    LOADOUT_BLADE_A,
    LOADOUT_BLADE_B,
    LOADOUT_CHEST,
    LOADOUT_HEAD,
    LOADOUT_LEGS,
    OUTSIDER,
    OUTSIDER_HEAD,
    SIDE_FILLERS,
    SPARE_HEAD,
    cc_legal_heroes,
    clean_card_db,
    clean_decklist,
    make_card,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fab_sideboard_companion.domain.rules import Action
    from fab_sideboard_companion.engine.deck_resolution import MatchupResult

TODAY = dt.date(2026, 11, 20)
AURORA = CardKey("Aurora, Shooting Star")
DORINTHEA = CardKey("Dorinthea Ironsong")
SECOND = CardKey("Second Outsider", Pitch.RED)
THIRD = CardKey("Third Outsider", Pitch.RED)
DEMI = CardKey("Test Demi-Hero")
F0, F1, F2 = FILLERS[:3]
S0, S1 = SIDE_FILLERS
MAIN = DeckZone.MAIN
SIDE = DeckZone.SIDE_CARDS
GEAR = DeckZone.DEFAULT_LOADOUT
SIDE_GEAR = DeckZone.SIDE_EQUIPMENT

type Deltas = Mapping[tuple[DeckZone, CardKey], int]


@pytest.fixture
def cards(card_db: CardDatabase) -> CardDatabase:
    base = cc_legal_heroes(clean_card_db(card_db), AURORA.name, DORINTHEA.name)
    extra = [
        make_card(k.name, k.pitch, types=frozenset({"action"})) for k in (SECOND, THIRD)
    ]
    extra.append(make_card(DEMI.name, Pitch.WHITE, types=frozenset({"demi-hero"})))
    return CardDatabase(
        {card.key: card for card in base} | {card.key: card for card in extra},
        version=base.version,
    )


def changed_cards(cards: CardDatabase, key: CardKey, **update: object) -> CardDatabase:
    """Return ``cards`` with fields of one card replaced."""
    found = {card.key: card for card in cards}
    found[key] = found[key].model_copy(update=update)
    return CardDatabase(found, version=cards.version)


def banned(cards: CardDatabase, key: CardKey) -> CardDatabase:
    return changed_cards(cards, key, banned={Format.CC: True})


def changed(deck: DeckList, cards: CardDatabase, deltas: Deltas) -> DeckList:
    """Return ``deck`` with the counts of ``deltas`` added."""
    zones = {zone: Counter(getattr(deck, zone.value)) for zone in DeckZone}
    for (zone, key), delta in deltas.items():
        zones[zone][key] += delta
        assert zones[zone][key] >= 0
    return DeckList(
        deck.hero,
        cards,
        main=+zones[MAIN],
        default_loadout=+zones[GEAR],
        side_cards=+zones[SIDE],
        side_equipment=+zones[SIDE_GEAR],
        demi_heroes=+zones[DeckZone.DEMI_HEROES],
    )


def rule(n: int, tag: str, *actions: Action) -> Rule:
    """Return a general rule for opponents tagged ``tag``."""
    return Rule(
        id=f"00000000-0000-4000-8000-{n:012d}",
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({tag})),
        actions=actions,
        priority=n,
    )


def swap(out: tuple[CardKey, ...], into: tuple[CardKey, ...]) -> ConcreteSwap:
    return ConcreteSwap.of(Counter(out), Counter(into))


def states(
    cards: CardDatabase,
    deltas: Deltas,
    *rules: Rule,
    before: Deltas | None = None,
) -> tuple[DeckInputs, DeckInputs]:
    """Return old and new inputs: Aurora is tagged aggro, Dorinthea slow."""
    deck = changed(clean_decklist(cards), cards, before or {})
    tags = DeckTags().add_opponent_tag(AURORA, "aggro")
    old = DeckInputs(
        deck_id=1,
        name="In memory",
        format=Format.CC,
        decklist=deck,
        loadout_choice=None,
        tags=tags.add_opponent_tag(DORINTHEA, "slow"),
        rules=rules,
        matchups=(Matchup(hero=AURORA), Matchup(hero=DORINTHEA)),
        pair_acks=frozenset(),
    )
    return old, replace(old, decklist=changed(deck, cards, deltas))


def summary(causes: tuple[Cause, ...]) -> list[tuple[object, ...]]:
    return [
        (c.kind, c.key, {(d.zone, d.key): d.delta for d in c.deltas}) for c in causes
    ]


def expected(
    kind: CauseKind, key: CardKey | None, deltas: Deltas
) -> tuple[object, ...]:
    return (kind, key, dict(deltas))


@pytest.mark.parametrize(
    ("deltas", "found"),
    [
        pytest.param(
            {(MAIN, F0): -2, (SIDE, F0): 1},
            [
                (CauseKind.MOVED, F0, {(MAIN, F0): -1, (SIDE, F0): 1}),
                (CauseKind.COUNT_CHANGED, F0, {(MAIN, F0): -1}),
            ],
            id="partial-move",
        ),
        pytest.param(
            {(MAIN, F0): -3, (MAIN, OUTSIDER): 2},
            [
                (CauseKind.CUT, F0, {(MAIN, F0): -3}),
                (CauseKind.ADDED, OUTSIDER, {(MAIN, OUTSIDER): 2}),
            ],
            id="main-add-and-cut",
        ),
        pytest.param(
            {(SIDE, OUTSIDER): 1, (SIDE, S0): -2},
            [
                (CauseKind.SIDEBOARD, OUTSIDER, {(SIDE, OUTSIDER): 1}),
                (CauseKind.SIDEBOARD, S0, {(SIDE, S0): -2}),
            ],
            id="sideboard-add-and-cut",
        ),
        pytest.param(
            {(MAIN, S0): 3, (SIDE, S0): -2},
            [
                (CauseKind.MOVED, S0, {(MAIN, S0): 2, (SIDE, S0): -2}),
                (CauseKind.ADDED, S0, {(MAIN, S0): 1}),
            ],
            id="move-in-and-add",
        ),
        pytest.param(
            {
                (GEAR, LOADOUT_HEAD): -1,
                (SIDE_GEAR, LOADOUT_HEAD): 2,
                (GEAR, SPARE_HEAD): 1,
                (SIDE_GEAR, SPARE_HEAD): -1,
                (SIDE_GEAR, OUTSIDER_HEAD): 1,
            },
            [
                (
                    CauseKind.LOADOUT,
                    None,
                    {
                        (GEAR, LOADOUT_HEAD): -1,
                        (SIDE_GEAR, LOADOUT_HEAD): 1,
                        (GEAR, SPARE_HEAD): 1,
                        (SIDE_GEAR, SPARE_HEAD): -1,
                    },
                ),
                (CauseKind.SIDEBOARD, LOADOUT_HEAD, {(SIDE_GEAR, LOADOUT_HEAD): 1}),
                (CauseKind.SIDEBOARD, OUTSIDER_HEAD, {(SIDE_GEAR, OUTSIDER_HEAD): 1}),
            ],
            id="equipment",
        ),
        pytest.param(
            {(DeckZone.DEMI_HEROES, DEMI): 1},
            [(CauseKind.SIDEBOARD, DEMI, {(DeckZone.DEMI_HEROES, DEMI): 1})],
            id="demi-hero",
        ),
    ],
)
def test_classify_causes(
    cards: CardDatabase,
    deltas: Deltas,
    found: list[tuple[CauseKind, CardKey | None, Deltas]],
) -> None:
    old, new = states(cards, deltas)
    assert summary(classify(old, new, cards)) == [expected(*row) for row in found]


@pytest.mark.parametrize(
    ("key", "before", "deltas", "kinds"),
    [
        pytest.param(F0, {}, {(MAIN, F0): -3}, [CauseKind.ILLEGAL], id="cut"),
        pytest.param(F0, {}, {(MAIN, F0): -1}, [CauseKind.ILLEGAL], id="reduce"),
        pytest.param(
            F0,
            {},
            {(MAIN, F0): -1, (SIDE, F0): 1},
            [CauseKind.ILLEGAL],
            id="move-out",
        ),
        pytest.param(
            F0,
            {},
            {(MAIN, F0): -2, (SIDE, F0): 1},
            [CauseKind.ILLEGAL],
            id="move-and-reduce-merge",
        ),
        pytest.param(S0, {}, {(SIDE, S0): -1}, [CauseKind.ILLEGAL], id="side-cut"),
        pytest.param(
            S0,
            {},
            {(MAIN, S0): 2, (SIDE, S0): -2},
            [CauseKind.MOVED],
            id="move-in",
        ),
        pytest.param(OUTSIDER, {}, {(MAIN, OUTSIDER): 1}, [CauseKind.ADDED], id="add"),
        pytest.param(F0, {}, {(SIDE, F0): 1}, [CauseKind.SIDEBOARD], id="side-add"),
        pytest.param(
            BANNED_HEAD,
            {},
            {(SIDE_GEAR, BANNED_HEAD): -1},
            [CauseKind.ILLEGAL],
            id="side-equipment",
        ),
        pytest.param(
            LOADOUT_HEAD,
            {},
            {(GEAR, LOADOUT_HEAD): -1},
            [CauseKind.LOADOUT],
            id="main-equipment-stays-loadout",
        ),
    ],
)
def test_classify_banned_cards(
    cards: CardDatabase,
    key: CardKey,
    before: Deltas,
    deltas: Deltas,
    kinds: list[CauseKind],
) -> None:
    cards = banned(cards, key)
    old, new = states(cards, deltas, before=before)
    found = classify(old, new, cards)
    assert [c.kind for c in found] == kinds
    assert apply_causes(old, found, cards).decklist == new.decklist


def test_classify_legality_uses_the_new_format(cards: CardDatabase) -> None:
    old, new = states(cards, {(MAIN, F0): -1})
    new = replace(new, format=Format.LL)  # the sample cards are only CC legal
    assert [c.kind for c in classify(old, new, cards)] == [CauseKind.ILLEGAL]


@pytest.mark.parametrize(
    ("before", "deltas", "kinds"),
    [
        pytest.param({}, {(MAIN, F0): -2}, [CauseKind.ILLEGAL], id="over-limit"),
        pytest.param(
            {},
            {(MAIN, F0): -1, (SIDE, F0): 1},
            [CauseKind.MOVED],
            id="move-only",
        ),
        pytest.param(
            {(MAIN, F0): -2}, {(MAIN, F0): -1}, [CauseKind.CUT], id="within-limit"
        ),
    ],
)
def test_classify_restricted_cards(
    cards: CardDatabase, before: Deltas, deltas: Deltas, kinds: list[CauseKind]
) -> None:
    cards = changed_cards(cards, F0, restricted={Format.CC: True})
    old, new = states(cards, deltas, before=before)
    assert [c.kind for c in classify(old, new, cards)] == kinds


def test_restriction_counts_every_color(cards: CardDatabase) -> None:
    """One copy of each color is over the limit of one per name."""
    red, blue = CardKey("Twin", Pitch.RED), CardKey("Twin", Pitch.BLUE)
    extra = [
        make_card(
            k.name,
            k.pitch,
            types=frozenset({"action"}),
            restricted={Format.CC: True},
        )
        for k in (red, blue)
    ]
    cards = CardDatabase(
        {card.key: card for card in (*cards, *extra)}, version=cards.version
    )
    both = {(MAIN, red): 1, (MAIN, blue): 1}
    old, new = states(cards, {(MAIN, red): -1}, before=both)
    assert [c.kind for c in classify(old, new, cards)] == [CauseKind.ILLEGAL]


def test_defaults_match_spec() -> None:
    both = (Choice.FOLLOW, Choice.PRESERVE)
    table = {
        CauseKind.MOVED: (Choice.PRESERVE, both),
        CauseKind.ADDED: (Choice.FOLLOW, both),
        CauseKind.CUT: (Choice.FOLLOW, both),
        CauseKind.COUNT_CHANGED: (Choice.FOLLOW, both),
        CauseKind.LOADOUT: (Choice.FOLLOW, both),
        CauseKind.SIDEBOARD: (Choice.PRESERVE, both),
        CauseKind.ILLEGAL: (Choice.FOLLOW, (Choice.FOLLOW,)),
    }
    assert set(table) == set(CauseKind)
    for kind, (default, offered) in table.items():
        cause = Cause(kind, F0, (ZoneDelta(F0, MAIN, 1),))
        assert cause.default_choice is default
        assert cause.choices == allowed_choices(kind) == offered


def deck_of(result: MatchupResult) -> Counter[CardKey]:
    return result.resolved.config.match_deck


def test_only_changed_matchups_in_review(cards: CardDatabase) -> None:
    brings = rule(1, "aggro", swap((F0,), (OUTSIDER,)))
    old, new = states(cards, {(SIDE, OUTSIDER): 1}, brings)
    analysis = analyze(old, new, cards, today=TODAY)
    assert [c.before.matchup.hero for c in analysis.reviewed] == [AURORA]
    assert analysis.needs_review
    change = analysis.reviewed[0]
    assert not deck_of(change.before)[OUTSIDER]
    assert deck_of(change.after)[OUTSIDER] == 1


def test_flag_only_difference_is_not_reviewed(cards: CardDatabase) -> None:
    old, new = states(cards, {})
    new = replace(new, format=Format.LL)
    analysis = analyze(old, new, cards, today=TODAY)
    assert not analysis.needs_review
    assert analysis.causes == ()


def test_loadout_only_difference_is_reviewed(cards: CardDatabase) -> None:
    heads = {(GEAR, LOADOUT_HEAD): -1, (SIDE_GEAR, LOADOUT_HEAD): 1}
    heads |= {(GEAR, SPARE_HEAD): 1, (SIDE_GEAR, SPARE_HEAD): -1}
    old, new = states(cards, heads)
    analysis = analyze(old, new, cards, today=TODAY)
    assert len(analysis.reviewed) == 2
    (effect,) = analysis.causes
    assert effect.cause.kind is CauseKind.LOADOUT
    assert len(effect.matchups) == 2
    for change in effect.matchups:
        assert change.before.resolved.config.loadout.head == LOADOUT_HEAD
        assert change.after.resolved.config.loadout.head == SPARE_HEAD
        assert deck_of(change.before) == deck_of(change.after)


def test_noop_addition_skips_review(cards: CardDatabase) -> None:
    old, new = states(cards, {(SIDE, OUTSIDER): 2})
    analysis = analyze(old, new, cards, today=TODAY)
    assert not analysis.needs_review
    assert analysis.reviewed == ()
    (effect,) = analysis.causes
    assert effect.cause.kind is CauseKind.SIDEBOARD
    assert effect.matchups == ()


def test_cause_matchup_mapping(cards: CardDatabase) -> None:
    brings = rule(1, "aggro", swap((F0,), (OUTSIDER,)))
    loses = rule(2, "slow", swap((F1,), (S0,)))
    old, new = states(cards, {(SIDE, OUTSIDER): 1, (SIDE, S0): -2}, brings, loses)
    analysis = analyze(old, new, cards, today=TODAY)
    added, cut = analysis.causes
    assert (added.cause.key, cut.cause.key) == (OUTSIDER, S0)
    assert [c.before.matchup.hero for c in added.matchups] == [AURORA]
    assert [c.before.matchup.hero for c in cut.matchups] == [DORINTHEA]
    assert deck_of(added.matchups[0].after)[OUTSIDER] == 1
    assert deck_of(cut.matchups[0].before)[S0] == 1
    assert not deck_of(cut.matchups[0].after)[S0]


def stub_threshold(monkeypatch: pytest.MonkeyPatch, *needed: CardKey) -> None:
    """Empty the match deck once two of ``needed`` are in the sideboard.

    Real swaps apply as far as they can, so one change alone already shows;
    the stub stands in for an effect that needs two changes together.
    """

    def threshold(
        inputs: DeckInputs, database: CardDatabase, *, today: dt.date
    ) -> list[MatchupResult]:
        results = resolve_deck(inputs, database, today=today)
        if len(set(needed) & set(inputs.decklist.side_cards)) < 2:
            return results
        return [
            replace(
                r,
                resolved=ResolvedMatchup(r.resolved.config.with_match_deck({}), ()),
            )
            for r in results
        ]

    monkeypatch.setattr(causes_module, "resolve_deck", threshold)


THREE_ADDS = {(SIDE, OUTSIDER): 1, (SIDE, SECOND): 1, (SIDE, THIRD): 1}


def test_combined_effect_is_found_by_removal(
    cards: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub_threshold(monkeypatch, OUTSIDER, SECOND)
    old, new = states(cards, THREE_ADDS)
    analysis = analyze(old, new, cards, today=TODAY)
    mapped = {e.cause.key: e.matchups for e in analysis.causes}
    assert mapped[THIRD] == ()
    for key in (OUTSIDER, SECOND):
        assert len(mapped[key]) == 2
        # Before is the new state without the cause, after the new state.
        for change in mapped[key]:
            assert deck_of(change.before)
            assert not deck_of(change.after)


def test_unattributed_matchup_goes_under_every_cause(
    cards: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two of three suffice: no change shows alone, none is needed in the end."""
    stub_threshold(monkeypatch, OUTSIDER, SECOND, THIRD)
    old, new = states(cards, THREE_ADDS)
    analysis = analyze(old, new, cards, today=TODAY)
    assert len(analysis.reviewed) == 2
    assert len(analysis.causes) == 3
    for effect in analysis.causes:
        assert effect.matchups == analysis.reviewed


@pytest.mark.parametrize(
    ("combined", "listed"),
    [
        pytest.param((SECOND, THIRD), {SECOND, THIRD}, id="removal"),
        pytest.param(
            (OUTSIDER, SECOND, THIRD), {OUTSIDER, SECOND, THIRD}, id="every-cause"
        ),
    ],
)
def test_attribution_is_per_matchup(
    cards: CardDatabase,
    monkeypatch: pytest.MonkeyPatch,
    combined: tuple[CardKey, ...],
    listed: set[CardKey],
) -> None:
    """Aurora changes with one cause alone, Dorinthea only with two of ``combined``.

    Aurora also differs when the second card is taken out of the new state,
    which must not list it there.
    """

    def stub(
        inputs: DeckInputs, database: CardDatabase, *, today: dt.date
    ) -> list[MatchupResult]:
        side = set(inputs.decklist.side_cards)
        results = []
        for r in resolve_deck(inputs, database, today=today):
            count = 0
            if r.matchup.hero == AURORA and OUTSIDER in side:
                count = 1 + (SECOND in side)
            elif r.matchup.hero == DORINTHEA and len(side & set(combined)) > 1:
                count = 1
            changed_to = r
            if count:
                config = r.resolved.config.with_match_deck({F0: count})
                changed_to = replace(r, resolved=ResolvedMatchup(config, ()))
            results.append(changed_to)
        return results

    monkeypatch.setattr(causes_module, "resolve_deck", stub)
    old, new = states(cards, THREE_ADDS)
    analysis = analyze(old, new, cards, today=TODAY)
    mapped = {
        e.cause.key: {c.before.matchup.hero: c for c in e.matchups}
        for e in analysis.causes
    }
    assert {key for key, found in mapped.items() if AURORA in found} == {OUTSIDER}
    assert {key for key, found in mapped.items() if DORINTHEA in found} == listed
    alone = mapped[OUTSIDER][AURORA]
    assert alone.before == analysis.reviewed[0].before
    assert deck_of(alone.after) == {F0: 1}


def test_loadout_bundle_never_needs_a_new_choice(cards: CardDatabase) -> None:
    """A second main-deck head overflows: its choice travels with the cause."""
    old, new = states(cards, {(GEAR, OUTSIDER_HEAD): 1, (SIDE, S0): 1})
    chosen = Counter(
        (
            OUTSIDER_HEAD,
            LOADOUT_CHEST,
            LOADOUT_ARMS,
            LOADOUT_LEGS,
            LOADOUT_BLADE_A,
            LOADOUT_BLADE_B,
        )
    )
    new = replace(new, loadout_choice=chosen)
    analysis = analyze(old, new, cards, today=TODAY)
    loadout = analysis.causes[0]
    assert loadout.cause.kind is CauseKind.LOADOUT
    assert loadout.cause.loadout_choice is not None
    assert len(loadout.matchups) == 2
    assert analysis.causes[1].matchups == ()


def test_choice_only_change(cards: CardDatabase) -> None:
    two_heads = {(GEAR, OUTSIDER_HEAD): 1}
    old, new = states(cards, {}, before=two_heads)
    rest = (LOADOUT_CHEST, LOADOUT_ARMS, LOADOUT_LEGS)
    blades = (LOADOUT_BLADE_A, LOADOUT_BLADE_B)
    old = replace(old, loadout_choice=Counter((LOADOUT_HEAD, *rest, *blades)))
    new = replace(new, loadout_choice=Counter((OUTSIDER_HEAD, *rest, *blades)))
    analysis = analyze(old, new, cards, today=TODAY)
    (effect,) = analysis.causes
    assert effect.cause.deltas == ()
    assert len(effect.matchups) == 2
    assert undo_causes(new, [effect.cause], cards) == old


def test_apply_causes_reaches_new_state(cards: CardDatabase) -> None:
    deltas = {(MAIN, F0): -2, (SIDE, F0): 1, (MAIN, F1): -3, (SIDE, OUTSIDER): 2}
    deltas |= {(GEAR, LOADOUT_HEAD): -1, (SIDE_GEAR, LOADOUT_HEAD): 2}
    deltas |= {(GEAR, SPARE_HEAD): 1, (SIDE_GEAR, SPARE_HEAD): -1}
    cards = banned(cards, F1)
    old, new = states(cards, deltas)
    causes = classify(old, new, cards)
    assert apply_causes(old, causes, cards) == new
    assert undo_causes(new, causes, cards) == old
    for size in range(len(causes) + 1):
        for subset in itertools.combinations(causes, size):
            part = apply_causes(old, subset, cards)
            rest = [c for c in causes if c not in subset]
            assert undo_causes(new, rest, cards) == part
    assert classify(old, old, cards) == ()


def test_causes_that_do_not_fit_are_refused(cards: CardDatabase) -> None:
    old, new = states(cards, {(MAIN, F0): -3})
    with pytest.raises(ValueError, match="negative count"):
        apply_causes(new, classify(old, new, cards), cards)


def test_rankings_follow_old_deck(cards: CardDatabase) -> None:
    """With no saved rankings, a card joining in the sync still goes to the bottom."""
    picks = rule(1, "aggro", TagSwap(cut_tag="x", add_tag="y", count=1))
    old, new = states(cards, {(SIDE, OUTSIDER): 1}, picks)
    tags = old.tags.add_role_tag(F0, "x")
    for key in (S0, S1, OUTSIDER):
        tags = tags.add_role_tag(key, "y")
    old, new = replace(old, tags=tags), replace(new, tags=tags)
    analysis = analyze(old, new, cards, today=TODAY)
    assert not analysis.needs_review
    assert analysis.tags.ranking("y").order == (S0, S1, OUTSIDER)


def test_restored_card_keeps_its_rank(cards: CardDatabase) -> None:
    picks = rule(1, "aggro", TagSwap(cut_tag="x", add_tag="y", count=1))
    old, new = states(cards, {(SIDE, S0): -2}, picks)
    tags = old.tags.add_role_tag(F0, "x")
    for key in (S0, S1):
        tags = tags.add_role_tag(key, "y")
    old, new = replace(old, tags=tags), replace(new, tags=tags)
    analysis = analyze(old, new, cards, today=TODAY)
    (effect,) = analysis.causes
    (change,) = effect.matchups
    assert deck_of(change.before)[S0] == 1
    assert deck_of(change.after)[S1] == 1
    assert analysis.tags.ranking("y").order == (S1,)
    base = sync_tags(tags, old.decklist, cards)
    restored = undo_causes(replace(new, tags=base), [effect.cause], cards)
    (result, _) = resolve_deck(restored, cards, today=TODAY)
    assert deck_of(result)[S0] == 1


def test_partial_states_use_the_new_format(cards: CardDatabase) -> None:
    brings = rule(1, "aggro", swap((F0,), (OUTSIDER,)))
    old, new = states(cards, {(SIDE, OUTSIDER): 1}, brings)
    new = replace(new, format=Format.LL)
    analysis = analyze(old, new, cards, today=TODAY)
    (change,) = analysis.causes[0].matchups
    assert change.after.resolved.config.flags == (
        analysis.reviewed[0].after.resolved.config.flags
    )


def test_loadout_choice_needed_propagates(cards: CardDatabase) -> None:
    old, new = states(cards, {(GEAR, OUTSIDER_HEAD): 1})
    with pytest.raises(LoadoutChoiceNeededError):
        analyze(old, new, cards, today=TODAY)


@pytest.mark.parametrize("field", ["deck", "hero", "tags", "rules", "matchups"])
def test_analyze_refuses_other_inputs(cards: CardDatabase, field: str) -> None:
    old, new = states(cards, {})
    deck = new.decklist
    other_hero = DeckList(DORINTHEA, cards, main=deck.main)
    others = {
        "deck": replace(new, deck_id=2),
        "hero": replace(new, decklist=other_hero),
        "tags": replace(new, tags=DeckTags()),
        "rules": replace(new, rules=(rule(1, "aggro", swap((F0,), (S0,))),)),
        "matchups": replace(new, matchups=()),
    }
    with pytest.raises(ValueError, match=f"differ: {field}$"):
        analyze(old, others[field], cards, today=TODAY)
