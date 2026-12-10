"""Tests for the sheet view model (``pdf/sheet.py``)."""

import datetime as dt
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import (
    EquipZone,
    Format,
    HandUse,
    MatchupStatus,
    Pitch,
    PlanKind,
    TurnOrder,
)
from fab_sideboard_companion.domain.hero_names import HeroNamer, HeroNicknames
from fab_sideboard_companion.domain.icons import icon_for
from fab_sideboard_companion.domain.loadout import Loadout
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.tags import CORE, GO_FIRST, DeckTags
from fab_sideboard_companion.domain.targets import name_target
from fab_sideboard_companion.engine.config import Configuration
from fab_sideboard_companion.engine.deck_resolution import MatchupResult
from fab_sideboard_companion.engine.matchup import ResolvedMatchup
from fab_sideboard_companion.pdf.sheet import (
    MatchupSheet,
    SheetLine,
    TagStat,
    build_sheets,
    percent,
)
from tests.factories import (
    FILLERS,
    LOADOUT_HEAD,
    SIDE_FILLERS,
    SPARE_HEAD,
    cc_legal_heroes,
    clean_card_db,
    make_card,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

TODAY = dt.date(2026, 11, 28)
HERO = CardKey("Bravo, Star of the Show")
RED_A, RED_B = FILLERS[:2]
RED_SIDE = SIDE_FILLERS[0]
ANOTHOS = CardKey("Anothos")
TEKLO_HEAD = CardKey("Teklo Base Head")
EVO = CardKey("Evo Battery Pack", Pitch.YELLOW)

STAT_HERO = CardKey("Stat Hero")
GO_RED = CardKey("Go", Pitch.RED)
GO_BLUE = CardKey("Go", Pitch.BLUE)
PLAIN = CardKey("Plain", Pitch.RED)
GO_PACK = CardKey("Go Pack", Pitch.YELLOW)
GO_HELM = CardKey("Go Helm")
VOID_HELM = CardKey("Void Helm")
BARRIER_ROBE = CardKey("Barrier Robe")
GO_DEMI = CardKey("Go Demi")


@pytest.fixture
def cards(card_db: CardDatabase) -> CardDatabase:
    return clean_card_db(card_db)


def deck(
    counts: Mapping[CardKey, int], loadout: Loadout | None = None
) -> Configuration:
    return Configuration(counts, loadout or Loadout())


def result(
    matchup: Matchup | None = None,
    *,
    start: Configuration | None = None,
    now: Configuration | None = None,
    status: MatchupStatus = MatchupStatus.READY,
    tags: DeckTags | None = None,
) -> MatchupResult:
    """Build a result by hand (the engine is not involved)."""
    start = start or deck({})
    return MatchupResult(
        matchup or Matchup(hero=HERO),
        ResolvedMatchup(now or start, ()),
        (),
        status,
        start,
        tags or DeckTags(),
    )


def sheet(
    found: MatchupResult, cards: CardDatabase, default: TurnOrder = TurnOrder.FIRST
) -> MatchupSheet:
    (only,) = build_sheets([found], deck_default=default, cards=cards)
    return only


def test_illegal_and_banned_heroes_print() -> None:
    """Owner decision: only archiving leaves a matchup off the PDF."""
    heroes = [
        make_card(name, Pitch.WHITE, types=frozenset({"hero"}), **extra)
        for name, extra in (
            ("Zed", {}),
            ("alpha", {}),
            ("Beta", {}),
            ("Illegal", {"legality": {Format.CC: False}}),
            ("Banned", {"banned": {Format.CC: True}}),
        )
    ]
    db = CardDatabase({card.key: card for card in heroes})
    sheets = build_sheets(
        [result(Matchup(hero=card.key)) for card in heroes],
        deck_default=TurnOrder.FIRST,
        cards=db,
    )
    assert [found.hero for found in sheets] == [
        "alpha",
        "Banned",
        "Beta",
        "Illegal",
        "Zed",
    ]


def _named(
    names: tuple[str, ...], nicknames: Mapping[str, str] | None = None
) -> tuple[str, ...]:
    """Return the headings of matchups against ``names``, labeled by a namer."""
    heroes = [make_card(name, Pitch.WHITE, types=frozenset({"hero"})) for name in names]
    namer = None
    if nicknames is not None:
        namer = HeroNamer(heroes, HeroNicknames(nicknames), TODAY)
    sheets = build_sheets(
        [result(Matchup(hero=card.key)) for card in heroes],
        deck_default=TurnOrder.FIRST,
        cards=CardDatabase({card.key: card for card in heroes}),
        names=namer,
    )
    return tuple(found.hero for found in sheets)


def test_sheet_heading_uses_label() -> None:
    heroes = ("Azalea, Ace", "Bravo, Showstopper", "Bravo, Star", "Kano, Adept")
    assert _named(heroes, {"Kano, Adept": "Wizard"}) == (
        "Azalea",
        "Bravo, Showstopper",
        "Bravo, Star",
        "Wizard",
    )


def test_sheets_sorted_by_label() -> None:
    heroes = ("Azalea, Ace", "Dash, Inventor", "Kano, Adept")
    nicknames = {"Azalea, Ace": "zed", "Kano, Adept": "Bolt"}
    assert _named(heroes, nicknames) == ("Bolt", "Dash", "zed")


def test_without_namer_full_names() -> None:
    heroes = ("Kano, Adept", "Azalea, Ace")
    assert _named(heroes) == ("Azalea, Ace", "Kano, Adept")


def test_sheet_changes_and_equipment(cards: CardDatabase) -> None:
    start = deck({RED_A: 3, RED_B: 3}, Loadout(head=LOADOUT_HEAD))
    now = deck({RED_A: 1, RED_B: 3, RED_SIDE: 2}, Loadout(head=SPARE_HEAD))
    found = sheet(result(start=start, now=now), cards)
    assert found.cards_in == (SheetLine(2, RED_SIDE, ""),)
    assert found.cards_out == (SheetLine(2, RED_A, ""),)
    assert found.equipment_in == (SheetLine(1, SPARE_HEAD, "head"),)
    assert found.equipment_out == (SheetLine(1, LOADOUT_HEAD, "head"),)
    assert found.has_changes
    assert not sheet(result(start=start), cards).has_changes


def test_sheet_icons(cards: CardDatabase) -> None:
    now = deck({EVO: 2, RED_A: 1}, Loadout(head=TEKLO_HEAD, hands=(ANOTHOS, ANOTHOS)))
    assert cards.get(EVO).is_deck_equipment
    found = sheet(result(now=now, start=deck({})), cards)
    assert found.equipment_in == (
        SheetLine(2, ANOTHOS, "hammer"),
        SheetLine(1, TEKLO_HEAD, "head"),
    )
    evo_icon = icon_for(cards.get(EVO))
    assert evo_icon
    assert found.cards_in == (SheetLine(2, EVO, evo_icon), SheetLine(1, RED_A, ""))


def test_sheet_equipment_weapons_first_then_by_slot() -> None:
    hero = make_card(HERO.name, Pitch.WHITE, types=frozenset({"hero"}))
    helm = make_card(
        "Alpha Helm",
        Pitch.WHITE,
        types=frozenset({"equipment", "head"}),
        equip_zone=EquipZone.HEAD,
    )
    shield = make_card(
        "Mid Shield",
        Pitch.WHITE,
        types=frozenset({"equipment", "off-hand"}),
        hand_use=HandUse.OFF_HAND,
    )
    sword = make_card(
        "Zeta Sword",
        Pitch.WHITE,
        types=frozenset({"weapon", "sword", "1h"}),
        hand_use=HandUse.ONE_HANDED,
    )
    db = CardDatabase({card.key: card for card in (hero, helm, shield, sword)})
    loadout = Loadout(head=helm.key, hands=(sword.key, shield.key))
    found = sheet(result(start=deck({}, loadout), now=deck({})), db)
    assert [line.key for line in found.equipment_out] == [
        sword.key,
        shield.key,
        helm.key,
    ]


def test_sheet_turn_order_uses_deck_default(cards: CardDatabase) -> None:
    unset = sheet(result(), cards, TurnOrder.SECOND)
    assert unset.turn_order is TurnOrder.SECOND
    own = result(Matchup(hero=HERO, turn_order=TurnOrder.FIRST))
    assert sheet(own, cards, TurnOrder.SECOND).turn_order is TurnOrder.FIRST


@pytest.mark.parametrize(
    ("fmt", "count", "fat"),
    [
        (Format.CC, 60, False),
        (Format.CC, 61, False),
        (Format.CC, 60, True),
        (Format.SAGE, 40, False),
        (Format.SAGE, 40, True),
        (Format.SAGE, 39, False),
        (Format.SAGE, 41, False),
    ],
)
def test_sheet_deck_size_is_always_the_match_deck_count(
    cards: CardDatabase, fmt: Format, count: int, *, fat: bool
) -> None:
    hero = cards.get(HERO).model_copy(
        update={"legality": {Format.CC: True, Format.SAGE: True}}
    )
    db = CardDatabase({card.key: card for card in cards} | {HERO: hero})
    found = result(Matchup(hero=HERO, fat_deck=fat), start=deck({RED_A: count}))
    (only,) = build_sheets([found], deck_default=TurnOrder.FIRST, cards=db)
    assert only.deck_size == count == found.resolved.config.match_deck_count


def test_only_archived_matchups_are_left_out() -> None:
    heroes = [
        make_card(name, Pitch.WHITE, types=frozenset({"hero"}), **extra)
        for name, extra in (
            ("Zed", {"banned": {Format.CC: True}}),
            ("Fine", {}),
            ("Beta", {"legality": {Format.CC: False}, "living_legend": True}),
        )
    ]
    db = CardDatabase({card.key: card for card in heroes})
    results = [
        result(Matchup(hero=card.key, archived=card.key.name == "Zed"))
        for card in heroes
    ]
    sheets = build_sheets(results, deck_default=TurnOrder.FIRST, cards=db)
    assert [found.hero for found in sheets] == ["Beta", "Fine"]


def test_sheet_marks_needs_attention(cards: CardDatabase) -> None:
    assert not sheet(result(), cards).needs_attention
    flagged = result(status=MatchupStatus.NEEDS_ATTENTION)
    assert sheet(flagged, cards).needs_attention


@pytest.mark.parametrize("note", ["one\nlines", "  padded ", " \n ", ""])
def test_sheet_has_the_matchups_note(cards: CardDatabase, note: str) -> None:
    assert sheet(result(Matchup(hero=HERO, note=note)), cards).note == note


@pytest.fixture
def stat_cards() -> CardDatabase:
    """Return a hero, deck cards, equipment and a Demi-Hero with keywords."""
    action = frozenset({"action"})
    go = frozenset({"go-again"})
    head = frozenset({"equipment", "head"})
    loud = go | {"arcane-barrier-5"}
    made = [
        make_card(
            STAT_HERO.name, Pitch.WHITE, types=frozenset({"hero"}), keywords=loud
        ),
        make_card(GO_RED.name, GO_RED.pitch, types=action, keywords=loud),
        make_card(GO_BLUE.name, GO_BLUE.pitch, types=action, keywords=go),
        make_card(PLAIN.name, PLAIN.pitch, types=action),
        make_card(
            GO_PACK.name,
            GO_PACK.pitch,
            types=frozenset({"action", "equipment"}),
            keywords=go,
        ),
        make_card(
            GO_HELM.name,
            Pitch.WHITE,
            types=head,
            keywords=go | {"arcane-barrier-1"},
        ),
        make_card(
            VOID_HELM.name,
            Pitch.WHITE,
            types=head,
            keywords=frozenset({"arcane-barrier-2", "spellvoid-x"}),
        ),
        make_card(
            BARRIER_ROBE.name,
            Pitch.WHITE,
            types=frozenset({"equipment", "chest"}),
            keywords=frozenset({"arcane-barrier-1"}),
        ),
        make_card(
            GO_DEMI.name, Pitch.WHITE, types=frozenset({"demi-hero"}), keywords=loud
        ),
    ]
    return CardDatabase({card.key: card for card in made})


def stat_sheet(
    db: CardDatabase,
    stat_tags: tuple[str, ...],
    counts: Mapping[CardKey, int],
    loadout: Loadout | None = None,
    *,
    tags: DeckTags | None = None,
) -> MatchupSheet:
    found = result(Matchup(hero=STAT_HERO), now=deck(counts, loadout), tags=tags)
    (only,) = build_sheets(
        [found],
        deck_default=TurnOrder.FIRST,
        cards=db,
        stat_tags=stat_tags,
    )
    return only


def counted(found: MatchupSheet) -> list[tuple[str, int, int | None]]:
    return [(stat.label, stat.count, stat.percent) for stat in found.stats]


def test_stats_count_copies_in_match_deck(stat_cards: CardDatabase) -> None:
    tag = ("kw:go-again",)
    before = stat_sheet(stat_cards, tag, {GO_RED: 3, PLAIN: 7})
    assert counted(before) == [("go again", 3, 30)]
    # The deck-equipment card counts; the equipped helm, like the hero and the
    # Demi-Hero in the card data, is not in the match deck.
    swapped = stat_sheet(
        stat_cards,
        tag,
        {GO_RED: 3, GO_BLUE: 2, GO_PACK: 1, PLAIN: 4},
        Loadout(head=GO_HELM),
    )
    assert swapped.stats == (TagStat("go again", 6, 60),)


def test_stats_use_role_and_core_tags(stat_cards: CardDatabase) -> None:
    tags = DeckTags().add_role_tag(PLAIN, "finisher").lock(GO_RED).lock(PLAIN)
    found = stat_sheet(
        stat_cards, ("finisher", CORE), {GO_RED: 1, GO_BLUE: 1, PLAIN: 2}, tags=tags
    )
    assert counted(found) == [("finisher", 2, 50), (CORE, 3, 75)]


def test_stats_percent_of_fat_deck_size(stat_cards: CardDatabase) -> None:
    found = stat_sheet(stat_cards, ("kw:go-again",), {GO_RED: 16, PLAIN: 48})
    assert found.deck_size == 64
    assert counted(found) == [("go again", 16, 25)]


def test_stats_zero_for_missing_tag(stat_cards: CardDatabase) -> None:
    found = stat_sheet(stat_cards, ("gone", "kw:go-again"), {PLAIN: 3})
    assert counted(found) == [("gone", 0, 0), ("go again", 0, 0)]


def test_stats_keep_list_order(stat_cards: CardDatabase) -> None:
    order = ("pitch:1", "kw:spellvoid", "kw:go-again", "type:action")
    found = stat_sheet(stat_cards, order, {GO_RED: 1})
    labels = [stat.label for stat in found.stats]
    assert labels == ["red", "spellvoid", "go again", "action"]
    assert stat_sheet(stat_cards, (), {GO_RED: 1}).stats == ()


@pytest.mark.parametrize(
    ("count", "size", "expected"),
    [(1, 60, 2), (1, 200, 1), (18, 60, 30), (1, 3, 33), (60, 60, 100), (0, 0, 0)],
)
def test_percent_rounds_half_up(count: int, size: int, expected: int) -> None:
    assert percent(count, size) == expected


def test_stats_total_over_equipped_loadout_only(stat_cards: CardDatabase) -> None:
    tags = ("kw:arcane-barrier", "kw:spellvoid")
    # The hero, the deck card and the unequipped ``VOID_HELM`` add nothing.
    default = Loadout(head=GO_HELM, chest=BARRIER_ROBE)
    before = stat_sheet(stat_cards, tags, {GO_RED: 3}, default)
    assert before.stats == (
        TagStat("arcane barrier", 2, None),
        TagStat("spellvoid", 0, None),
    )
    swapped = Loadout(head=VOID_HELM, chest=BARRIER_ROBE)
    after = stat_sheet(stat_cards, tags, {GO_RED: 3}, swapped)
    assert after.stats == (
        TagStat("arcane barrier", 3, None),
        TagStat("spellvoid", 0, None, 1),
    )


def test_gone_hero_prints(cards: CardDatabase) -> None:
    gone = Matchup(hero=CardKey("Gone Hero"))
    kept = Matchup(hero=HERO)
    results = [result(gone), result(kept)]
    legal = cc_legal_heroes(cards, HERO.name)
    sheets = build_sheets(results, deck_default=TurnOrder.FIRST, cards=legal)
    assert [found.hero for found in sheets] == [HERO.name, "Gone Hero"]


def test_archived_not_printed() -> None:
    hero = make_card("Archived Hero", Pitch.WHITE, types=frozenset({"hero"}))
    db = CardDatabase({hero.key: hero})
    found = [
        result(Matchup(hero=hero.key, archived=True), status=MatchupStatus.ARCHIVED)
    ]
    assert build_sheets(found, deck_default=TurnOrder.FIRST, cards=db) == ()


def test_restored_matchup_prints_again() -> None:
    hero = make_card("Back Again", Pitch.WHITE, types=frozenset({"hero"}))
    db = CardDatabase({hero.key: hero})
    found = [result(Matchup(hero=hero.key))]
    sheets = build_sheets(found, deck_default=TurnOrder.FIRST, cards=db)
    assert [s.hero for s in sheets] == ["Back Again"]


def test_turn_order_from_tag(cards: CardDatabase) -> None:
    tags = DeckTags().add_opponent_tag(HERO, GO_FIRST)
    tagged = sheet(result(tags=tags), cards, TurnOrder.SECOND)
    assert tagged.turn_order is TurnOrder.FIRST
    own = result(Matchup(hero=HERO, turn_order=TurnOrder.SECOND), tags=tags)
    assert sheet(own, cards, TurnOrder.FIRST).turn_order is TurnOrder.SECOND


def test_variant_sheets(cards: CardDatabase) -> None:
    found = [
        result(Matchup(hero=HERO, kind=PlanKind.CUSTOM, variant_name="Fatigue")),
        result(Matchup(hero=HERO, kind=PlanKind.FIRST)),
        result(Matchup(hero=HERO)),
    ]
    sheets = build_sheets(found, deck_default=TurnOrder.SECOND, cards=cards)
    assert [(s.hero, s.preference) for s in sheets] == [
        (HERO.name, False),
        (f"{HERO.name} — Going first", True),
        (f"{HERO.name} — Fatigue", False),
    ]
    assert {s.turn_order for s in sheets} == {TurnOrder.SECOND}


@pytest.mark.parametrize("with_namer", [False, True])
def test_target_sheets_mix_by_title_with_a_marker(*, with_namer: bool) -> None:
    heroes = [
        make_card(name, Pitch.WHITE, types=frozenset({"hero"}))
        for name in ("Azalea", "Kano")
    ]
    wizard = CardKey("@class:wizard")
    keys = [wizard, CardKey("@tag:Aggro"), *(card.key for card in heroes)]
    matchups = [Matchup(hero=key) for key in keys]
    matchups.append(Matchup(hero=wizard, kind=PlanKind.FIRST))
    results = [result(matchup) for matchup in matchups]
    db = CardDatabase({card.key: card for card in heroes})
    namer = HeroNamer(heroes, HeroNicknames({}), TODAY) if with_namer else None
    sheets = build_sheets(results, deck_default=TurnOrder.FIRST, cards=db, names=namer)
    assert [(s.hero, s.marker) for s in sheets] == [
        ("Aggro", "tag"),
        ("Azalea", ""),
        ("Kano", ""),
        ("Wizard", "class"),
        ("Wizard — Going first", "class"),
    ]


def test_matchup_without_a_hero_prints() -> None:
    """Under its Fabrary name, with no marker, like Fabrary's own print."""
    nameless = Matchup(hero=CardKey(name_target("Fatigue: slow").name))
    (sheet,) = build_sheets(
        [result(nameless)],
        deck_default=TurnOrder.FIRST,
        cards=CardDatabase({}),
    )
    assert (sheet.hero, sheet.marker) == ("Fatigue: slow", "")
