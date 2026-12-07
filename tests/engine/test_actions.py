"""Tests for the concrete swap and add/cut actions."""

from collections import Counter
from dataclasses import replace

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import FlagLevel, Pitch
from fab_sideboard_companion.domain.loadout import DerivedLoadout, derive_default
from fab_sideboard_companion.domain.rules import AddCut, ConcreteSwap, TagSwap
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine.actions import (
    NOT_FULLY_APPLIED,
    apply_add_cut,
    apply_concrete_swap,
    apply_tag_swap,
)
from fab_sideboard_companion.engine.config import (
    ActionContext,
    Configuration,
    default_config,
)

HERO = CardKey("Dorinthea Ironsong")
LIGHTNING = CardKey("Ball Lightning", Pitch.RED)
FLARE = CardKey("Aether Flare", Pitch.RED)
OCEAN = CardKey("A Drop in the Ocean", Pitch.BLUE)
COG = CardKey("Copper Cog", Pitch.BLUE)
RULE_ID = "0196f0c2-0000-7000-8000-000000000001"


def start(card_db: CardDatabase) -> tuple[Configuration, ActionContext]:
    """Return the default configuration of a small deck and an action context."""
    decklist = DeckList(
        HERO,
        card_db,
        main={LIGHTNING: 3, FLARE: 2},
        side_cards={OCEAN: 2},
    )
    derived = derive_default(decklist.default_loadout, card_db, HERO)
    assert isinstance(derived, DerivedLoadout)
    ctx = ActionContext(decklist, card_db, DeckTags(), "test rule", RULE_ID)
    return default_config(decklist, derived), ctx


def test_swap_applies_fully_without_flag(card_db: CardDatabase) -> None:
    config, ctx = start(card_db)
    swap = ConcreteSwap.of({LIGHTNING: 2}, {OCEAN: 2})
    result = apply_concrete_swap(config, swap, ctx)
    assert result.match_deck == Counter({LIGHTNING: 1, FLARE: 2, OCEAN: 2})
    assert result.flags == config.flags
    assert config.match_deck == ctx.decklist.main  # input untouched
    assert apply_concrete_swap(config, swap, ctx) == result  # deterministic


def test_swap_partial_raises_error(card_db: CardDatabase) -> None:
    config, ctx = start(card_db)
    swap = ConcreteSwap.of({FLARE: 3, COG: 1}, {OCEAN: 3})
    result = apply_concrete_swap(config, swap, ctx)
    # Two flares are cut (one missing), two oceans come in (one missing).
    assert result.match_deck == Counter({LIGHTNING: 3, OCEAN: 2})
    (flag,) = result.flags.errors
    assert flag.code == NOT_FULLY_APPLIED
    assert flag.level is FlagLevel.ERROR
    assert "1x Aether Flare" in flag.message
    assert "1x Copper Cog" in flag.message
    assert "1x A Drop in the Ocean" in flag.message
    assert flag.subject == "test rule"
    other = apply_concrete_swap(config, swap, replace(ctx, rule_id="another-rule"))
    assert other.flags != result.flags  # the rule id is part of the fingerprint


def test_swap_ins_come_from_the_sideboard(card_db: CardDatabase) -> None:
    config, ctx = start(card_db)
    out = apply_concrete_swap(config, ConcreteSwap.of({FLARE: 2}, {OCEAN: 1}), ctx)
    # The cut flares are in the sideboard now, so a second action can bring them back.
    back = apply_concrete_swap(out, ConcreteSwap.of({OCEAN: 1}, {FLARE: 2}), ctx)
    assert back.match_deck == config.match_deck
    assert not back.flags.errors


def test_addcut_delta(card_db: CardDatabase) -> None:
    config, ctx = start(card_db)
    added = apply_add_cut(config, AddCut(key=OCEAN, delta=2), ctx)
    assert added.match_deck_count == config.match_deck_count + 2
    assert not added.flags.errors
    cut = apply_add_cut(config, AddCut(key=LIGHTNING, delta=-3), ctx)
    assert cut.match_deck_count == config.match_deck_count - 3
    assert LIGHTNING not in cut.match_deck
    assert not cut.flags.errors


def test_addcut_partial_raises_error(card_db: CardDatabase) -> None:
    config, ctx = start(card_db)
    over = apply_add_cut(config, AddCut(key=OCEAN, delta=3), ctx)
    assert over.match_deck[OCEAN] == 2
    assert over.match_deck_count == config.match_deck_count + 2
    (flag,) = over.flags.errors
    assert flag.code == NOT_FULLY_APPLIED
    assert "1x A Drop in the Ocean" in flag.message
    absent = apply_add_cut(config, AddCut(key=COG, delta=-1), ctx)
    assert absent.match_deck == config.match_deck
    assert [f.code for f in absent.flags.errors] == [NOT_FULLY_APPLIED]
    short = apply_add_cut(config, AddCut(key=FLARE, delta=-5), ctx)
    assert short.match_deck == Counter({LIGHTNING: 3})
    assert len(short.flags.errors) == 1


def tagged(config: Configuration, ctx: ActionContext) -> ActionContext:
    """Return a context whose "slow" ranking is the deck cards in this order."""
    tags = DeckTags()
    for key in (LIGHTNING, FLARE, OCEAN):
        tags = tags.add_role_tag(key, "slow")
    tags = tags.sync_rankings({key: frozenset() for key in ctx.decklist.card_keys})
    tags = tags.move("slow", LIGHTNING, 0).move("slow", FLARE, 1)
    return replace(ctx, tags=tags)


def test_tag_swap_keeps_size(card_db: CardDatabase) -> None:
    config, ctx = start(card_db)
    ctx = replace(tagged(config, ctx), source="swap")
    swap = TagSwap(cut_tag="slow", add_tag="slow", count=2)
    result = apply_tag_swap(config, swap, ctx)
    # Cuts one lightning and one flare; adds only sideboard cards (two oceans).
    assert result.match_deck == Counter({LIGHTNING: 2, FLARE: 1, OCEAN: 2})
    assert result.match_deck_count == config.match_deck_count
    assert not result.flags.errors
    assert apply_tag_swap(config, swap, ctx) == result


def test_tag_swap_shortfall_flags(card_db: CardDatabase) -> None:
    config, ctx = start(card_db)
    ctx = tagged(config, ctx)
    swap = TagSwap(cut_tag="slow", add_tag="slow", count=3)
    result = apply_tag_swap(config, swap, ctx)
    assert result.match_deck_count == config.match_deck_count - 1
    (flag,) = result.flags.errors
    assert flag.code == NOT_FULLY_APPLIED
    assert "1 short on adds tagged slow" in flag.message
    labeled = TagSwap(cut_tag="slow", add_tag="kw-conditional:frob", count=1)
    (flag,) = apply_tag_swap(config, labeled, ctx).flags.errors
    assert "1 short on adds tagged frob (conditional)" in flag.message
    clash = replace(ctx, tags=ctx.tags.add_role_tag(OCEAN, "frob (conditional)"))
    (flag,) = apply_tag_swap(config, labeled, clash).flags.errors
    assert "adds tagged frob (conditional) (kw-conditional:frob)" in flag.message
    nothing = apply_tag_swap(config, TagSwap(cut_tag="x", add_tag="y", count=1), ctx)
    assert nothing.match_deck == config.match_deck
    assert len(nothing.flags.errors) == 1


def test_tag_swap_never_adds_what_it_cut(card_db: CardDatabase) -> None:
    decklist = DeckList(
        HERO, card_db, main={FLARE: 2, LIGHTNING: 1}, side_cards={FLARE: 1, OCEAN: 1}
    )
    derived = derive_default(decklist.default_loadout, card_db, HERO)
    assert isinstance(derived, DerivedLoadout)
    config = default_config(decklist, derived)
    tags = DeckTags()
    for key in (FLARE, OCEAN, LIGHTNING):
        tags = tags.add_role_tag(key, "slow")
    tags = tags.sync_rankings({key: frozenset() for key in decklist.card_keys})
    tags = tags.move("slow", FLARE, 0).move("slow", OCEAN, 1)
    ctx = ActionContext(decklist, card_db, DeckTags(), "s", RULE_ID)
    ctx = replace(ctx, tags=tags)
    result = apply_tag_swap(
        config, TagSwap(cut_tag="slow", add_tag="slow", count=1), ctx
    )
    # The spare sideboard Flare is not the add: the Ocean is.
    assert result.match_deck == Counter({FLARE: 1, LIGHTNING: 1, OCEAN: 1})
    assert not result.flags.errors


def test_tag_swap_ignores_cut_pitch(card_db: CardDatabase) -> None:
    harpoon = CardKey("Goldfin Harpoon")  # pitchless deck card
    # A second pitchless deck card: the sample Flare with pitch 0.
    tiger = CardKey("Aether Flare", Pitch.WHITE)
    white = card_db.get(FLARE).model_copy(update={"key": tiger})
    db = CardDatabase({**{card.key: card for card in card_db}, tiger: white})
    for cut, cut_name in ((LIGHTNING, "red"), (harpoon, "white")):
        decklist = DeckList(
            HERO, db, main={cut: 1}, side_cards={OCEAN: 1, FLARE: 1, tiger: 1}
        )
        derived = derive_default(decklist.default_loadout, db, HERO)
        assert isinstance(derived, DerivedLoadout)
        config = default_config(decklist, derived)
        tags = DeckTags().add_role_tag(cut, "out")
        tags = tags.add_role_tag(OCEAN, "in").add_role_tag(FLARE, "in")
        tags = tags.add_role_tag(tiger, "in")
        tags = tags.sync_rankings({key: frozenset() for key in decklist.card_keys})
        tags = tags.move("in", OCEAN, 0).move("in", FLARE, 1).move("in", tiger, 2)
        ctx = ActionContext(decklist, db, tags, "s", RULE_ID)
        swap = TagSwap(cut_tag="out", add_tag="in", count=1)
        result = apply_tag_swap(config, swap, ctx)
        # The blue Ocean is ranked first, above the Flare (red) and the pitchless
        # card, whichever of them has the cut's pitch.
        assert result.match_deck == Counter({OCEAN: 1}), cut_name
        assert not result.flags.errors
