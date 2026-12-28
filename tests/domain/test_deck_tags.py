"""Tests for DeckTags: role tags, the core lock, opponent tags and rankings."""

import dataclasses
import pickle
from dataclasses import replace
from typing import TYPE_CHECKING, Any, cast

import pytest
from hypothesis import given, strategies as st

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch, TurnOrder
from fab_sideboard_companion.domain.tag_formula import TagFormula
from fab_sideboard_companion.domain.tags import (
    CORE,
    GO_FIRST,
    GO_SECOND,
    MAX_COMBINED_NAME,
    PREFIXES,
    CombinedTag,
    DeckTags,
    TagRanking,
    opponent_tag_name,
    role_tag_name,
)

if TYPE_CHECKING:
    from collections.abc import Callable

A = CardKey("Alpha", Pitch.RED)
B = CardKey("Bravo", Pitch.YELLOW)
C = CardKey("Charlie", Pitch.BLUE)
HERO = CardKey("Kano")
OTHER_HERO = CardKey("Dorinthea Ironsong")
INFERRED = frozenset({"pitch:1", "type:action"})


def both(*parts: str | TagFormula) -> TagFormula:
    return TagFormula(op="all", parts=parts)


def either(*parts: str | TagFormula) -> TagFormula:
    return TagFormula(op="any", parts=parts)


def test_core_is_a_tag_with_ranking() -> None:
    deck = DeckTags().lock(B)
    inferred = {A: INFERRED, B: INFERRED, C: INFERRED}

    assert CORE in deck.tags_for(B, INFERRED)
    assert CORE not in deck.tags_for(A, INFERRED)

    deck = deck.sync_rankings(inferred)
    assert deck.ranking(CORE).order == (B,)

    deck = deck.lock(A).sync_rankings(inferred)
    assert deck.ranking(CORE).order == (B, A)  # A joins at the bottom

    deck = deck.unlock(B).sync_rankings(inferred)
    assert deck.ranking(CORE).order == (A,)
    assert CORE not in deck.tags_for(B, INFERRED)


def test_opponent_tags_per_deck() -> None:
    first = DeckTags().add_opponent_tag(HERO, "arcane-heavy")
    second = DeckTags().add_opponent_tag(HERO, "aggro")

    assert first.opponent_tags(HERO) == {"arcane-heavy"}
    assert second.opponent_tags(HERO) == {"aggro"}
    assert first.opponent_tags(OTHER_HERO) == frozenset()

    # The opponent vocabulary never reaches card tags or rankings.
    assert first.tags_for(A, INFERRED) == INFERRED
    synced = first.sync_rankings({A: INFERRED})
    assert {r.tag for r in synced.rankings} == INFERRED
    assert first.role_tag_names == frozenset()
    assert first.opponent_tag_names == {"arcane-heavy"}


def test_role_tags_join_card_tags() -> None:
    deck = DeckTags().add_role_tag(A, "slow").add_role_tag(A, "disruption")

    assert deck.role_tags(A) == {"slow", "disruption"}
    assert deck.tags_for(A, INFERRED) == INFERRED | {"slow", "disruption"}
    assert deck.role_tag_names == {"slow", "disruption"}


def test_card_without_role_tags_has_only_inferred() -> None:
    deck = DeckTags().add_role_tag(A, "slow")

    assert deck.role_tags(B) == frozenset()
    assert deck.tags_for(B, INFERRED) == INFERRED
    assert DeckTags().tags_for(B, frozenset()) == frozenset()


@pytest.mark.parametrize(
    ("typed", "stored"),
    [
        ("Anti Aggro", "Anti Aggro"),
        ("anti-aggro", "anti-aggro"),
        ("  good vs.  Kano \t", "good vs.  Kano"),
        ("Core lock", "Core lock"),
        ("pitch 1", "pitch 1"),
    ],
)
def test_role_names_kept_exactly_as_typed(typed: str, stored: str) -> None:
    deck = DeckTags().add_role_tag(A, typed)
    assert deck.role_tags(A) == {stored}


def test_case_and_spacing_give_different_tags() -> None:
    deck = DeckTags().add_role_tag(A, "Anti Aggro").add_role_tag(B, "anti-aggro")

    assert deck.role_tag_names == {"Anti Aggro", "anti-aggro"}
    synced = deck.sync_rankings({A: INFERRED, B: INFERRED})
    assert synced.ranking("Anti Aggro").order == (A,)
    assert synced.ranking("anti-aggro").order == (B,)


def test_trimmed_name_is_the_same_tag() -> None:
    deck = DeckTags().add_role_tag(A, "slow").add_role_tag(A, " slow ")
    assert deck.role == {(A, "slow")}
    assert deck.remove_role_tag(A, "slow  ").role == frozenset()


@pytest.mark.parametrize("name", ["", "   ", "\t\n"])
def test_blank_names_refused(name: str) -> None:
    with pytest.raises(ValueError, match="blank"):
        DeckTags().add_role_tag(A, name)
    with pytest.raises(ValueError, match="blank"):
        DeckTags().add_opponent_tag(HERO, name)


@pytest.mark.parametrize("name", ["core", "Core", "CORE", " core ", "cOrE"])
def test_core_refused_as_role_tag(name: str) -> None:
    with pytest.raises(ValueError, match="core lock"):
        DeckTags().add_role_tag(A, name)


def test_role_tag_refuses_token_prefixes() -> None:
    for name in ("Token-Makes:gold", "token-uses:fealty"):
        with pytest.raises(ValueError, match="looks like an inferred tag"):
            DeckTags().add_role_tag(A, name)


@pytest.mark.parametrize("prefix", PREFIXES)
def test_inferred_prefix_refused_as_role_tag(prefix: str) -> None:
    for name in (f"{prefix}:1", f"{prefix}:", f" {prefix.upper()}:x"):
        with pytest.raises(ValueError, match="looks like an inferred tag"):
            DeckTags().add_role_tag(A, name)


@pytest.mark.parametrize("name", ["pitch 1", "kw", "types:x", "cost-2", "my kw:x"])
def test_prefix_lookalikes_allowed(name: str) -> None:
    assert role_tag_name(name) == name


def test_opponent_tags_allow_reserved_names() -> None:
    deck = DeckTags().add_opponent_tag(HERO, "core").add_opponent_tag(HERO, "kw:x")
    assert deck.opponent_tags(HERO) == {"core", "kw:x"}
    assert opponent_tag_name("  Always goes first ") == "Always goes first"


def test_same_string_as_role_and_opponent_tag_stays_separate() -> None:
    deck = DeckTags().add_role_tag(A, "aggro").add_opponent_tag(HERO, "aggro")

    deck = deck.remove_opponent_tag(HERO, "aggro")
    assert deck.role_tags(A) == {"aggro"}
    assert deck.opponent_tags(HERO) == frozenset()

    deck = deck.add_opponent_tag(HERO, "aggro").remove_role_tag(A, "aggro")
    assert deck.role_tags(A) == frozenset()
    assert deck.opponent_tags(HERO) == {"aggro"}


def test_removing_tags() -> None:
    deck = (
        DeckTags()
        .add_role_tag(A, "slow")
        .add_role_tag(B, "slow")
        .lock(A)
        .add_opponent_tag(HERO, "aggro")
        .add_opponent_tag(OTHER_HERO, "aggro")
    )

    deck = deck.remove_role_tag(A, "slow").unlock(A)
    deck = deck.remove_opponent_tag(HERO, "aggro")

    assert deck.role == {(B, "slow")}
    assert deck.core == frozenset()
    assert deck.opponent == {(OTHER_HERO, "aggro")}


def test_removing_absent_tags_is_a_no_op() -> None:
    deck = DeckTags().add_role_tag(A, "slow")

    assert deck.remove_role_tag(B, "slow") == deck
    assert deck.remove_role_tag(A, "fast") == deck
    assert deck.unlock(A) == deck
    assert deck.remove_opponent_tag(HERO, "aggro") == deck


def test_pitch_distinct_keys() -> None:
    red = CardKey("Snatch", Pitch.RED)
    blue = CardKey("Snatch", Pitch.BLUE)
    white = CardKey("Snatch")

    deck = DeckTags().add_role_tag(red, "slow").lock(white)

    assert deck.role_tags(red) == {"slow"}
    assert deck.role_tags(blue) == frozenset()
    assert deck.role_tags(white) == frozenset()
    assert CORE in deck.tags_for(white, INFERRED)
    assert CORE not in deck.tags_for(red, INFERRED)
    synced = deck.sync_rankings({red: INFERRED, blue: INFERRED, white: INFERRED})
    assert synced.ranking("slow").order == (red,)
    assert synced.ranking(CORE).order == (white,)
    assert synced.ranking("pitch:1").order == (white, red, blue)


def test_hero_must_be_pitchless() -> None:
    with pytest.raises(ValueError, match="pitchless"):
        DeckTags().add_opponent_tag(CardKey("Kano", Pitch.RED), "aggro")
    with pytest.raises(ValueError, match="pitchless"):
        DeckTags(opponent=frozenset({(CardKey("Kano", Pitch.BLUE), "aggro")}))


def test_sync_rankings_tracks_membership() -> None:
    deck = DeckTags().add_role_tag(A, "slow").add_role_tag(C, "slow")
    deck = deck.sync_rankings({C: INFERRED, A: INFERRED})
    assert deck.ranking("slow").order == (A, C)  # first fill alphabetical

    deck = deck.move("slow", C, 0)
    deck = deck.add_role_tag(B, "slow").sync_rankings(
        {A: INFERRED, B: INFERRED, C: INFERRED}
    )
    assert deck.ranking("slow").order == (C, A, B)  # B joins at the bottom

    # A leaves the decklist: unranked everywhere, but its role tag is kept.
    deck = deck.sync_rankings({B: INFERRED, C: INFERRED})
    assert deck.ranking("slow").order == (C, B)
    assert deck.ranking("pitch:1").order == (C, B)
    assert deck.role_tags(A) == {"slow"}


def test_sync_drops_rankings_of_unused_tags() -> None:
    deck = DeckTags().add_role_tag(A, "slow").sync_rankings({A: INFERRED})
    assert {r.tag for r in deck.rankings} == INFERRED | {"slow"}

    deck = deck.remove_role_tag(A, "slow").sync_rankings({A: frozenset({"cost:0"})})
    assert {r.tag for r in deck.rankings} == {"cost:0"}
    assert deck.ranking("slow") == TagRanking("slow")


def test_ranking_of_unknown_tag_is_empty() -> None:
    assert DeckTags().ranking("anything") == TagRanking("anything")


def test_move_errors() -> None:
    deck = DeckTags().sync_rankings({A: INFERRED, B: INFERRED})
    with pytest.raises(ValueError, match="not in ranking"):
        deck.move("pitch:1", C, 0)
    with pytest.raises(ValueError, match="not in ranking"):
        deck.move("slow", A, 0)
    with pytest.raises(IndexError, match="outside"):
        deck.move("pitch:1", A, 2)


def test_move_leaves_other_rankings_alone() -> None:
    deck = DeckTags().sync_rankings({A: INFERRED, B: INFERRED})
    moved = deck.move("pitch:1", B, 0)

    assert moved.ranking("pitch:1").order == (B, A)
    assert moved.ranking("type:action").order == (A, B)
    assert deck.ranking("pitch:1").order == (A, B)


def test_lock_twice_is_one_lock() -> None:
    deck = DeckTags().lock(A)
    assert deck.lock(A) == deck
    assert deck.core == {A}
    assert deck.unlock(A).core == frozenset()


def test_not_a_dataclass_field() -> None:
    deck = DeckTags().sync_rankings({A: INFERRED})
    deck.ranking("pitch:1")  # fills the lookup cache
    names = {f.name for f in dataclasses.fields(deck)}
    assert names == {"role", "core", "opponent", "rankings", "combined"}
    assert set(dataclasses.asdict(deck)) == names


def test_methods_return_new_values() -> None:
    deck = DeckTags()
    deck.add_role_tag(A, "slow")
    deck.lock(A)
    deck.add_opponent_tag(HERO, "aggro")
    deck.sync_rankings({A: INFERRED})
    assert deck == DeckTags()


def test_is_frozen_equal_and_hashable() -> None:
    deck = DeckTags().add_role_tag(A, "slow").lock(B).sync_rankings({A: INFERRED})
    same = DeckTags().lock(B).add_role_tag(A, "slow").sync_rankings({A: INFERRED})

    assert deck == same
    assert hash(deck) == hash(same)
    assert pickle.loads(pickle.dumps(deck)) == deck
    # setattr with a variable name: a direct assignment is a type error that
    # the checker would flag, and this test wants the runtime error.
    field = "core"
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(deck, field, frozenset())


def test_constructor_builds_from_rows() -> None:
    ranking = TagRanking("slow", (B, A))
    empty = TagRanking("fast")
    deck = DeckTags(
        role=frozenset({(A, "slow"), (B, "slow")}),
        core=frozenset({C}),
        opponent=frozenset({(HERO, "aggro")}),
        rankings=frozenset({ranking, empty}),
    )

    assert deck.ranking("slow") is ranking
    assert deck.ranking("fast") is empty
    assert deck.tags_for(C, frozenset()) == {CORE}
    assert dataclasses.replace(deck, core=frozenset()).ranking("slow") is ranking


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"role": {(A, "slow")}}, "role must be a frozenset"),
        ({"role": frozenset({("Alpha", "slow")})}, "role must be a frozenset"),
        ({"role": frozenset({(A, "slow", 1)})}, "role must be a frozenset"),
        ({"role": frozenset({(A, 1)})}, "must be a str"),
        ({"opponent": [(HERO, "aggro")]}, "opponent must be a frozenset"),
        ({"opponent": frozenset({(HERO, None)})}, "must be a str"),
        ({"core": {A}}, "core must be a frozenset of CardKey"),
        ({"core": frozenset({"Alpha"})}, "core must be a frozenset of CardKey"),
        ({"rankings": (TagRanking("x"),)}, "rankings must be a frozenset"),
        ({"rankings": frozenset({"x"})}, "rankings must be a frozenset"),
        ({"combined": {CombinedTag("x", either("a"))}}, "combined must be a frozenset"),
        ({"combined": frozenset({"x"})}, "combined must be a frozenset"),
    ],
)
def test_constructor_type_guards(kwargs: dict[str, object], match: str) -> None:
    with pytest.raises(TypeError, match=match):
        DeckTags(**cast("Any", kwargs))


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"role": frozenset({(A, " slow")})}, "outer whitespace"),
        ({"role": frozenset({(A, "Core")})}, "core lock"),
        ({"role": frozenset({(A, "kw:x")})}, "inferred tag"),
        ({"opponent": frozenset({(HERO, "aggro ")})}, "outer whitespace"),
        ({"opponent": frozenset({(HERO, " ")})}, "blank"),
        (
            {"rankings": frozenset({TagRanking("x"), TagRanking("x", (A,))})},
            "two rankings",
        ),
        (
            {
                "combined": frozenset(
                    {CombinedTag("x", either("a")), CombinedTag("x", either("b"))}
                )
            },
            "two combined tags",
        ),
        (
            {
                "combined": frozenset(
                    {CombinedTag("x", either("y")), CombinedTag("y", either("x"))}
                )
            },
            r"can't contain itself \(x > y > x\)",
        ),
    ],
)
def test_constructor_value_guards(kwargs: dict[str, object], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        DeckTags(**cast("Any", kwargs))


_CALLS: dict[str, Callable[[DeckTags, Any], object]] = {
    "add_role_tag": lambda deck, key: deck.add_role_tag(key, "slow"),
    "remove_role_tag": lambda deck, key: deck.remove_role_tag(key, "slow"),
    "lock": lambda deck, key: deck.lock(key),
    "unlock": lambda deck, key: deck.unlock(key),
    "tags_for": lambda deck, key: deck.tags_for(key, INFERRED),
    "add_opponent_tag": lambda deck, key: deck.add_opponent_tag(key, "aggro"),
    "remove_opponent_tag": lambda deck, key: deck.remove_opponent_tag(key, "aggro"),
    "opponent_tags": lambda deck, key: deck.opponent_tags(key),
}


@pytest.mark.parametrize("method", sorted(_CALLS))
@pytest.mark.parametrize("bad", ["Alpha", ("Alpha", Pitch.RED), None])
def test_method_type_guards(method: str, bad: object) -> None:
    with pytest.raises(TypeError, match="CardKey"):
        _CALLS[method](DeckTags(), bad)


def test_name_and_inferred_type_guards() -> None:
    with pytest.raises(TypeError, match="Role tag must be a str"):
        DeckTags().add_role_tag(A, cast("Any", 3))
    with pytest.raises(TypeError, match="Opponent tag must be a str"):
        DeckTags().add_opponent_tag(HERO, cast("Any", None))
    with pytest.raises(TypeError, match="frozenset"):
        DeckTags().tags_for(A, cast("Any", {"pitch:1"}))


_keys = st.builds(
    CardKey, st.sampled_from(["a", "b", "c"]), st.sampled_from(list(Pitch))
)
_tags = st.frozensets(st.sampled_from(["pitch:1", "cost:0", "kw:go-again"]))


@given(
    st.dictionaries(_keys, _tags),
    st.lists(st.tuples(_keys, st.sampled_from(["slow", "Slow", "anti aggro"]))),
    st.frozensets(_keys),
)
def test_sync_property(
    inferred: dict[CardKey, frozenset[str]],
    role: list[tuple[CardKey, str]],
    core: frozenset[CardKey],
) -> None:
    deck = DeckTags(role=frozenset(role), core=core).sync_rankings(inferred)

    for ranking in deck.rankings:
        assert len(ranking) > 0
        expected = {
            k for k, t in inferred.items() if ranking.tag in deck.tags_for(k, t)
        }
        assert set(ranking.order) == expected
    ranked = {r.tag for r in deck.rankings}
    assert ranked == {t for k, ts in inferred.items() for t in deck.tags_for(k, ts)}
    reversed_order = dict(reversed(list(inferred.items())))
    assert (
        DeckTags(role=frozenset(role), core=core).sync_rankings(reversed_order) == deck
    )
    assert deck.sync_rankings(inferred) == deck


def test_combined_tags_join_card_tags() -> None:
    deck = DeckTags().add_role_tag(A, "slow").lock(A)
    deck = deck.set_combined("Slow red", both("pitch:1", "slow"))
    deck = deck.set_combined("Red or slow", either("pitch:1", "slow"))

    assert deck.tags_for(A, INFERRED) == {
        *INFERRED, "slow", "Slow red", "Red or slow", CORE,
    }  # fmt: skip
    assert deck.tags_for(B, INFERRED) == {*INFERRED, "Red or slow"}
    assert deck.tags_for(B, frozenset({"pitch:2"})) == {"pitch:2"}
    assert deck.own_tag_names == {"slow", "Slow red", "Red or slow"}

    synced = deck.sync_rankings({A: INFERRED, B: INFERRED})
    assert synced.ranking("Red or slow").order == (A, B)
    assert synced.ranking("Slow red").order == (A,)


def test_nested_combined_tag() -> None:
    # "a" comes first by name but is made of the others.
    deck = DeckTags(
        combined=frozenset(
            {
                CombinedTag("a", either("b", "gone")),
                CombinedTag("b", both("c", "type:action")),
                CombinedTag("c", both("pitch:1")),
            }
        )
    )
    assert deck.tags_for(A, INFERRED) == {*INFERRED, "a", "b", "c"}
    assert deck.tags_for(A, frozenset({"pitch:1"})) == {"pitch:1", "c"}


def test_combined_tag_with_pitch_zero() -> None:
    deck = DeckTags().set_combined("White", both("pitch:0"))
    white = CardKey("Alpha")
    assert "White" in deck.tags_for(white, frozenset({"pitch:0"}))
    assert "White" not in deck.tags_for(A, frozenset({"pitch:1"}))


def test_combined_tag_refusals() -> None:
    deck = DeckTags().add_role_tag(A, "slow").set_combined("x", either("slow"))
    for name, match in (
        ("slow", "already a role tag"),
        (" ", "blank"),
        ("Core", "core lock"),
        ("KW:x", "looks like an inferred tag"),
        ("n" * (MAX_COMBINED_NAME + 1), "at most 100 characters"),
    ):
        with pytest.raises(ValueError, match=match):
            deck.set_combined(name, either("pitch:1"))
    for formula, match in (
        (either("Core"), "core lock can't be part"),
        (either("x"), r"can't contain itself \(x > x\)"),
    ):
        with pytest.raises(ValueError, match=match):
            deck.set_combined("x", formula)
    with pytest.raises(ValueError, match="'x' is a combined tag"):
        deck.add_role_tag(A, "x")
    with pytest.raises(TypeError, match="needs a TagFormula"):
        CombinedTag("x", cast("Any", "slow"))


def test_stored_name_clash_is_the_union_until_fixed() -> None:
    clash = DeckTags(
        role=frozenset({(B, "x")}), combined=frozenset({CombinedTag("x", both("t"))})
    )
    assert "x" in clash.tags_for(A, frozenset({"t"}))
    assert "x" in clash.tags_for(B, frozenset())
    assert clash.remove_role_tag(B, "x").role_tag_names == frozenset()
    assert clash.set_combined("x", both("u")).combined_tag("x").formula == both("u")
    renamed = clash.rename_combined("x", "y")
    assert renamed.own_tag_names == {"x", "y"}
    ranked = replace(clash, rankings=frozenset({TagRanking("x", (B, A))}))
    renamed = ranked.rename_combined("x", "y")
    assert renamed.ranking("x").order == renamed.ranking("y").order == (B, A)


def test_rename_combined_follows_in_formulas_and_ranking() -> None:
    deck = (
        DeckTags()
        .set_combined("x", both("pitch:1"))
        .set_combined("y", either("x", both("x", "slow")))
        .sync_rankings({A: INFERRED, B: INFERRED})
        .move("x", B, 0)
    )
    renamed = deck.rename_combined("x", " z ")
    assert renamed.combined_names == {"z", "y"}
    assert renamed.combined_tag("y").formula == either("z", both("z", "slow"))
    assert renamed.ranking("z").order == (B, A)
    assert renamed.ranking("x").order == ()
    assert deck.rename_combined("x", "x ") is deck
    # Without a card there is no ranking to keep (an empty one can't be stored).
    assert DeckTags().set_combined("x", both("t")).rename_combined(
        "x", "z"
    ).rankings == (frozenset())


def test_rename_and_remove_combined_refusals() -> None:
    deck = (
        DeckTags()
        .add_role_tag(A, "slow")
        .set_combined("x", both("pitch:1", "gone"))
        .set_combined("y", both("x"))
    )
    for old, new, match in (
        ("nope", "z", "not a combined tag"),
        ("x", "slow", "already in use"),
        ("x", "y", "already in use"),
        ("y", "gone", "still named by the formula of x"),
        ("x", "pitch:9", "looks like an inferred tag"),
    ):
        with pytest.raises(ValueError, match=match):
            deck.rename_combined(old, new)
    with pytest.raises(ValueError, match="used by the formula of y"):
        deck.remove_combined("x")
    with pytest.raises(ValueError, match="not a combined tag"):
        deck.remove_combined("slow")
    assert deck.remove_combined("y").remove_combined("x").combined == frozenset()


def test_rename_opponent_tag() -> None:
    deck = (
        DeckTags()
        .add_opponent_tag(HERO, "aggro")
        .add_opponent_tag(OTHER_HERO, "aggro")
        .add_opponent_tag(HERO, "arcane")
        .add_role_tag(A, "aggro")
    )
    renamed = deck.rename_opponent_tag("aggro", "fast")
    assert renamed.opponent_tags(HERO) == {"fast", "arcane"}
    assert renamed.opponent_tags(OTHER_HERO) == {"fast"}
    assert renamed.role_tags(A) == {"aggro"}  # separate vocabulary
    assert deck.rename_opponent_tag("aggro", "aggro") is deck


def test_rename_opponent_tag_refuses_taken_and_unknown() -> None:
    deck = DeckTags().add_opponent_tag(HERO, "aggro").add_opponent_tag(HERO, "x")
    for old, new, why in (
        ("aggro", "x", "already in use"),
        ("nope", "y", "not an opponent tag"),
        ("aggro", " ", "blank"),
    ):
        with pytest.raises(ValueError, match=why):
            deck.rename_opponent_tag(old, new)


def test_turn_order_tags_exclusive() -> None:
    hero = CardKey("Kano")
    tags = DeckTags().add_opponent_tag(hero, GO_FIRST)
    assert tags.turn_order(hero) is TurnOrder.FIRST
    tags = tags.add_opponent_tag(hero, "aggro").add_opponent_tag(hero, GO_SECOND)
    assert tags.opponent_tags(hero) == {"aggro", GO_SECOND}
    assert tags.turn_order(hero) is TurnOrder.SECOND
    # Stored data holding both sets nothing; another spelling is an ordinary tag.
    both = DeckTags(opponent=frozenset({(hero, GO_FIRST), (hero, GO_SECOND)}))
    assert both.turn_order(hero) is None
    assert DeckTags().add_opponent_tag(hero, "go first").turn_order(hero) is None


def test_builtin_turn_tags_not_renamed() -> None:
    hero = CardKey("Kano")
    tags = DeckTags().add_opponent_tag(hero, GO_FIRST).add_opponent_tag(hero, "x")
    with pytest.raises(ValueError, match="built-in"):
        tags.rename_opponent_tag(GO_FIRST, "y")
    with pytest.raises(ValueError, match="built-in"):
        tags.rename_opponent_tag("x", GO_SECOND)
