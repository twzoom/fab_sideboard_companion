"""Tests for the deck lines (card and tag lines that move deck cards)."""

from collections import Counter
from dataclasses import replace

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import FlagLevel, Pitch
from fab_sideboard_companion.domain.loadout import DerivedLoadout, derive_default
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine.actions import NOT_FULLY_APPLIED, apply_deck_lines
from fab_sideboard_companion.engine.config import (
    ActionContext,
    Configuration,
    default_config,
)
from fab_sideboard_companion.engine.tags import inferred_tags
from tests.factories import cut, cut_tag, put, put_tag

HERO = CardKey("Dorinthea Ironsong")
LIGHTNING = CardKey("Ball Lightning", Pitch.RED)
FLARE = CardKey("Aether Flare", Pitch.RED)
OCEAN = CardKey("A Drop in the Ocean", Pitch.BLUE)
SINK = CardKey("Sink Below", Pitch.RED)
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
    swap = cut(LIGHTNING, 2), put(OCEAN, 2)
    result = apply_deck_lines(config, swap, ctx)
    assert result.match_deck == Counter({LIGHTNING: 1, FLARE: 2, OCEAN: 2})
    assert result.flags == config.flags
    assert config.match_deck == ctx.decklist.main  # input untouched
    assert apply_deck_lines(config, swap, ctx) == result  # deterministic


def test_swap_partial_raises_error(card_db: CardDatabase) -> None:
    config, ctx = start(card_db)
    swap = cut(FLARE, 3), cut(COG), put(OCEAN, 3)
    result = apply_deck_lines(config, swap, ctx)
    # Two flares are cut (one missing), two oceans come in (one missing).
    assert result.match_deck == Counter({LIGHTNING: 3, OCEAN: 2})
    (flag,) = result.flags.errors
    assert flag.code == NOT_FULLY_APPLIED
    assert flag.level is FlagLevel.ERROR
    assert "1x Aether Flare" in flag.message
    assert "1x Copper Cog" in flag.message
    assert "1x A Drop in the Ocean" in flag.message
    assert flag.subject == "test rule"
    other = apply_deck_lines(config, swap, replace(ctx, rule_id="another-rule"))
    assert other.flags != result.flags  # the rule id is part of the fingerprint


def test_swap_ins_come_from_the_sideboard(card_db: CardDatabase) -> None:
    config, ctx = start(card_db)
    out = apply_deck_lines(config, [cut(FLARE, 2), put(OCEAN)], ctx)
    # The cut flares are in the sideboard now, so a second action can bring them back.
    back = apply_deck_lines(out, [cut(OCEAN), put(FLARE, 2)], ctx)
    assert back.match_deck == config.match_deck
    assert not back.flags.errors


def test_add_and_cut_lines(card_db: CardDatabase) -> None:
    config, ctx = start(card_db)
    added = apply_deck_lines(config, [put(OCEAN, 2)], ctx)
    assert added.match_deck_count == config.match_deck_count + 2
    assert not added.flags.errors
    cutting = apply_deck_lines(config, [cut(LIGHTNING, 3)], ctx)
    assert cutting.match_deck_count == config.match_deck_count - 3
    assert LIGHTNING not in cutting.match_deck
    assert not cutting.flags.errors


def test_add_and_cut_partial_raises_error(card_db: CardDatabase) -> None:
    config, ctx = start(card_db)
    over = apply_deck_lines(config, [put(OCEAN, 3)], ctx)
    assert over.match_deck[OCEAN] == 2
    assert over.match_deck_count == config.match_deck_count + 2
    (flag,) = over.flags.errors
    assert flag.code == NOT_FULLY_APPLIED
    assert "1x A Drop in the Ocean" in flag.message
    absent = apply_deck_lines(config, [cut(COG)], ctx)
    assert absent.match_deck == config.match_deck
    assert [f.code for f in absent.flags.errors] == [NOT_FULLY_APPLIED]
    short = apply_deck_lines(config, [cut(FLARE, 5)], ctx)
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


def test_tag_lines_keeps_size(card_db: CardDatabase) -> None:
    config, ctx = start(card_db)
    ctx = replace(tagged(config, ctx), source="swap")
    swap = [cut_tag("slow", 2), put_tag("slow", 2)]
    result = apply_deck_lines(config, swap, ctx)
    # Cuts one lightning and one flare; adds only sideboard cards (two oceans).
    assert result.match_deck == Counter({LIGHTNING: 2, FLARE: 1, OCEAN: 2})
    assert result.match_deck_count == config.match_deck_count
    assert not result.flags.errors
    assert apply_deck_lines(config, swap, ctx) == result


def test_tag_line_picks_by_card_role(card_db: CardDatabase) -> None:
    decklist = DeckList(HERO, card_db, main={LIGHTNING: 3}, side_cards={SINK: 2})
    derived = derive_default(decklist.default_loadout, card_db, HERO)
    assert isinstance(derived, DerivedLoadout)
    tags = DeckTags().sync_rankings(
        {key: inferred_tags(card_db.get(key)) for key in decklist.card_keys}
    )
    ctx = ActionContext(decklist, card_db, tags, "test rule", RULE_ID)
    lines = [cut(LIGHTNING, 2), put_tag("card-role:defensive", 2)]
    result = apply_deck_lines(default_config(decklist, derived), lines, ctx)
    assert result.match_deck == Counter({LIGHTNING: 1, SINK: 2})
    assert not result.flags.errors


def test_tag_lines_shortfall_flags(card_db: CardDatabase) -> None:
    config, ctx = start(card_db)
    ctx = tagged(config, ctx)
    swap = [cut_tag("slow", 3), put_tag("slow", 3)]
    result = apply_deck_lines(config, swap, ctx)
    assert result.match_deck_count == config.match_deck_count - 1
    (flag,) = result.flags.errors
    assert flag.code == NOT_FULLY_APPLIED
    assert "1 short on slow" in flag.message
    labeled = [cut_tag("slow"), put_tag("kw-conditional:frob")]
    (flag,) = apply_deck_lines(config, labeled, ctx).flags.errors
    assert "1 short on frob (conditional)" in flag.message
    clash = replace(ctx, tags=ctx.tags.add_role_tag(OCEAN, "frob (conditional)"))
    (flag,) = apply_deck_lines(config, labeled, clash).flags.errors
    assert "short on frob (conditional) (kw-conditional:frob)" in flag.message
    nothing = apply_deck_lines(config, [cut_tag("x"), put_tag("y")], ctx)
    assert nothing.match_deck == config.match_deck
    assert len(nothing.flags.errors) == 1


def test_tag_lines_never_adds_what_it_cut(card_db: CardDatabase) -> None:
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
    result = apply_deck_lines(config, [cut_tag("slow"), put_tag("slow")], ctx)
    # The spare sideboard Flare is not the add: the Ocean is.
    assert result.match_deck == Counter({FLARE: 1, LIGHTNING: 1, OCEAN: 1})
    assert not result.flags.errors


def test_tag_lines_ignores_cut_pitch(card_db: CardDatabase) -> None:
    harpoon = CardKey("Goldfin Harpoon")  # pitchless deck card
    # A second pitchless deck card: the sample Flare with pitch 0.
    tiger = CardKey("Aether Flare", Pitch.WHITE)
    white = card_db.get(FLARE).model_copy(update={"key": tiger})
    db = CardDatabase({**{card.key: card for card in card_db}, tiger: white})
    for out, cut_name in ((LIGHTNING, "red"), (harpoon, "white")):
        decklist = DeckList(
            HERO, db, main={out: 1}, side_cards={OCEAN: 1, FLARE: 1, tiger: 1}
        )
        derived = derive_default(decklist.default_loadout, db, HERO)
        assert isinstance(derived, DerivedLoadout)
        config = default_config(decklist, derived)
        tags = DeckTags().add_role_tag(out, "out")
        tags = tags.add_role_tag(OCEAN, "in").add_role_tag(FLARE, "in")
        tags = tags.add_role_tag(tiger, "in")
        tags = tags.sync_rankings({key: frozenset() for key in decklist.card_keys})
        tags = tags.move("in", OCEAN, 0).move("in", FLARE, 1).move("in", tiger, 2)
        ctx = ActionContext(decklist, db, tags, "s", RULE_ID)
        swap = [cut_tag("out"), put_tag("in")]
        result = apply_deck_lines(config, swap, ctx)
        # The blue Ocean is ranked first, above the Flare (red) and the pitchless
        # card, whichever of them has the cut's pitch.
        assert result.match_deck == Counter({OCEAN: 1}), cut_name
        assert not result.flags.errors


def test_a_card_the_rule_cut_is_not_called_absent(card_db: CardDatabase) -> None:
    config, ctx = start(card_db)
    ctx = tagged(config, ctx)
    result = apply_deck_lines(config, [cut_tag("slow"), put(LIGHTNING), put(COG)], ctx)
    (flag,) = result.flags.errors
    assert "taken out by the same rule: 1x Ball Lightning" in flag.message
    assert "not in the sideboard: 1x Copper Cog" in flag.message
