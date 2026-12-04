"""Tests for the screens' views of library data (``ui/views.py``)."""

import dataclasses
from collections import Counter
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Unpack

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.cards.overrides import (
    LegalityOverride,
    LegalityOverrides,
)
from fab_sideboard_companion.changes.diff import diff
from fab_sideboard_companion.changes.matchup_import import (
    HeroAnswer,
    confirm_matchup_import,
    stage_matchup_import,
)
from fab_sideboard_companion.changes.sync_target import (
    NEW_DECK,
    OptionKind,
    SyncTarget,
    TargetOption,
)
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Format, Pitch
from fab_sideboard_companion.domain.loadout import Loadout
from fab_sideboard_companion.domain.tags import GO_SECOND, DeckTags
from fab_sideboard_companion.importers import parse_exports
from fab_sideboard_companion.importers.fabrary.pdf import (
    FabraryPdfExport,
    PdfTurnOrder,
)
from fab_sideboard_companion.store import repo
from fab_sideboard_companion.ui import views
from fab_sideboard_companion.ui.models import (
    ChoiceNeeded,
    DeckSummary,
    EquipmentView,
    LoadoutAnswer,
    LoadoutLine,
    LoadoutView,
    SlotRow,
    SplitRow,
    WornState,
)
from tests.factories import SAMPLE_CARDS_CSV

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlmodel import Session

    from fab_sideboard_companion.changes.matchup_import import StagedMatchupImport
    from fab_sideboard_companion.domain.decklist import ZoneCounts
    from fab_sideboard_companion.importers import ParsedExports
    from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup

HERO = CardKey("Dorinthea Ironsong")
KAYO = CardKey("Kayo, Armed and Dangerous")
SINK = CardKey("Sink Below", Pitch.RED)
STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)
BLOOD = CardKey("Blood on Her Hands", Pitch.YELLOW)
TALISHAR = CardKey("Talishar, the Lost Prince")
PARRY = CardKey("Parry Blade")
BALL = CardKey("Ball Breaker")
HEAD = CardKey("Teklo Base Head")
CHEST = CardKey("Alluvion Constellas")
CHEST_2 = CardKey("Aether Ironweave")
LEGS = CardKey("Achilles Accelerator")
PLATING = CardKey("Adaptive Plating")
LEVIA = CardKey("Levia, Redeemed")
ARAKNI = CardKey("Arakni, Redback")
BOLFAR = CardKey("Bolfar, Bear Hands")  # can't equip weapons
ANOTHOS = CardKey("Anothos")
ARMS = CardKey("Aether Bindings of the Third Age")


def deck(db: CardDatabase, **zones: Unpack[ZoneCounts]) -> DeckList:
    """Return a Dorinthea decklist of the given zones."""
    return DeckList(HERO, db, **zones)


# --- Counts --------------------------------------------------------------------


def test_counts_and_captions(db: CardDatabase) -> None:
    decklist = deck(
        db,
        main={SINK: 3, STEELBLADE: 3},
        default_loadout={TALISHAR: 1, HEAD: 1},
        side_cards={BLOOD: 2},
        side_equipment={PARRY: 1, CHEST: 1},
        demi_heroes={LEVIA: 1},
    )
    total, main, side = views.deck_counts(decklist)
    assert (total.label, total.value, total.caption) == ("Decklist", 13, "")
    assert (main.label, main.value) == ("Main Cards", 8)
    assert main.caption == "6 deck cards + 2 equipment"
    assert (side.label, side.value) == ("Sideboard Cards", 5)
    assert side.caption == "2 deck cards + 2 equipment cards + 1 Demi-Hero"
    assert main.value + side.value == total.value


def test_count_captions_singular_plural_and_no_demi_hero(db: CardDatabase) -> None:
    decklist = deck(
        db,
        main={SINK: 1},
        default_loadout={TALISHAR: 1},
        side_cards={BLOOD: 1},
        side_equipment={PARRY: 1},
    )
    _, main, side = views.deck_counts(decklist)
    assert main.caption == "1 deck card + 1 equipment"
    assert side.caption == "1 deck card + 1 equipment card"


def test_demi_heroes_always_count_on_the_sideboard_side(db: CardDatabase) -> None:
    decklist = deck(db, main={SINK: 3}, demi_heroes={LEVIA: 1, ARAKNI: 1})
    total, main, side = views.deck_counts(decklist)
    assert (main.value, side.value, total.value) == (3, 2, 5)
    assert side.caption == "0 deck cards + 0 equipment cards + 2 Demi-Heroes"


def test_spares_count_in_main(db: CardDatabase) -> None:
    """Main-deck equipment the slots can't hold still counts in Main Cards."""
    decklist = deck(db, main={SINK: 2}, default_loadout={BALL: 3})
    _, main, _ = views.deck_counts(decklist)
    assert (main.value, main.caption) == (5, "2 deck cards + 3 equipment")


def test_count_line(db: CardDatabase) -> None:
    decklist = deck(db, main={SINK: 3}, side_cards={BLOOD: 1}, demi_heroes={LEVIA: 1})
    assert views.count_line(decklist) == (
        "Main Cards: 3 (3 deck cards + 0 equipment) · Sideboard Cards: 2 (1 deck "
        "card + 0 equipment cards + 1 Demi-Hero) · Decklist: 5"
    )


# --- Decklist -------------------------------------------------------------------


def test_zone_lists_skip_empty_zones_and_add_icons(db: CardDatabase) -> None:
    decklist = deck(
        db,
        main={STEELBLADE: 2, SINK: 3},
        default_loadout={TALISHAR: 1},
        demi_heroes={LEVIA: 1},
    )
    zones = views.zone_lists(decklist, db)
    assert [(z.label, z.total) for z in zones] == [
        ("Main", 5),
        ("Main-deck equipment", 1),
        ("Demi-Heroes", 1),
    ]
    assert [(line.key, line.icon) for line in zones[0].lines] == [
        (STEELBLADE, ""),
        (SINK, ""),
    ]
    assert zones[1].lines[0].icon == "sword"
    assert zones[2].lines[0].icon == ""


# --- Default loadout -----------------------------------------------------------


def test_loadout_lines_hands_first_with_icons(db: CardDatabase) -> None:
    loadout = Loadout(head=HEAD, legs=LEGS, hands=(TALISHAR,), modular=(PLATING,))
    assert views.loadout_lines(loadout, db) == (
        LoadoutLine("Hands", "sword", TALISHAR, "2H"),
        LoadoutLine("Head", "head", HEAD),
        LoadoutLine("Chest", "modular", PLATING),
        LoadoutLine("Arms", "arms", None),
        LoadoutLine("Legs", "legs", LEGS),
    )


def test_loadout_lines_empty_hands_and_unplaced_modular(db: CardDatabase) -> None:
    loadout = Loadout(
        head=HEAD,
        chest=CHEST,
        arms=CardKey("Aether Bindings of the Third Age"),
        legs=LEGS,
        modular=(PLATING,),
    )
    lines = views.loadout_lines(loadout, db)
    assert lines[0] == LoadoutLine("Hands", "hands", None)
    assert lines[-1] == LoadoutLine("Other", "modular", PLATING)


def test_describe_loadout_without_overflow(db: CardDatabase) -> None:
    decklist = deck(db, main={SINK: 3}, default_loadout={PARRY: 1, BALL: 1})
    view = views.describe_loadout(decklist, db, None)
    assert isinstance(view, LoadoutView)
    assert not view.from_choice
    assert [line.key for line in view.lines[:2]] == [BALL, PARRY]


def test_describe_loadout_spares(db: CardDatabase) -> None:
    decklist = deck(db, main={SINK: 3}, default_loadout={BALL: 3})
    view = views.describe_loadout(decklist, db, None)
    assert isinstance(view, LoadoutView)
    assert view.spares == (BALL,)


def test_describe_loadout_overflow_needs_a_choice(db: CardDatabase) -> None:
    decklist = deck(db, main={SINK: 3}, default_loadout={TALISHAR: 1, PARRY: 1})
    needed = views.describe_loadout(decklist, db, None)
    assert isinstance(needed, ChoiceNeeded)
    assert not needed.stale
    (hands,) = needed.conflicts
    assert hands.subject == "hands"
    assert hands.title == "Hands"
    assert hands.copies == {PARRY: 1, TALISHAR: 1}
    assert hands.message.startswith("Hands hold one two-handed weapon")
    picked = views.describe_loadout(decklist, db, Counter({TALISHAR: 1}))
    assert isinstance(picked, LoadoutView)
    assert picked.from_choice
    stale = views.describe_loadout(decklist, db, Counter({BALL: 1}))
    assert isinstance(stale, ChoiceNeeded)
    assert stale.stale


def overflowing(db: CardDatabase) -> tuple[DeckList, ChoiceNeeded]:
    decklist = deck(
        db,
        main={SINK: 3},
        default_loadout={TALISHAR: 1, PARRY: 1, CHEST: 1, CHEST_2: 1, HEAD: 1},
    )
    needed = views.describe_loadout(decklist, db, None)
    assert isinstance(needed, ChoiceNeeded)
    return decklist, needed


# --- Split differences (#127) -----------------------------------------------------


def test_split_differences_list_only_cards_placed_apart(db: CardDatabase) -> None:
    saved = deck(db, main={SINK: 3, BLOOD: 2}, default_loadout={TALISHAR: 1})
    other = deck(
        db,
        main={SINK: 2, BLOOD: 2},
        side_cards={SINK: 1},
        default_loadout={TALISHAR: 1},
    )
    assert views.split_differences(saved, other) == (
        f"{SINK}: saved 3 main, 0 side · Fabrary 2 main, 1 side",
    )
    assert views.split_differences(saved, saved) == ()


def test_option_caption(db: CardDatabase) -> None:
    approved = deck(db, main={SINK: 3})
    assert (
        views.option_caption(diff(approved, approved)) == "No changes to the decklist"
    )
    changed = deck(db, main={SINK: 2, BLOOD: 1}, side_cards={SINK: 1})
    assert views.option_caption(diff(approved, changed)) == (
        "Decklist: 1 added, 1 moved"
    )


# --- Split editor ----------------------------------------------------------------


def test_split_rows(db: CardDatabase) -> None:
    decklist = deck(
        db,
        main={SINK: 2},
        side_cards={SINK: 1, BLOOD: 2},
        default_loadout={TALISHAR: 1},
        side_equipment={PARRY: 1},
    )
    staged = deck(db, main={SINK: 3, BLOOD: 2})
    cards = views.split_rows(decklist, staged)
    assert [(r.key, r.total, r.side, r.main, r.default_side) for r in cards] == [
        (BLOOD, 2, 2, 0, 0),
        (SINK, 3, 1, 2, 0),
    ]


def test_split_counts_copies(db: CardDatabase) -> None:
    decklist = deck(
        db,
        main={SINK: 2, BLOOD: 1},
        side_cards={SINK: 1},
        default_loadout={TALISHAR: 1},
    )
    assert views.split_counts(decklist) == (3, 1)


def test_move_one_copy_to_sideboard() -> None:
    row = SplitRow(SINK, 3, 1)
    assert views.move_one_copy(row, to_sideboard=True) == 2


def test_move_one_copy_to_main() -> None:
    row = SplitRow(SINK, 3, 1)
    assert views.move_one_copy(row, to_sideboard=False) == 0


def test_move_beyond_bounds() -> None:
    with pytest.raises(ValueError, match="no copy in main"):
        views.move_one_copy(SplitRow(SINK, 2, 2), to_sideboard=True)
    with pytest.raises(ValueError, match="no copy in the sideboard"):
        views.move_one_copy(SplitRow(SINK, 2, 0), to_sideboard=False)


def test_row_differs_from_default() -> None:
    assert not SplitRow(SINK, 3, 1, 1).differs
    assert SplitRow(SINK, 3, 2, 1).differs
    assert SplitRow(SINK, 3, 0, 1).differs


def test_with_side_moves_copies_and_clamps(db: CardDatabase) -> None:
    decklist = deck(db, main={SINK: 3, BLOOD: 2}, side_cards={STEELBLADE: 1})
    moved = views.with_side(decklist, db, 0, {SINK: 1, BLOOD: 9, STEELBLADE: -1})
    assert moved.main == Counter({SINK: 2, STEELBLADE: 1})
    assert moved.side_cards == Counter({SINK: 1, BLOOD: 2})
    assert moved.decklist_total == decklist.decklist_total


def test_with_side_edits_moves_deck_cards_only(db: CardDatabase) -> None:
    decklist = deck(db, main={SINK: 3}, default_loadout={TALISHAR: 1, PARRY: 1})
    edited = views.with_side_edits(decklist, db, {SINK: 2, PARRY: 1})
    assert edited.side_cards == Counter({SINK: 2})
    assert edited.side_equipment == Counter()
    assert edited.default_loadout == Counter({TALISHAR: 1, PARRY: 1})
    assert views.with_side_edits(decklist, db, {}) == decklist
    equipment = views.with_side(decklist, db, 1, {PARRY: 1})
    assert equipment.side_equipment == Counter({PARRY: 1})


# --- Import ---------------------------------------------------------------------

SAMPLE_LEGALITY = Path(__file__).parents[1] / "fixtures" / "legality_sample.json"
TEXT = """Name: Test <deck>
Hero: Dorinthea Ironsong
Format: Classic Constructed

Arena cards
1x Talishar, the Lost Prince

Deck cards
3x Sink Below (red)
"""


def test_parsed_summary_of_a_card_list_txt(db: CardDatabase) -> None:
    summary = views.parsed_summary(parse_exports(db, text=TEXT), db)
    assert summary.sources == "card list txt"
    assert summary.has_text
    assert summary.name == "Test <deck>"
    assert summary.hero == "Dorinthea Ironsong"
    assert summary.format is Format.CC
    assert summary.stated_format is Format.CC
    assert summary.deck_link is None


def pdf_alone(
    db: CardDatabase, fmt: Format | None, options: tuple[Format, ...]
) -> ParsedExports:
    """Return the parsed exports of a decklist registration pdf alone."""
    text = parse_exports(db, text=TEXT)
    return dataclasses.replace(
        text,
        text=None,
        pdf=FabraryPdfExport(hero=text.hero, lines=(), matchups=()),
        format=fmt,
        format_options=options,
    )


def with_hero_legality(db: CardDatabase, *formats: Format) -> CardDatabase:
    """Return ``db`` with Dorinthea legal in ``formats`` only."""
    cards = {card.key: card for card in db}
    hero = cards[CardKey("Dorinthea Ironsong")]
    legality = {fmt: fmt in formats for fmt in Format}
    cards[hero.key] = hero.model_copy(update={"legality": legality})
    return CardDatabase(cards, version=db.version)


def test_parsed_summary_of_an_inferred_format(db: CardDatabase) -> None:
    summary = views.parsed_summary(
        pdf_alone(db, Format.LL, ()), with_hero_legality(db, Format.LL)
    )
    assert (summary.format, summary.stated_format) == (Format.LL, None)
    assert (summary.format_options, summary.legal_formats) == ((), (Format.LL,))


@pytest.mark.parametrize(
    ("legal", "options", "titles"),
    [
        (
            (Format.CC, Format.LL),
            (Format.CC, Format.LL),
            "Classic Constructed and Living Legend",
        ),
        ((), tuple(Format), ""),  # a hero legal in no format
    ],
)
def test_parsed_summary_of_an_open_format(
    db: CardDatabase,
    legal: tuple[Format, ...],
    options: tuple[Format, ...],
    titles: str,
) -> None:
    summary = views.parsed_summary(
        pdf_alone(db, None, options), with_hero_legality(db, *legal)
    )
    assert (summary.format, summary.stated_format) == (None, None)
    assert (summary.format_options, summary.legal_formats) == (options, legal)
    assert summary.legal_titles == titles


def test_parsed_summary_of_a_hero_legal_everywhere() -> None:
    entry = LegalityOverride(
        name="Dorinthea Ironsong", cc="legal", sage="legal", ll="legal"
    )
    db = CardDatabase.from_path(
        SAMPLE_CARDS_CSV, SAMPLE_LEGALITY, overrides=LegalityOverrides("test", (entry,))
    )
    summary = views.parsed_summary(pdf_alone(db, None, tuple(Format)), db)
    assert summary.format_options == tuple(Format)
    assert summary.legal_formats == tuple(Format)
    assert summary.legal_titles == ("Classic Constructed, Silver Age and Living Legend")


def test_plural() -> None:
    assert views.plural(1, "card", "cards") == "1 card"
    assert views.plural(0, "card", "cards") == "0 cards"


@pytest.mark.parametrize("pair", [0, 1])
def test_pair_totals(db: CardDatabase, pair: int) -> None:
    decklist = deck(db, main={SINK: 1}, side_cards={SINK: 2}, side_equipment={PARRY: 1})
    expected = Counter({SINK: 3}) if pair == 0 else Counter({PARRY: 1})
    assert views.pair_totals(decklist, pair) == expected


# --- Worn state --------------------------------------------------------------


def worn_deck(db: CardDatabase, **zones: Unpack[ZoneCounts]) -> DeckList:
    return deck(db, main={SINK: 3}, **zones)


def test_initial_worn_fitting_equipment(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={PARRY: 1, BALL: 1, HEAD: 1})
    state = views.initial_worn(decklist, db, None)
    assert state == WornState({PARRY: 1, BALL: 1, HEAD: 1})


def test_initial_worn_overflow(db: CardDatabase) -> None:
    decklist, _ = overflowing(db)
    state = views.initial_worn(decklist, db, None)
    assert state.worn == {HEAD: 1}
    assert [(g.subject, g.title) for g in state.pending] == [
        ("chest", "Chest"),
        ("hands", "Hands"),
    ]
    assert state.pending[1].copies == {PARRY: 1, TALISHAR: 1}
    assert [g.title for g in views.unanswered(state)] == ["Chest", "Hands"]


def test_initial_worn_kept_choice(db: CardDatabase) -> None:
    decklist, _ = overflowing(db)
    kept = Counter({HEAD: 1, CHEST: 1, PARRY: 1})
    state = views.initial_worn(decklist, db, kept)
    assert state == WornState(dict(kept))


def test_wear_side_item(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={PARRY: 1}, side_equipment={BALL: 1})
    state = views.wear(WornState({PARRY: 1}), BALL, decklist, db)
    assert state.worn == {PARRY: 1, BALL: 1}


def test_wear_no_free_slot_raises(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={TALISHAR: 1}, side_equipment={PARRY: 1})
    with pytest.raises(ValueError, match="fit"):
        views.wear(WornState({TALISHAR: 1}), PARRY, decklist, db)


def test_wear_beyond_copies_raises(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={PARRY: 1})
    with pytest.raises(ValueError, match="worn already"):
        views.wear(WornState({PARRY: 1}), PARRY, decklist, db)


def test_wear_answers_pending_group(db: CardDatabase) -> None:
    decklist, _ = overflowing(db)
    state = views.leave_empty(views.initial_worn(decklist, db, None), "hands")
    assert state.left_empty == {"hands"}
    state = views.wear(state, TALISHAR, decklist, db)
    assert state.left_empty == frozenset()
    assert [g.subject for g in views.unanswered(state)] == ["chest"]


def test_take_off_reopens_pending_group(db: CardDatabase) -> None:
    decklist, _ = overflowing(db)
    state = views.wear(views.initial_worn(decklist, db, None), CHEST, decklist, db)
    assert [g.subject for g in views.unanswered(state)] == ["hands"]
    state = views.take_off(state, CHEST)
    assert [g.subject for g in views.unanswered(state)] == ["chest", "hands"]


def test_leave_empty_answers_group(db: CardDatabase) -> None:
    decklist, _ = overflowing(db)
    state = views.initial_worn(decklist, db, None)
    state = views.leave_empty(views.leave_empty(state, "chest"), "hands")
    assert views.unanswered(state) == ()
    with pytest.raises(ValueError, match="no pending group"):
        views.leave_empty(state, "legs")
    worn = views.wear(WornState({}, pending=state.pending), CHEST, decklist, db)
    with pytest.raises(ValueError, match="take off"):
        views.leave_empty(worn, "chest")


def test_take_off_not_worn_raises() -> None:
    with pytest.raises(ValueError, match="not worn"):
        views.take_off(WornState({PARRY: 1}), BALL)
    assert views.take_off(WornState({BALL: 2}), BALL).worn == {BALL: 1}


def answer(
    decklist: DeckList,
    db: CardDatabase,
    state: WornState,
    kept: Counter[CardKey] | None = None,
) -> LoadoutAnswer:
    return views.loadout_answer(decklist, db, state, kept)


def test_answer_wear_side_item_moves_one_copy_to_main(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={PARRY: 1}, side_equipment={BALL: 2})
    state = views.wear(WornState({PARRY: 1}), BALL, decklist, db)
    result = answer(decklist, db, state)
    assert result.ready
    assert result.decklist.default_loadout == Counter({PARRY: 1, BALL: 1})
    assert result.decklist.side_equipment == Counter({BALL: 1})
    assert result.decklist.main == decklist.main


def test_answer_take_off_moved_item_restores_side(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={PARRY: 1}, side_equipment={BALL: 1})
    state = views.wear(WornState({PARRY: 1}), BALL, decklist, db)
    state = views.take_off(state, BALL)
    result = answer(decklist, db, state)
    assert result.decklist == decklist
    assert result.choice is None


def test_answer_take_off_main_item_stays_spare(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={PARRY: 1, BALL: 1})
    state = views.take_off(views.initial_worn(decklist, db, None), BALL)
    result = answer(decklist, db, state)
    assert result.decklist.default_loadout == Counter({PARRY: 1, BALL: 1})
    assert result.decklist.side_equipment == Counter()
    assert result.choice == {PARRY: 1}


def test_answer_choice_none_when_default(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={PARRY: 1, HEAD: 1})
    result = answer(decklist, db, views.initial_worn(decklist, db, None))
    assert result.ready
    assert result.choice is None


def test_answer_choice_when_deviating(db: CardDatabase) -> None:
    decklist, _ = overflowing(db)
    state = views.initial_worn(decklist, db, None)
    state = views.wear(views.wear(state, CHEST_2, decklist, db), TALISHAR, decklist, db)
    result = answer(decklist, db, state)
    assert result.ready
    assert result.choice == {HEAD: 1, CHEST_2: 1, TALISHAR: 1}
    assert result.decklist == decklist


def test_answer_choice_with_kept_choice(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={PARRY: 1})
    state = views.initial_worn(decklist, db, None)
    assert answer(decklist, db, state, Counter({PARRY: 1})).choice == {PARRY: 1}


def test_answer_blocks_pending_and_nothing_worn(db: CardDatabase) -> None:
    decklist, _ = overflowing(db)
    result = answer(decklist, db, views.initial_worn(decklist, db, None))
    assert not result.ready
    assert result.missing == ("Chest", "Hands")
    assert result.choice is None
    empty = worn_deck(db, side_equipment={BALL: 1})
    nothing = answer(empty, db, views.initial_worn(empty, db, None))
    assert nothing.problems == {"loadout": views.NOTHING_EQUIPPED}
    assert not nothing.ready


def test_wear_item_not_in_the_deck_raises(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={PARRY: 1})
    with pytest.raises(ValueError, match="not in the deck"):
        views.wear(WornState({PARRY: 1}), BALL, decklist, db)


def test_answer_sanity_check_blocks_misfit_worn_set(db: CardDatabase) -> None:
    """A hand-built worn set that doesn't fit the slots is a problem, not a choice."""
    decklist = worn_deck(db, default_loadout={TALISHAR: 1, PARRY: 1})
    result = answer(decklist, db, WornState({TALISHAR: 1, PARRY: 1}))
    assert result.problems == {
        "loadout": "These items don't fit the hero's slots together."
    }
    assert result.choice is None
    assert not result.ready


# --- Equipment list ----------------------------------------------------------

BOW = CardKey("Dreadbore")
QUIVER = CardKey("Driftwood Quiver")
AURORA = CardKey("Aurora, Shooting Star")
IRONWEAVE = CardKey("Aether Ironweave")
TUNIC = CardKey("Fyendal's Spring Tunic")
NEBULA = CardKey("Nebula Blade")
LANTERN = CardKey("Arcane Lantern")


def row(view: EquipmentView, group: str) -> SlotRow:
    return next(r for r in view.rows if r.group == group)


def test_equipment_view_hands_one_row(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={BOW: 1, QUIVER: 1})
    view = views.equipment_view(decklist, db, WornState({BOW: 1, QUIVER: 1}))
    assert [r.group for r in view.rows] == ["Hands", "Head", "Chest", "Arms", "Legs"]
    hands = row(view, "Hands")
    assert [(i.key, i.note) for i in hands.items] == [(BOW, "2H"), (QUIVER, "")]
    decklist = worn_deck(db, default_loadout={PARRY: 1, BALL: 1})
    view = views.equipment_view(decklist, db, views.initial_worn(decklist, db, None))
    assert [i.key for i in row(view, "Hands").items] == [BALL, PARRY]
    assert view.sideboard == ()


def test_equipment_view_lists_every_equipment_copy(db: CardDatabase) -> None:
    decklist = worn_deck(
        db, default_loadout={BALL: 3, HEAD: 1}, side_equipment={PARRY: 1, CHEST: 1}
    )
    state = views.initial_worn(decklist, db, None)
    view = views.equipment_view(decklist, db, state)
    worn = [i.key for r in view.rows for i in r.items if i.key is not None]
    listed = sorted([*worn, *(e.key for e in view.sideboard)])
    assert listed == sorted(
        (decklist.default_loadout + decklist.side_equipment).elements()
    )
    assert [e.key for e in view.sideboard].count(BALL) == 1


def test_equipment_view_no_free_slot_reason(db: CardDatabase) -> None:
    decklist = DeckList(
        AURORA,
        db,
        main={SINK: 3},
        default_loadout={TALISHAR: 1, IRONWEAVE: 1},
        side_equipment={NEBULA: 1, TUNIC: 1},
    )
    view = views.equipment_view(decklist, db, WornState({TALISHAR: 1, IRONWEAVE: 1}))
    reasons = {e.key: (e.reason, e.can_wear) for e in view.sideboard}
    assert reasons[NEBULA] == (f"no free slot: the hands hold {TALISHAR}", False)
    assert reasons[TUNIC] == (f"no free slot: chest holds {IRONWEAVE}", False)


def test_equipment_view_doesnt_fit_hero(db: CardDatabase) -> None:
    """A card-pool misfit (a Brute weapon) and a slot-rule misfit (Bolfar's hands)."""
    decklist = DeckList(
        BOLFAR,
        db,
        main={SINK: 3},
        default_loadout={HEAD: 1},
        side_equipment={BALL: 1, ANOTHOS: 1},
    )
    view = views.equipment_view(decklist, db, WornState({HEAD: 1}))
    assert [(e.key, e.reason, e.can_wear) for e in view.sideboard] == [
        (ANOTHOS, f"doesn't fit {BOLFAR}", False),
        (BALL, f"doesn't fit {BOLFAR}", False),
    ]


def test_equipment_view_can_wear_and_empty_note(db: CardDatabase) -> None:
    decklist = DeckList(
        AURORA,
        db,
        main={SINK: 3},
        side_equipment={NEBULA: 1, LANTERN: 1, TUNIC: 1},
    )
    view = views.equipment_view(decklist, db, WornState({}))
    assert all(e.can_wear and not e.reason for e in view.sideboard)
    assert row(view, "Hands").empty_note == f"{LANTERN} or {NEBULA} could fill it."
    assert row(view, "Chest").empty_note == f"{TUNIC} could fill it."
    assert row(view, "Hands").options == (LANTERN, NEBULA)
    assert row(view, "Chest").options == (TUNIC,)
    assert row(view, "Legs").empty_note == ""


def test_equipment_view_modular_note_not_in_hands(db: CardDatabase) -> None:
    """A modular item could fill a free zone, never the hands."""
    blaster = CardKey("Teklo Blaster")
    decklist = DeckList(
        CardKey("Dash, Inventor Extraordinaire"),
        db,
        main={SINK: 3},
        side_equipment={PLATING: 1, blaster: 1},
    )
    view = views.equipment_view(decklist, db, WornState({}))
    assert row(view, "Head").empty_note == f"{PLATING} could fill it."
    assert row(view, "Hands").empty_note == f"{blaster} could fill it."
    assert row(view, "Head").options == (PLATING,)


def test_equipment_view_pending_group_row(db: CardDatabase) -> None:
    decklist, _ = overflowing(db)
    state = views.initial_worn(decklist, db, None)
    view = views.equipment_view(decklist, db, state)
    assert row(view, "Chest").pick == tuple(sorted((CHEST, CHEST_2)))
    assert row(view, "Hands").pick == (PARRY, TALISHAR)
    assert row(view, "Chest").empty_note == row(view, "Hands").empty_note == ""
    assert [i.key for i in row(view, "Head").items] == [HEAD]
    assert {e.key for e in view.sideboard} == {CHEST, CHEST_2, PARRY, TALISHAR}


# --- Modified times ------------------------------------------------------------

ZONE = timezone(timedelta(hours=2))
NOW = datetime(2026, 11, 21, 15, 0, tzinfo=ZONE)


def test_format_modified_today_yesterday_and_dated() -> None:
    def shown(moment: datetime) -> str:
        return views.format_modified(moment, now=NOW, zone=ZONE)

    assert shown(datetime(2026, 11, 21, 14, 5, tzinfo=ZONE)) == "today, 14:05"
    assert shown(datetime(2026, 11, 20, 22, 30, tzinfo=ZONE)) == "yesterday, 22:30"
    assert shown(datetime(2026, 11, 18, 9, 12, tzinfo=ZONE)) == "18 Nov 2026, 09:12"
    assert shown(datetime(2026, 1, 2, 20, 41, tzinfo=ZONE)) == "2 Jan 2026, 20:41"
    # Stored UTC, shown in the zone: 23:30 UTC on the 20th is 01:30 on the 21st.
    assert shown(datetime(2026, 11, 20, 23, 30, tzinfo=UTC)) == "today, 01:30"
    # "Today" is decided in the zone too.
    late = datetime(2026, 11, 21, 23, 30, tzinfo=UTC)  # already the 22nd at +02:00
    assert views.format_modified(late, now=late, zone=ZONE) == "today, 01:30"


def test_deck_summary_caption_has_modified_at() -> None:
    summary = DeckSummary(1, "Kano Aggro", "Kano", Format.CC, NOW, "today, 14:05")
    assert summary.caption == "Kano · Classic Constructed  \nmodified today, 14:05"


def test_option_label_marks_link_matches_and_shows_time() -> None:
    plain = TargetOption(
        OptionKind.SAVED,
        SyncTarget(1),
        "Kano Blitz test",
        Format.CC,
        modified_at=datetime(2026, 10, 30, 18, 2, tzinfo=ZONE),
    )
    linked = TargetOption(
        OptionKind.SAVED,
        SyncTarget(2),
        "Kano Aggro",
        Format.CC,
        link_match=True,
        modified_at=datetime(2026, 11, 21, 14, 5, tzinfo=ZONE),
    )
    assert views.option_label(plain, now=NOW, zone=ZONE) == (
        "Kano Blitz test (Classic Constructed) · modified 30 Oct 2026, 18:02"
    )
    assert views.option_label(linked, now=NOW, zone=ZONE) == (
        "Kano Aggro (Classic Constructed) · same link · modified today, 14:05"
    )
    assert views.option_label(TargetOption(OptionKind.NEW, NEW_DECK), now=NOW) == (
        "New deck"
    )


# --- Matchup import (#18) -------------------------------------------------------


def staged_import(
    session: Session, db: CardDatabase, deck_id: int, parsed: ParsedExports
) -> StagedMatchupImport:
    """Stage the PDF's matchups into the saved deck."""
    return stage_matchup_import(session, db, deck_id, parsed)


SWAP = ((+1, SINK), (-1, BLOOD))


def test_matchup_line_marks_fat_decks_in_cc(
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    block = matchup_block("Bravo", *SWAP, note="Hit first.", size=64)
    line = views.matchup_line(block, Format.CC)
    assert line.cards == "64 (fat deck) cards"
    assert line.changes == ((1, SINK), (-1, BLOOD))
    assert line.note == "Hit first."
    assert views.matchup_line(block, Format.SAGE).cards == "64 cards"
    sixty = matchup_block("X", size=60)
    assert views.matchup_line(sixty, Format.CC).cards == "60 cards"
    assert views.matchup_line(block, Format.LL).cards == "64 (fat deck) cards"
    assert views.matchup_line(sixty, Format.LL).cards == "60 cards"


def test_matchup_import_view_counts_and_ready_rows(
    session: Session,
    db: CardDatabase,
    matchup_deck: int,
    matchup_pdf: Callable[..., ParsedExports],
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    staged = staged_import(
        session,
        db,
        matchup_deck,
        matchup_pdf(
            matchup_block("Bravo", *SWAP, turn_order=PdfTurnOrder.FIRST),
            matchup_block("Aggro", *SWAP),
            matchup_block("Gravy Bones", (+1, ANOTHOS)),
        ),
    )
    view = views.matchup_import_view(staged, {1: HeroAnswer()}, {}, db, HERO)
    assert view.caption == "3 Fabrary matchups: 2 ready · 1 need a hero or target"
    assert [(r.matchup, r.hero, r.turn_order) for r in view.ready] == [
        ("Bravo", "Bravo, Star of the Show", "first"),
        ("Gravy Bones", "Gravy Bones, Shipwrecked Looter", "deck default"),
    ]
    assert view.ready[0].changes == "1 swap"
    assert view.import_count == 2
    assert view.can_import
    assert not view.nothing_new
    picked = views.matchup_import_view(staged, {1: HeroAnswer((HERO,))}, {}, db, HERO)
    assert picked.import_count == 3


def test_duplicate_hero_blocks_import(
    session: Session,
    db: CardDatabase,
    matchup_deck: int,
    matchup_pdf: Callable[..., ParsedExports],
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    staged = staged_import(
        session,
        db,
        matchup_deck,
        matchup_pdf(matchup_block("Aggro", *SWAP), matchup_block("Fast", *SWAP)),
    )
    assert [q.index for q in staged.hero_questions] == [0, 1]
    twice = views.matchup_import_view(
        staged, {0: HeroAnswer((HERO,)), 1: HeroAnswer((HERO,))}, {}, db, HERO
    )
    assert set(twice.warnings) == {0, 1}
    assert "Dorinthea" in twice.warnings[0]
    assert not twice.can_import
    assert twice.blockers == ("A plan is picked for more than one name.",)
    once = views.matchup_import_view(
        staged, {0: HeroAnswer((HERO,)), 1: HeroAnswer()}, {}, db, HERO
    )
    assert once.warnings == {}
    assert once.can_import
    empty = views.matchup_import_view(
        staged, {0: HeroAnswer(), 1: HeroAnswer()}, {}, db, HERO
    )
    assert empty.import_count == 0
    assert not empty.can_import


def test_equipment_question_blocks_until_picked(
    session: Session,
    db: CardDatabase,
    matchup_deck: int,
    matchup_pdf: Callable[..., ParsedExports],
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    staged = staged_import(
        session,
        db,
        matchup_deck,
        matchup_pdf(matchup_block("Bravo", (+1, ANOTHOS), (+1, BALL))),
    )
    open_view = views.matchup_import_view(staged, {}, {}, db, HERO)
    assert open_view.caption.endswith("1 need equipment")
    assert not open_view.can_import
    assert open_view.blockers == ("Pick the equipment for Bravo.",)
    answered = views.matchup_import_view(staged, {}, {0: {"hands": BALL}}, db, HERO)
    assert answered.can_import
    (pick,) = answered.picks
    assert pick.choice is not None
    assert pick.choice[BALL] == 1


def test_equipment_question_of_a_skipped_name_does_not_block(
    session: Session,
    db: CardDatabase,
    matchup_deck: int,
    matchup_pdf: Callable[..., ParsedExports],
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    staged = staged_import(
        session,
        db,
        matchup_deck,
        matchup_pdf(
            matchup_block("Aggro", (+1, ANOTHOS), (+1, BALL)),
            matchup_block("Bravo", *SWAP),
        ),
    )
    skipped = views.matchup_import_view(staged, {0: HeroAnswer()}, {}, db, HERO)
    assert skipped.can_import
    wanted = views.matchup_import_view(staged, {0: HeroAnswer((HERO,))}, {}, db, HERO)
    assert not wanted.can_import


def test_nothing_new_to_import(
    session: Session,
    db: CardDatabase,
    matchup_deck: int,
    matchup_pdf: Callable[..., ParsedExports],
) -> None:
    staged = staged_import(session, db, matchup_deck, matchup_pdf())
    view = views.matchup_import_view(staged, {}, {}, db, HERO)
    assert view.nothing_new
    assert not view.can_import


def test_skipped_line_and_imported_message(
    session: Session,
    db: CardDatabase,
    matchup_deck: int,
    matchup_pdf: Callable[..., ParsedExports],
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    staged = staged_import(
        session,
        db,
        matchup_deck,
        matchup_pdf(matchup_block("Bravo", *SWAP), matchup_block("Aggro", *SWAP)),
    )
    result = confirm_matchup_import(
        session, db, staged, hero_answers={1: HeroAnswer()}, loadout_answers={}
    )
    session.commit()
    message = views.imported_message(result)
    assert message.startswith("Imported 1 matchup from Fabrary.")
    assert "Needs attention" not in message
    assert "note" not in message
    assert message.endswith("Skipped: Aggro.")
    rerun = staged_import(
        session, db, matchup_deck, matchup_pdf(matchup_block("Bravo", *SWAP))
    )
    (skipped,) = rerun.skipped
    assert views.skipped_line(skipped).startswith("Bravo: ")


def test_ready_row_carries_the_import_warnings(
    session: Session,
    db: CardDatabase,
    matchup_pdf: Callable[..., ParsedExports],
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    decklist = DeckList(
        HERO,
        db,
        main={SINK: 2, STEELBLADE: 2, BLOOD: 2, CardKey("Hala Goldenhelm"): 1},
        side_cards={SINK: 1},
        default_loadout={TALISHAR: 1},
        side_equipment={BALL: 1},
    )
    deck = repo.create_deck(
        session,
        name="Dori",
        deck_format=Format.CC,
        decklist=decklist,
        card_db_version="sample-1",
    )
    session.commit()
    assert deck.id is not None
    staged = staged_import(
        session,
        db,
        deck.id,
        matchup_pdf(
            matchup_block("Bravo", *SWAP, (+1, ANOTHOS)),
            matchup_block("Gravy Bones", *SWAP),
        ),
    )
    rows = views.ready_rows(staged)
    assert [bool(row.warnings) for row in rows] == [True, False]
    assert "left out" in rows[0].warnings[0]


def test_import_review_shows_tag_turn_order(
    session: Session,
    db: CardDatabase,
    matchup_deck: int,
    matchup_pdf: Callable[..., ParsedExports],
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    hero = CardKey("Gravy Bones, Shipwrecked Looter")
    staged = staged_import(
        session, db, matchup_deck, matchup_pdf(matchup_block("Gravy Bones", *SWAP))
    )
    tags = DeckTags().add_opponent_tag(hero, GO_SECOND)
    (row,) = views.ready_rows(staged, tags)
    assert row.turn_order == "second (tag)"
    (plain_row,) = views.ready_rows(staged)
    assert plain_row.turn_order == "deck default"
