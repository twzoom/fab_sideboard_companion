"""Tests for the screens' views of library data (``services/views/deck_views.py``)."""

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
from fab_sideboard_companion.changes.matchup_inbox import (
    AutoImportResult,
    SkippedName,
)
from fab_sideboard_companion.changes.sync_target import (
    NEW_DECK,
    OptionKind,
    SyncTarget,
    TargetOption,
)
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import EquipZone, Format, Pitch
from fab_sideboard_companion.domain.loadout import Loadout
from fab_sideboard_companion.domain.matchup import PlanKey
from fab_sideboard_companion.importers import parse_exports
from fab_sideboard_companion.importers.fabrary.pdf import (
    FabraryPdfExport,
)
from fab_sideboard_companion.services.views import deck_views
from fab_sideboard_companion.services.views.models import (
    EquipmentView,
    ItemChip,
    LoadoutAnswer,
    LoadoutLine,
    LoadoutPick,
    SlotRow,
    SplitRow,
    WornState,
)
from tests.factories import SAMPLE_CARDS_CSV, make_card

if TYPE_CHECKING:
    from collections.abc import Callable

    from fab_sideboard_companion.domain.decklist import ZoneCounts
    from fab_sideboard_companion.importers import ParsedExports
    from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup

HERO = CardKey("Dorinthea Ironsong")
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
    total, main, side = deck_views.deck_counts(decklist)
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
    _, main, side = deck_views.deck_counts(decklist)
    assert main.caption == "1 deck card + 1 equipment"
    assert side.caption == "1 deck card + 1 equipment card"


def test_demi_heroes_always_count_on_the_sideboard_side(db: CardDatabase) -> None:
    decklist = deck(db, main={SINK: 3}, demi_heroes={LEVIA: 1, ARAKNI: 1})
    total, main, side = deck_views.deck_counts(decklist)
    assert (main.value, side.value, total.value) == (3, 2, 5)
    assert side.caption == "0 deck cards + 0 equipment cards + 2 Demi-Heroes"


def test_spares_count_in_main(db: CardDatabase) -> None:
    """Main-deck equipment the slots can't hold still counts in Main Cards."""
    decklist = deck(db, main={SINK: 2}, default_loadout={BALL: 3})
    _, main, _ = deck_views.deck_counts(decklist)
    assert (main.value, main.caption) == (5, "2 deck cards + 3 equipment")


def test_count_line(db: CardDatabase) -> None:
    decklist = deck(db, main={SINK: 3}, side_cards={BLOOD: 1}, demi_heroes={LEVIA: 1})
    assert deck_views.count_line(decklist) == (
        "Main Cards: 3 (3 deck cards + 0 equipment) · Sideboard Cards: 2 (1 deck "
        "card + 0 equipment cards + 1 Demi-Hero) · Decklist: 5"
    )


# --- Decklist -------------------------------------------------------------------


def test_pitch_counts_run_by_pitch_then_equipment(db: CardDatabase) -> None:
    purple = make_card("Purple Test Card", Pitch.PURPLE, types=frozenset({"action"}))
    with_purple = CardDatabase(
        {card.key: card for card in db} | {purple.key: purple}, version=db.version
    )
    decklist = DeckList(
        HERO,
        with_purple,
        main={SINK: 3, STEELBLADE: 2, purple.key: 1},
        default_loadout={TALISHAR: 1, HEAD: 1},
        side_cards={BLOOD: 2},
        side_equipment={PARRY: 1},
    )
    assert deck_views.pitch_counts(decklist) == (0, 3, 2, 0, 1, 3)


def test_zone_lists_skip_empty_zones_and_add_icons(db: CardDatabase) -> None:
    decklist = deck(
        db,
        main={STEELBLADE: 2, SINK: 3},
        default_loadout={TALISHAR: 1},
        demi_heroes={LEVIA: 1},
    )
    zones = deck_views.zone_lists(decklist, db)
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
    assert deck_views.loadout_lines(loadout, db) == (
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
    lines = deck_views.loadout_lines(loadout, db)
    assert lines[0] == LoadoutLine("Hands", "hands", None)
    assert lines[-1] == LoadoutLine("Other", "modular", PLATING)


def test_no_pick_needed_without_overflow(db: CardDatabase) -> None:
    decklist = deck(db, main={SINK: 3}, default_loadout={PARRY: 1, BALL: 1})
    assert deck_views.loadout_pick(decklist, db, None) is None


def test_overflow_needs_a_choice(db: CardDatabase) -> None:
    decklist = deck(db, main={SINK: 3}, default_loadout={TALISHAR: 1, PARRY: 1})
    assert deck_views.loadout_pick(decklist, db, None) is LoadoutPick.OPEN
    (hands,) = deck_views.initial_worn(decklist, db, None).pending
    assert (hands.subject, hands.title) == ("hands", "Hands")
    assert hands.copies == {PARRY: 1, TALISHAR: 1}
    assert deck_views.loadout_pick(decklist, db, Counter({TALISHAR: 1})) is None
    assert (
        deck_views.loadout_pick(decklist, db, Counter({BALL: 1})) is LoadoutPick.STALE
    )


@pytest.mark.parametrize(
    ("pick", "reason"),
    [
        (LoadoutPick.OPEN, "and no default was picked"),
        (LoadoutPick.STALE, "and the saved choice no longer applies"),
    ],
)
def test_pick_reason(pick: LoadoutPick, reason: str) -> None:
    assert deck_views.pick_reason(pick) == reason


def overflowing(db: CardDatabase) -> DeckList:
    return deck(
        db,
        main={SINK: 3},
        default_loadout={TALISHAR: 1, PARRY: 1, CHEST: 1, CHEST_2: 1, HEAD: 1},
    )


# --- Split differences ------------------------------------------------------------


def test_split_differences_list_only_cards_placed_apart(db: CardDatabase) -> None:
    saved = deck(db, main={SINK: 3, BLOOD: 2}, default_loadout={TALISHAR: 1})
    other = deck(
        db,
        main={SINK: 2, BLOOD: 2},
        side_cards={SINK: 1},
        default_loadout={TALISHAR: 1},
    )
    assert deck_views.split_differences(saved, other) == (
        f"{SINK}: saved 3 main, 0 side · Fabrary 2 main, 1 side",
    )
    assert deck_views.split_differences(saved, saved) == ()


def test_option_caption(db: CardDatabase) -> None:
    approved = deck(db, main={SINK: 3})
    assert (
        deck_views.option_caption(diff(approved, approved))
        == "No changes to the decklist"
    )
    changed = deck(db, main={SINK: 2, BLOOD: 1}, side_cards={SINK: 1})
    assert deck_views.option_caption(diff(approved, changed)) == (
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
    cards = deck_views.split_rows(decklist, staged)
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
    assert deck_views.split_counts(decklist) == (3, 1)


def test_move_one_copy_to_sideboard() -> None:
    row = SplitRow(SINK, 3, 1)
    assert deck_views.move_one_copy(row, to_sideboard=True) == 2


def test_move_one_copy_to_main() -> None:
    row = SplitRow(SINK, 3, 1)
    assert deck_views.move_one_copy(row, to_sideboard=False) == 0


def test_move_beyond_bounds() -> None:
    with pytest.raises(ValueError, match="no copy in main"):
        deck_views.move_one_copy(SplitRow(SINK, 2, 2), to_sideboard=True)
    with pytest.raises(ValueError, match="no copy in the sideboard"):
        deck_views.move_one_copy(SplitRow(SINK, 2, 0), to_sideboard=False)


def test_row_differs_from_default() -> None:
    assert not SplitRow(SINK, 3, 1, 1).differs
    assert SplitRow(SINK, 3, 2, 1).differs
    assert SplitRow(SINK, 3, 0, 1).differs


def test_with_side_moves_copies_and_clamps(db: CardDatabase) -> None:
    decklist = deck(db, main={SINK: 3, BLOOD: 2}, side_cards={STEELBLADE: 1})
    moved = deck_views.with_side(decklist, db, 0, {SINK: 1, BLOOD: 9, STEELBLADE: -1})
    assert moved.main == Counter({SINK: 2, STEELBLADE: 1})
    assert moved.side_cards == Counter({SINK: 1, BLOOD: 2})
    assert moved.decklist_total == decklist.decklist_total


def test_with_side_edits_moves_deck_cards_only(db: CardDatabase) -> None:
    decklist = deck(db, main={SINK: 3}, default_loadout={TALISHAR: 1, PARRY: 1})
    edited = deck_views.with_side_edits(decklist, db, {SINK: 2, PARRY: 1})
    assert edited.side_cards == Counter({SINK: 2})
    assert edited.side_equipment == Counter()
    assert edited.default_loadout == Counter({TALISHAR: 1, PARRY: 1})
    assert deck_views.with_side_edits(decklist, db, {}) == decklist
    equipment = deck_views.with_side(decklist, db, 1, {PARRY: 1})
    assert equipment.side_equipment == Counter({PARRY: 1})


# --- Import ---------------------------------------------------------------------

SAMPLE_LEGALITY = Path(__file__).parents[2] / "fixtures" / "legality_sample.json"
TEXT = """Name: Test <deck>
Hero: Dorinthea Ironsong
Format: Classic Constructed

Arena cards
1x Talishar, the Lost Prince

Deck cards
3x Sink Below (red)
"""


def test_parsed_summary_of_a_card_list_txt(db: CardDatabase) -> None:
    summary = deck_views.parsed_summary(parse_exports(db, text=TEXT), db)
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
    summary = deck_views.parsed_summary(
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
    summary = deck_views.parsed_summary(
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
    summary = deck_views.parsed_summary(pdf_alone(db, None, tuple(Format)), db)
    assert summary.format_options == tuple(Format)
    assert summary.legal_formats == tuple(Format)
    assert summary.legal_titles == ("Classic Constructed, Silver Age and Living Legend")


def test_plural() -> None:
    assert deck_views.plural(1, "card", "cards") == "1 card"
    assert deck_views.plural(0, "card", "cards") == "0 cards"


@pytest.mark.parametrize("pair", [0, 1])
def test_pair_totals(db: CardDatabase, pair: int) -> None:
    decklist = deck(db, main={SINK: 1}, side_cards={SINK: 2}, side_equipment={PARRY: 1})
    expected = Counter({SINK: 3}) if pair == 0 else Counter({PARRY: 1})
    assert deck_views.pair_totals(decklist, pair) == expected


# --- Worn state --------------------------------------------------------------


def worn_deck(db: CardDatabase, **zones: Unpack[ZoneCounts]) -> DeckList:
    return deck(db, main={SINK: 3}, **zones)


def test_initial_worn_fitting_equipment(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={PARRY: 1, BALL: 1, HEAD: 1})
    state = deck_views.initial_worn(decklist, db, None)
    assert state == WornState({PARRY: 1, BALL: 1, HEAD: 1})


def test_initial_worn_overflow(db: CardDatabase) -> None:
    decklist = overflowing(db)
    state = deck_views.initial_worn(decklist, db, None)
    assert state.worn == {HEAD: 1}
    assert [(g.subject, g.title) for g in state.pending] == [
        ("chest", "Chest"),
        ("hands", "Hands"),
    ]
    assert state.pending[1].copies == {PARRY: 1, TALISHAR: 1}
    assert [g.title for g in deck_views.unanswered(state)] == ["Chest", "Hands"]


def test_initial_worn_kept_choice(db: CardDatabase) -> None:
    decklist = overflowing(db)
    kept = Counter({HEAD: 1, CHEST: 1, PARRY: 1})
    state = deck_views.initial_worn(decklist, db, kept)
    assert state == WornState(dict(kept))


@dataclasses.dataclass(frozen=True)
class Rows:
    """The loadout rows of one decklist, clicked like on the Deck tab."""

    decklist: DeckList
    db: CardDatabase

    def chip(
        self, state: WornState, group: str, key: CardKey, copy: int = 0
    ) -> ItemChip:
        """Return the chip of ``key`` in the row ``group``."""
        view = deck_views.equipment_view(self.decklist, self.db, state)
        found = row(view, group).chips
        return next(c for c in found if (c.key, c.copy) == (key, copy))

    def click(
        self, state: WornState, group: str, key: CardKey, copy: int = 0
    ) -> WornState:
        """Return ``state`` after clicking that chip."""
        found = self.chip(state, group, key, copy)
        return deck_views.toggle(state, group, found, self.decklist, self.db)


def test_toggle_wears_and_takes_off(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={PARRY: 1}, side_equipment={BALL: 1})
    state = Rows(decklist, db).click(WornState({PARRY: 1}), "Hands", BALL)
    assert state.worn == {PARRY: 1, BALL: 1}
    assert Rows(decklist, db).click(state, "Hands", BALL).worn == {PARRY: 1}


def test_toggle_zone_row_swaps_in_one_click(db: CardDatabase) -> None:
    decklist = overflowing(db)
    state = Rows(decklist, db).click(WornState({CHEST: 1, HEAD: 1}), "Chest", CHEST_2)
    assert state.worn == {CHEST_2: 1, HEAD: 1}
    assert Rows(decklist, db).click(state, "Chest", CHEST_2).worn == {HEAD: 1}


def test_toggle_hands_two_handed_replaces_everything(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={TALISHAR: 1}, side_equipment={PARRY: 1})
    state = Rows(decklist, db).click(WornState({TALISHAR: 1}), "Hands", PARRY)
    assert state.worn == {PARRY: 1}
    assert Rows(decklist, db).click(state, "Hands", TALISHAR).worn == {TALISHAR: 1}


def test_toggle_third_one_handed_drops_the_rightmost(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={BALL: 3})
    two = WornState({BALL: 2})
    with pytest.raises(ValueError, match="not in the deck"):
        deck_views.toggle(two, "Hands", ItemChip(PARRY, "", worn=False), decklist, db)
    assert Rows(decklist, db).click(two, "Hands", BALL, 2).worn == {BALL: 2}
    decklist = worn_deck(db, default_loadout={BALL: 2}, side_equipment={PARRY: 1})
    assert Rows(decklist, db).click(two, "Hands", PARRY).worn == {BALL: 1, PARRY: 1}


def test_toggle_unusable_item_raises(db: CardDatabase) -> None:
    decklist = DeckList(BOLFAR, db, main={SINK: 3}, side_equipment={BALL: 1})
    with pytest.raises(ValueError, match="can't be equipped"):
        Rows(decklist, db).click(WornState({}), "Hands", BALL)


def test_toggle_beyond_copies_raises(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={BALL: 1})
    stale = ItemChip(BALL, "", worn=False, copy=1)
    with pytest.raises(ValueError, match="worn already"):
        deck_views.toggle(WornState({BALL: 1}), "Hands", stale, decklist, db)


def test_toggle_modular_counts_down_and_keeps_slots(db: CardDatabase) -> None:
    decklist = DeckList(DASH, db, main={SINK: 3}, side_equipment={PLATING: 2})
    empty = WornState({})
    assert Rows(decklist, db).chip(empty, "Legs", PLATING).left == 2
    legs = Rows(decklist, db).click(empty, "Legs", PLATING)
    assert legs.zones == ((EquipZone.LEGS, PLATING),)
    assert Rows(decklist, db).chip(legs, "Legs", PLATING).worn
    assert Rows(decklist, db).chip(legs, "Head", PLATING).left == 1
    both = Rows(decklist, db).click(legs, "Head", PLATING)
    assert both.worn == {PLATING: 2}
    view = deck_views.equipment_view(decklist, db, both)
    assert [r.group for r in view.rows if r.chips] == ["Head", "Legs"]
    freed = Rows(decklist, db).click(both, "Legs", PLATING)
    assert freed.zones == ((EquipZone.HEAD, PLATING),)
    assert not Rows(decklist, db).chip(freed, "Chest", PLATING).worn


def test_toggle_over_a_modular_copy_unassigns_it(db: CardDatabase) -> None:
    decklist = DeckList(DASH, db, main={SINK: 3}, side_equipment={PLATING: 1, CHEST: 1})
    state = Rows(decklist, db).click(WornState({}), "Chest", PLATING)
    state = Rows(decklist, db).click(state, "Chest", CHEST)
    assert state.worn == {CHEST: 1}
    assert state.zones == ()
    assert not Rows(decklist, db).chip(state, "Arms", PLATING).worn


def test_answer_stores_only_chosen_modular_slots(db: CardDatabase) -> None:
    decklist = DeckList(DASH, db, main={SINK: 3}, side_equipment={PLATING: 1})
    head = Rows(decklist, db).click(WornState({}), "Head", PLATING)
    assert answer(decklist, db, head).zones == ()
    legs = Rows(decklist, db).click(WornState({}), "Legs", PLATING)
    assert answer(decklist, db, legs).zones == ((EquipZone.LEGS, PLATING),)
    assert not deck_views.same_worn(head, legs, db)
    kept = deck_views.initial_worn(
        answer(decklist, db, legs).decklist, db, None, answer(decklist, db, legs).zones
    )
    assert deck_views.same_worn(kept, legs, db)


def test_toggle_answers_and_reopens_pending_group(db: CardDatabase) -> None:
    decklist = overflowing(db)
    state = deck_views.leave_empty(deck_views.initial_worn(decklist, db, None), "hands")
    assert state.left_empty == {"hands"}
    state = Rows(decklist, db).click(state, "Hands", TALISHAR)
    assert state.left_empty == frozenset()
    assert [g.subject for g in deck_views.unanswered(state)] == ["chest"]
    state = Rows(decklist, db).click(state, "Hands", TALISHAR)
    assert [g.subject for g in deck_views.unanswered(state)] == ["chest", "hands"]


def test_leave_empty_answers_group(db: CardDatabase) -> None:
    decklist = overflowing(db)
    state = deck_views.initial_worn(decklist, db, None)
    state = deck_views.leave_empty(deck_views.leave_empty(state, "chest"), "hands")
    assert deck_views.unanswered(state) == ()
    with pytest.raises(ValueError, match="no pending group"):
        deck_views.leave_empty(state, "legs")
    worn = Rows(decklist, db).click(
        WornState({}, pending=state.pending), "Chest", CHEST
    )
    with pytest.raises(ValueError, match="take off"):
        deck_views.leave_empty(worn, "chest")


def answer(
    decklist: DeckList,
    db: CardDatabase,
    state: WornState,
    kept: Counter[CardKey] | None = None,
) -> LoadoutAnswer:
    return deck_views.loadout_answer(decklist, db, state, kept)


def test_answer_wear_side_item_moves_one_copy_to_main(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={PARRY: 1}, side_equipment={BALL: 2})
    state = Rows(decklist, db).click(WornState({PARRY: 1}), "Hands", BALL)
    result = answer(decklist, db, state)
    assert result.ready
    assert result.decklist.default_loadout == Counter({PARRY: 1, BALL: 1})
    assert result.decklist.side_equipment == Counter({BALL: 1})
    assert result.decklist.main == decklist.main


def test_answer_take_off_moved_item_restores_side(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={PARRY: 1}, side_equipment={BALL: 1})
    state = Rows(decklist, db).click(WornState({PARRY: 1}), "Hands", BALL)
    result = answer(decklist, db, Rows(decklist, db).click(state, "Hands", BALL))
    assert result.decklist == decklist
    assert result.choice is None


def test_answer_take_off_main_item_stays_spare(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={PARRY: 1, BALL: 1})
    state = Rows(decklist, db).click(
        deck_views.initial_worn(decklist, db, None), "Hands", BALL
    )
    result = answer(decklist, db, state)
    assert result.decklist.default_loadout == Counter({PARRY: 1, BALL: 1})
    assert result.decklist.side_equipment == Counter()
    assert result.choice == {PARRY: 1}


def test_answer_choice_none_when_default(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={PARRY: 1, HEAD: 1})
    result = answer(decklist, db, deck_views.initial_worn(decklist, db, None))
    assert result.ready
    assert result.choice is None


def test_answer_choice_when_deviating(db: CardDatabase) -> None:
    decklist = overflowing(db)
    state = deck_views.initial_worn(decklist, db, None)
    state = Rows(decklist, db).click(state, "Chest", CHEST_2)
    result = answer(decklist, db, Rows(decklist, db).click(state, "Hands", TALISHAR))
    assert result.ready
    assert result.choice == {HEAD: 1, CHEST_2: 1, TALISHAR: 1}
    assert result.decklist == decklist


def test_answer_choice_with_kept_choice(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={PARRY: 1})
    state = deck_views.initial_worn(decklist, db, None)
    assert answer(decklist, db, state, Counter({PARRY: 1})).choice == {PARRY: 1}


def test_answer_blocks_pending_and_nothing_worn(db: CardDatabase) -> None:
    decklist = overflowing(db)
    result = answer(decklist, db, deck_views.initial_worn(decklist, db, None))
    assert not result.ready
    assert result.missing == ("Chest", "Hands")
    assert result.choice is None
    empty = worn_deck(db, side_equipment={BALL: 1})
    nothing = answer(empty, db, deck_views.initial_worn(empty, db, None))
    assert nothing.problems == {"loadout": deck_views.NOTHING_EQUIPPED}
    assert not nothing.ready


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
DASH = CardKey("Dash, Inventor Extraordinaire")


def row(view: EquipmentView, group: str) -> SlotRow:
    return next(r for r in view.rows if r.group == group)


def shown(view: EquipmentView, group: str) -> list[tuple[CardKey, int, bool]]:
    return [(c.key, c.copy, c.worn) for c in row(view, group).chips]


def test_equipment_view_hands_one_chip_per_copy(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={BOW: 1, QUIVER: 1})
    view = deck_views.equipment_view(decklist, db, WornState({BOW: 1, QUIVER: 1}))
    assert [r.group for r in view.rows] == ["Hands", "Head", "Chest", "Arms", "Legs"]
    hands = row(view, "Hands")
    assert [(c.key, c.note) for c in hands.chips] == [(BOW, "2H"), (QUIVER, "")]
    decklist = worn_deck(db, default_loadout={BALL: 1}, side_equipment={BALL: 1})
    view = deck_views.equipment_view(decklist, db, WornState({BALL: 1}))
    assert shown(view, "Hands") == [(BALL, 0, True), (BALL, 1, False)]


def test_equipment_view_zone_rows_one_chip_per_card(db: CardDatabase) -> None:
    decklist = worn_deck(db, default_loadout={HEAD: 2}, side_equipment={CHEST: 1})
    view = deck_views.equipment_view(decklist, db, WornState({HEAD: 1}))
    assert shown(view, "Head") == [(HEAD, 0, True)]
    assert shown(view, "Chest") == [(CHEST, 0, False)]
    assert shown(view, "Legs") == []


def test_equipment_view_unusable_items_carry_the_reason(db: CardDatabase) -> None:
    """A card-pool misfit (a Brute weapon) and a slot-rule misfit (Bolfar's hands)."""
    decklist = DeckList(
        BOLFAR,
        db,
        main={SINK: 3},
        default_loadout={HEAD: 1},
        side_equipment={BALL: 1, ANOTHOS: 1},
    )
    view = deck_views.equipment_view(decklist, db, WornState({HEAD: 1}))
    assert [(c.key, c.reason) for c in row(view, "Hands").chips] == [
        (ANOTHOS, f"doesn't fit {BOLFAR}"),
        (BALL, f"doesn't fit {BOLFAR}"),
    ]
    worn = deck_views.equipment_view(decklist, db, WornState({BALL: 1}))
    assert row(worn, "Hands").chips[1].reason == ""


def test_equipment_view_modular_in_every_zone_not_hands(db: CardDatabase) -> None:
    blaster = CardKey("Teklo Blaster")
    decklist = DeckList(
        DASH, db, main={SINK: 3}, side_equipment={PLATING: 1, blaster: 1}
    )
    view = deck_views.equipment_view(decklist, db, WornState({}))
    assert [c.key for c in row(view, "Hands").chips] == [blaster]
    for group in ("Head", "Chest", "Arms", "Legs"):
        assert [(c.key, c.left) for c in row(view, group).chips] == [(PLATING, 0)]


def test_equipment_view_pending_group_row(db: CardDatabase) -> None:
    decklist = overflowing(db)
    state = deck_views.initial_worn(decklist, db, None)
    view = deck_views.equipment_view(decklist, db, state)
    assert [r.group for r in view.rows if r.pending] == ["Hands", "Chest"]
    assert row(view, "Chest").leave_empty == "chest"
    assert row(view, "Head").leave_empty == ""
    assert [g.subject for g in view.open_groups] == ["chest", "hands"]
    left = deck_views.equipment_view(
        decklist, db, deck_views.leave_empty(state, "chest")
    )
    assert row(left, "Chest").left_empty
    assert not row(left, "Chest").pending


# --- Modified times ------------------------------------------------------------

ZONE = timezone(timedelta(hours=2))
NOW = datetime(2026, 11, 21, 15, 0, tzinfo=ZONE)


def test_format_modified_today_yesterday_and_dated() -> None:
    def shown(moment: datetime) -> str:
        return deck_views.format_modified(moment, now=NOW, zone=ZONE)

    assert shown(datetime(2026, 11, 21, 14, 5, tzinfo=ZONE)) == "today, 14:05"
    assert shown(datetime(2026, 11, 20, 22, 30, tzinfo=ZONE)) == "yesterday, 22:30"
    assert shown(datetime(2026, 11, 18, 9, 12, tzinfo=ZONE)) == "18 Nov 2026, 09:12"
    assert shown(datetime(2026, 1, 2, 20, 41, tzinfo=ZONE)) == "2 Jan 2026, 20:41"
    # Stored UTC, shown in the zone: 23:30 UTC on the 20th is 01:30 on the 21st.
    assert shown(datetime(2026, 11, 20, 23, 30, tzinfo=UTC)) == "today, 01:30"
    # "Today" is decided in the zone too.
    late = datetime(2026, 11, 21, 23, 30, tzinfo=UTC)  # already the 22nd at +02:00
    assert deck_views.format_modified(late, now=late, zone=ZONE) == "today, 01:30"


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
    assert deck_views.option_label(plain, now=NOW, zone=ZONE) == (
        "Kano Blitz test (Classic Constructed) · modified 30 Oct 2026, 18:02"
    )
    assert deck_views.option_label(linked, now=NOW, zone=ZONE) == (
        "Kano Aggro (Classic Constructed) · same link · modified today, 14:05"
    )
    assert deck_views.option_label(TargetOption(OptionKind.NEW, NEW_DECK), now=NOW) == (
        "New deck"
    )


# --- Matchup import -------------------------------------------------------------

SWAP = ((+1, SINK), (-1, BLOOD))


def test_matchup_line_marks_fat_decks_in_cc(
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    block = matchup_block("Bravo", *SWAP, note="Hit first.", size=64)
    line = deck_views.matchup_line(block, Format.CC)
    assert line.cards == "64 (fat deck) cards"
    assert line.changes == ((1, SINK), (-1, BLOOD))
    assert line.note == "Hit first."
    assert deck_views.matchup_line(block, Format.SAGE).cards == "64 cards"
    sixty = matchup_block("X", size=60)
    assert deck_views.matchup_line(sixty, Format.CC).cards == "60 cards"
    assert deck_views.matchup_line(block, Format.LL).cards == "64 (fat deck) cards"
    assert deck_views.matchup_line(sixty, Format.LL).cards == "60 cards"


def test_matchups_message_tells_imported_and_skipped() -> None:
    result = AutoImportResult(
        created=(PlanKey(CardKey("Bravo, Star of the Show")),),
        skipped=(SkippedName("Oldhim", (), "skipped by you before"),),
    )
    assert deck_views.matchups_message(result) == (
        "Fabrary matchups: 1 imported, 1 skipped."
        " Imported: Bravo, Star of the Show."
        " Skipped: Oldhim (skipped by you before)."
    )
    assert deck_views.matchups_message(AutoImportResult()) == (
        "Fabrary matchups: nothing new to import."
    )


def test_equipment_view_pending_modular_and_zone_groups(db: CardDatabase) -> None:
    """An item of a zone group waits for its row; "modular" has none."""
    dissolver = CardKey("Adaptive Dissolver")
    decklist = DeckList(
        DASH,
        db,
        main={SINK: 3},
        default_loadout={HEAD: 1, CHEST: 1, CHEST_2: 1, PLATING: 3, dissolver: 1},
    )
    state = deck_views.initial_worn(decklist, db, None)
    view = deck_views.equipment_view(decklist, db, state)
    subjects = {g.subject for g in view.open_groups}
    assert {"chest", "modular"} <= subjects
    chest = {c.key: c.waits for c in row(view, "Chest").chips}
    assert chest[CHEST] == chest[CHEST_2] == "chest"
    assert chest[dissolver] == "modular"
    legs = row(view, "Legs")
    assert legs.pending
    assert legs.leave_empty == ""


def test_toggle_moves_an_automatically_placed_modular(db: CardDatabase) -> None:
    """Owner decision: only a copy the user put there comes off."""
    decklist = DeckList(
        DASH, db, main={SINK: 3}, default_loadout={PLATING: 1}, side_equipment={HEAD: 1}
    )
    state = deck_views.initial_worn(decklist, db, None)
    assert Rows(decklist, db).chip(state, "Head", PLATING).worn
    moved = Rows(decklist, db).click(state, "Head", HEAD)
    assert moved.worn == {HEAD: 1, PLATING: 1}
    assert moved.zones == ((EquipZone.CHEST, PLATING),)
    assert moved.chosen == ()


def test_toggle_takes_off_an_automatic_modular_without_a_free_slot(
    db: CardDatabase,
) -> None:
    arms = CardKey("Aether Bindings of the Third Age")
    legs = CardKey("Achilles Accelerator")
    decklist = DeckList(
        DASH,
        db,
        main={SINK: 3},
        default_loadout={CHEST: 1, arms: 1, legs: 1, PLATING: 1},
        side_equipment={HEAD: 1},
    )
    state = deck_views.initial_worn(decklist, db, None)
    result = Rows(decklist, db).click(state, "Head", HEAD)
    assert PLATING not in result.worn
