"""Tests for mapping Fabrary matchup names to heroes and drafting their rules."""

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import (
    Format,
    Pitch,
    PlanKind,
    TurnOrder,
)
from fab_sideboard_companion.domain.hero_names import (
    DEFAULT_HERO_ALIASES,
    HeroAliases,
)
from fab_sideboard_companion.domain.loadout import DerivedLoadout, derive_default
from fab_sideboard_companion.domain.matchup import (
    MAX_VARIANT_NAME_LENGTH,
    Matchup,
    PlanKey,
)
from fab_sideboard_companion.domain.rule_pairs import ItemKind, check_pairs, kind_of
from fab_sideboard_companion.domain.rules import (
    MAX_NAME_LENGTH,
    HeroScope,
    Line,
    Rule,
    Side,
    new_rule_id,
)
from fab_sideboard_companion.importers.fabrary.deck import (
    deck_from_exports,
)
from fab_sideboard_companion.importers.fabrary.matchups import (
    DraftDeck,
    HeroMapping,
    ListedHero,
    ListProblem,
    MatchupDraft,
    PlanGuess,
    draft_matchup,
    map_matchup_names,
    read_plan,
    rule_name,
    suggest_plan,
    suggest_target,
)
from fab_sideboard_companion.importers.fabrary.pdf import (
    ChangeAction,
    FabraryMatchup,
    MatchupChange,
    PdfTurnOrder,
)
from fab_sideboard_companion.importers.fabrary.text import parse_text_export
from tests.factories import cut, deck_swap, make_card, put, swap_lines

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from fab_sideboard_companion.domain.cards import Card
    from fab_sideboard_companion.domain.loadout import LoadoutChoice
    from tests.importers.conftest import PdfExport

HERO_NAMES = (
    "Betsy, Skin in the Game",
    "Dorinthea Ironsong",
    "Arakni, Huntsman",
    "Arakni, Marionette",
    "Kayo, Armed and Dangerous",
    "Olé, the Matador",
)
HEROES = tuple(make_card(name, Pitch.WHITE) for name in HERO_NAMES)


NO_ALIASES = HeroAliases({})


def key(name: str) -> CardKey:
    return CardKey(name)


def plain(name: str) -> PlanKey:
    return PlanKey(CardKey(name))


def map_names(
    names: Sequence[str],
    heroes: Sequence[Card],
    aliases: HeroAliases = NO_ALIASES,
) -> HeroMapping:
    return map_matchup_names(names, heroes, aliases=aliases)


def suggest(
    name: str,
    heroes: Sequence[Card],
    every: Sequence[Card] = (),
    aliases: HeroAliases = NO_ALIASES,
) -> PlanGuess:
    return suggest_plan(name, heroes, every, aliases=aliases)


def test_full_name_maps() -> None:
    mapping = map_names(
        ["Dorinthea Ironsong", "Arakni, Huntsman", "Betsy, Skin in the Game"], HEROES
    )
    assert mapping == HeroMapping(
        mapped=(
            (0, plain("Dorinthea Ironsong")),
            (1, plain("Arakni, Huntsman")),
            (2, plain("Betsy, Skin in the Game")),
        ),
    )


def test_unique_moniker_maps() -> None:
    mapping = map_names(["Betsy", "Kayo"], HEROES)
    assert mapping.mapped == (
        (0, plain("Betsy, Skin in the Game")),
        (1, plain("Kayo, Armed and Dangerous")),
    )
    assert mapping.unmapped == ()


def test_shared_moniker_asked() -> None:
    """Two heroes are "Arakni": neither gets it."""
    mapping = map_names(["Arakni", "Betsy"], HEROES)
    assert mapping.mapped == ((1, plain("Betsy, Skin in the Game")),)
    assert mapping.unmapped == (0,)


def test_unique_first_word_maps() -> None:
    """Owner decision: a first word only one hero has maps ("Zyggy")."""
    heroes = (*HEROES, make_card("Zyggy Starlight", Pitch.WHITE))
    mapping = map_names(["Dorinthea", "zyggy", "Skin"], heroes)
    assert mapping.mapped == (
        (0, plain("Dorinthea Ironsong")),
        (1, plain("Zyggy Starlight")),
    )
    assert mapping.unmapped == (2,)


def test_shared_first_word_asked() -> None:
    """Two heroes starting with "Dorinthea": the word is asked, full names map."""
    heroes = (*HEROES, make_card("Dorinthea, Quicksilver Prodigy", Pitch.WHITE))
    mapping = map_names(["Dorinthea", "Dorinthea Ironsong"], heroes)
    assert mapping == HeroMapping(
        mapped=((1, plain("Dorinthea Ironsong")),), unmapped=(0,)
    )


def test_archetype_and_custom_asked() -> None:
    names = ["Aggro", "Aggro???", "Fai and Cindra, Draconic"]
    assert map_names(names, HEROES) == HeroMapping(unmapped=(0, 1, 2))


@pytest.mark.parametrize(
    "names",
    [
        ["Betsy", "Betsy, Skin in the Game"],
        ["Betsy", "Betsy"],
        ["Kayo", "kayo"],
    ],
)
def test_two_names_one_hero_both_asked(names: list[str]) -> None:
    mapping = map_names(["Dorinthea Ironsong", *names], HEROES)
    plan = map_names([names[0]], HEROES).mapped[0][1]
    assert mapping == HeroMapping(
        mapped=((0, plain("Dorinthea Ironsong")),),
        unmapped=(1, 2),
        shared=((1, plan), (2, plan)),
    )


MARIONETTE = key("Arakni, Marionette")


def test_map_names_by_alias() -> None:
    aliases = DEFAULT_HERO_ALIASES
    mapping = map_names(["Mario: Anthony"], HEROES, aliases)
    assert mapping.mapped == ((0, PlanKey(MARIONETTE, PlanKind.CUSTOM, "Anthony")),)
    assert map_names(["Mario: Anthony"], HEROES) == HeroMapping(unmapped=(0,))


def test_map_names_by_plan_slot() -> None:
    names = ["Mario: Anthony", "Mario: John Z", "Mario: Luke"]
    mapping = map_names(names, HEROES, DEFAULT_HERO_ALIASES)
    assert [plan.name for _, plan in mapping.mapped] == ["Anthony", "John Z", "Luke"]
    assert mapping.unmapped == ()
    twice = map_names(["Mario", "Mario matchup"], HEROES, DEFAULT_HERO_ALIASES)
    plan = PlanKey(MARIONETTE)
    assert twice == HeroMapping(unmapped=(0, 1), shared=((0, plan), (1, plan)))


def test_map_names_turn_order_and_targets() -> None:
    heroes = (
        *HEROES,
        make_card("Kano", Pitch.WHITE, classes=frozenset({"wizard"})),
    )
    mapping = map_names(
        ["Dorinthea first", "Wizard 2nd", "Wizard: Peter", "Aggro", "Betsy go 1st"],
        heroes,
    )
    assert mapping.mapped == (
        (0, PlanKey(key("Dorinthea Ironsong"), PlanKind.FIRST)),
        (1, PlanKey(key("@class:wizard"), PlanKind.SECOND)),
        (2, PlanKey(key("@class:wizard"), PlanKind.CUSTOM, "Peter")),
        (4, PlanKey(key("Betsy, Skin in the Game"), PlanKind.FIRST)),
    )
    assert mapping.unmapped == (3,)


def test_map_names_rest_not_exact() -> None:
    long = "y" * (MAX_VARIANT_NAME_LENGTH + 1)
    heroes = (*HEROES, make_card("Kano", Pitch.WHITE, classes=frozenset({"wizard"})))
    names = [f"Dorinthea {long}", f"Wizard {long}", "Dorinthea's deck", "Betsy first?"]
    assert map_names(names, heroes) == HeroMapping(unmapped=(0, 1, 2, 3))


def test_the_alone_names_no_hero() -> None:
    heroes = (*HEROES, make_card("The Librarian, Magister of History", Pitch.WHITE))
    assert map_names(["The mirror"], heroes) == HeroMapping(unmapped=(0,))


def test_loose_name_match() -> None:
    """Case, accents, quotes and dashes don't matter, for full names and monikers."""
    names = ["dorinthea-ironsong", "OLE", "'Betsy'", "arakni,  HUNTSMAN"]
    assert map_names(names, HEROES).mapped == (
        (0, plain("Dorinthea Ironsong")),
        (1, plain("Olé, the Matador")),
        (2, plain("Betsy, Skin in the Game")),
        (3, plain("Arakni, Huntsman")),
    )


def test_same_loose_full_name_asked() -> None:
    """Two heroes whose names match loosely: neither wins."""
    twins = (make_card("Olé", Pitch.WHITE), make_card("Ole", Pitch.WHITE))
    assert map_names(["Ole", "olé"], twins) == HeroMapping(unmapped=(0, 1))


def test_no_heroes_maps_nothing() -> None:
    assert map_names(["Betsy"], ()) == HeroMapping(unmapped=(0,))


ASKED = frozenset(
    {
        "Aggro",
        "Fai and Cindra, Draconic",
        # No CC-legal hero has these first words.
        "Kassai",
        "Dash IO",
        # A Living Legend: not CC legal.
        "Arakni, Marionette",
    }
)
MAPPED = {
    "Arakni, Huntsman": "Arakni, Huntsman",
    "Betsy": "Betsy, Skin in the Game",
    "Fang": "Fang, Dracai of Blades",
    "Gravy Bones": "Gravy Bones, Shipwrecked Looter",
    "Hala": "Hala, Bladesaint of the Vow",
    "Ira": "Ira, Scarlet Revenger",
    "Katsu": "Katsu, the Wanderer",
    "Marlynn": "Marlynn, Treasure Hunter",
    "Oscilio": "Oscilio, Forked Continuum",
    "Rhinar": "Rhinar, Reckless Rampage",
    "Valda": "Valda, Seismic Impact",
    "Vynnset": "Vynnset, Iron Maiden",
    # First words.
    "Zyggy": "Zyggy Starlight",
    "Jarl": "Jarl Vetreiði",
    "Lyath": "Lyath Goldmane, Vile Savant",
    # Different plans of one hero.
    "Cindra First": "Cindra, Dracai of Retribution",
    "Cindra 2nd": "Cindra, Dracai of Retribution",
}
"""Deck 1's names that map against the card data."""


@pytest.mark.slow
def test_deck1_mapping(
    pdf_card_db: CardDatabase, pdf_export: PdfExport, deck1_pdf_path: Path
) -> None:
    names = [matchup.name for matchup in pdf_export(deck1_pdf_path).matchups]
    assert ASKED | MAPPED.keys() <= set(names)
    heroes = pdf_card_db.heroes(Format.CC)
    mapping = map_names(names, heroes)
    asked = {names[index] for index in mapping.unmapped}
    mapped = {names[index]: plan.hero.name for index, plan in mapping.mapped}
    assert asked >= ASKED
    # A mapped hero may leave CC (a Living Legend) and be asked; never another hero.
    assert {name: hero for name, hero in MAPPED.items() if name in mapped} == mapped
    still_legal = {hero.key.name for hero in heroes}
    assert {name for name, hero in MAPPED.items() if hero in still_legal} <= set(mapped)
    assert set(mapped) | asked == set(names)


# --- Drafting one matchup ------------------------------------------------------

HERO = CardKey("Dorinthea Ironsong")
OPPONENT = CardKey("Kano")
HEAD = CardKey("Teklo Base Head")
HEAD_B = CardKey("Second Head")
HEAD_C = CardKey("Third Head")
CHEST = CardKey("Alluvion Constellas")
ARMS = CardKey("Aether Bindings of the Third Age")
LEGS = CardKey("Achilles Accelerator")
PLATING = CardKey("Adaptive Plating")  # modular
PLATING_B = CardKey("Adaptable Plating")  # modular, a copy of Adaptive Plating
PLATING_Z = CardKey("Zeta Plating")  # modular, a copy of Adaptive Plating
ANOTHOS = CardKey("Anothos")  # 2H
TALISHAR = CardKey("Talishar, the Lost Prince")  # 2H
BALL_BREAKER = CardKey("Ball Breaker")  # 1H
LANTERN = CardKey("Arcane Lantern")  # off-hand
SINK = CardKey("Sink Below", Pitch.RED)
BLOOD = CardKey("Blood on Her Hands", Pitch.YELLOW)
STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)


@pytest.fixture
def draft_db(card_db: CardDatabase) -> CardDatabase:
    """Return the sample cards plus copies of Teklo Base Head and Adaptive Plating."""
    head, plating = card_db.get(HEAD), card_db.get(PLATING)
    extra = {key: head.model_copy(update={"key": key}) for key in (HEAD_B, HEAD_C)}
    extra |= {
        key: plating.model_copy(update={"key": key}) for key in (PLATING_B, PLATING_Z)
    }
    return CardDatabase({card.key: card for card in card_db} | extra)


def change(delta: int, key: CardKey) -> MatchupChange:
    """Return a ``+Nx``/``-Nx`` change line."""
    action = ChangeAction.ADD if delta > 0 else ChangeAction.REMOVE
    return MatchupChange(key=key, count=abs(delta), action=action)


def fabrary_matchup(
    *changes: MatchupChange,
    name: str = "Kano",
    size: int = 60,
    turn_order: PdfTurnOrder = PdfTurnOrder.NO_PREFERENCE,
    note: str = "",
) -> FabraryMatchup:
    """Return a resolved matchup block."""
    return FabraryMatchup(
        name=name, turn_order=turn_order, deck_size=size, changes=changes, note=note
    )


def draft_deck(
    cards: CardDatabase,
    main_equipment: Mapping[CardKey, int],
    side_equipment: Mapping[CardKey, int] | None = None,
    *,
    choice: LoadoutChoice | None = None,
    hero: CardKey = HERO,
) -> DraftDeck:
    """Return a deck of Sink Below and Blood on Her Hands with this equipment."""
    decklist = DeckList(
        hero,
        cards,
        main={SINK: 3},
        default_loadout=main_equipment,
        side_cards={BLOOD: 2},
        side_equipment=side_equipment or {},
    )
    derived = derive_default(main_equipment, cards, hero, choice)
    assert isinstance(derived, DerivedLoadout), derived
    return DraftDeck(decklist, derived.loadout, cards, Format.CC)


def drafted(deck: DraftDeck, *changes: MatchupChange) -> MatchupDraft:
    """Draft a matchup."""
    return draft_matchup(fabrary_matchup(*changes), deck)


def round_trips(draft: MatchupDraft) -> Rule:
    """Return the draft's rule, checking it survives its JSON form."""
    rule = draft.rule(OPPONENT, new_rule_id())
    assert rule is not None
    assert Rule.from_json(rule.to_json()) == rule
    return rule


@pytest.mark.slow
@pytest.mark.parametrize("default_head", ["Balance of Justice", "Crown of Providence"])
def test_matchup_loadout_from_pool(
    pinned_card_db: CardDatabase, default_head: str
) -> None:
    """The issue's three examples, on Deck 1's real equipment."""
    providence = CardKey("Crown of Providence")
    balance = CardKey("Balance of Justice")
    reflection = CardKey("Crown of Reflection")
    gesture = CardKey("Calming Gesture")
    deck = draft_deck(
        pinned_card_db,
        {providence: 1, balance: 1, gesture: 1},
        {reflection: 1},
        choice={CardKey(default_head): 1, gesture: 1},
        hero=CardKey("Zyggy Starlight"),
    )
    betsy = drafted(deck, change(-1, balance))
    if default_head == providence.name:
        assert betsy.lines == ()
    else:
        assert betsy.lines == swap_lines(balance, providence)
    # Emptying the arms has no item to swap with: left out, with a warning.
    dash = drafted(deck, change(-1, gesture))
    assert dash.lines == ()
    assert [w for w in dash.warnings if str(gesture) in w]
    oscilio = drafted(deck, change(+1, reflection))
    assert oscilio.lines == swap_lines(CardKey(default_head), reflection)
    round_trips(oscilio)


def test_hands_setup_pairs_what_it_can(draft_db: CardDatabase) -> None:
    deck = draft_deck(draft_db, {ANOTHOS: 1}, {BALL_BREAKER: 1, LANTERN: 1})
    lines = (change(+1, BALL_BREAKER), change(+1, LANTERN))
    draft = drafted(deck, change(-1, ANOTHOS), *lines)
    # One weapon takes the Anothos' place; the off-hand has nothing to swap with.
    assert draft.lines == swap_lines(ANOTHOS, BALL_BREAKER)
    assert [w for w in draft.warnings if str(LANTERN) in w]
    # Without the cut the pool holds both: the same pairing.
    draft = drafted(deck, *lines)
    assert draft.lines == swap_lines(ANOTHOS, BALL_BREAKER)
    round_trips(draft)


def test_added_2h_weapon_replaces_the_default(draft_db: CardDatabase) -> None:
    deck = draft_deck(draft_db, {ANOTHOS: 1, HEAD: 1}, {TALISHAR: 1})
    draft = drafted(deck, change(+1, TALISHAR))
    assert draft.lines == swap_lines(ANOTHOS, TALISHAR)


def test_default_items_kept_when_nothing_is_added(draft_db: CardDatabase) -> None:
    """The default's saved hands stay when a line elsewhere reopens the choice."""
    deck = draft_deck(
        draft_db,
        {ANOTHOS: 1, BALL_BREAKER: 1, LANTERN: 1, HEAD: 1},
        {HEAD_B: 1},
        choice={BALL_BREAKER: 1, LANTERN: 1, HEAD: 1},
    )
    draft = drafted(deck, change(-1, HEAD), change(+1, HEAD_B))
    assert draft.lines == swap_lines(HEAD, HEAD_B)


@dataclass(frozen=True)
class OpenSlot:
    """A deck, a matchup leaving a slot open, and what it wears instead."""

    main: dict[CardKey, int]
    side: dict[CardKey, int]
    changes: tuple[MatchupChange, ...]
    swap: tuple[CardKey, CardKey]
    warning: str


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            OpenSlot(
                {HEAD: 1, CHEST: 1},
                {HEAD_B: 1, HEAD_C: 1},
                (change(+1, HEAD_C), change(+1, HEAD_B)),
                (HEAD, HEAD_B),
                "head: several items fit (Second Head, Third Head); picked Second Head",
            ),
            id="two added for one zone",
        ),
        pytest.param(
            OpenSlot(
                {HEAD: 1, HEAD_B: 1, HEAD_C: 1, CHEST: 1},
                {},
                (change(-1, HEAD),),
                (HEAD, HEAD_B),
                "head: several items fit (Second Head, Third Head); picked Second Head",
            ),
            id="refill after a cut",
        ),
        pytest.param(
            OpenSlot(
                {HEAD: 1, CHEST: 1, ARMS: 1, LEGS: 1},
                {PLATING: 1},
                (change(+1, PLATING),),
                (HEAD, PLATING),  # the zone piece last by name makes room
                f"modular: not every item fits ({LEGS}, {PLATING}, {ARMS}, {CHEST}, "
                f"{HEAD}); left out {HEAD}",
            ),
            id="modular, the added item first",
        ),
        pytest.param(
            OpenSlot(
                {HEAD: 1, CHEST: 1, PLATING: 1, PLATING_B: 1},
                {PLATING_Z: 1},
                (change(+1, PLATING_Z),),
                (PLATING, PLATING_Z),  # the zone pieces stay; a kept modular item goes
                f"modular: not every item fits ({PLATING_B}, {PLATING}, {CHEST}, "
                f"{HEAD}, {PLATING_Z}); left out {PLATING}",
            ),
            id="modular, kept zone pieces before kept modular items",
        ),
        pytest.param(
            OpenSlot(
                {ANOTHOS: 1},
                {TALISHAR: 1, BALL_BREAKER: 1},
                (change(+1, TALISHAR), change(+1, BALL_BREAKER)),
                (ANOTHOS, BALL_BREAKER),
                f"hands: several setups fit ({BALL_BREAKER}, {TALISHAR}); picked "
                f"{BALL_BREAKER}",
            ),
            id="hands tie",
        ),
    ],
)
def test_open_slot_is_picked(draft_db: CardDatabase, case: OpenSlot) -> None:
    """Several fitting items: an added one first, then by name and pitch (owner decision)."""
    choice = {key: 1 for key in case.main if key not in {HEAD_B, HEAD_C}}
    deck = draft_deck(draft_db, case.main, case.side, choice=choice)
    draft = drafted(deck, *case.changes)
    assert draft.lines == swap_lines(*case.swap)
    assert case.warning in draft.warnings


def test_slot_the_default_left_empty_stays_empty(draft_db: CardDatabase) -> None:
    """A saved default leaving the legs out keeps them out (Deck 1's Greaves)."""
    deck = draft_deck(
        draft_db,
        {HEAD: 1, HEAD_B: 1, CHEST: 1, LEGS: 1},
        choice={HEAD: 1, CHEST: 1},
    )
    draft = drafted(deck, change(-1, HEAD))
    assert draft.lines == swap_lines(HEAD, HEAD_B)
    # Cutting an unworn spare changes nothing.
    assert drafted(deck, change(-1, HEAD_B)).lines == ()


def test_added_item_for_an_empty_slot_is_left_out(draft_db: CardDatabase) -> None:
    """Filling a slot has nothing to swap with: left out, with a warning."""
    deck = draft_deck(draft_db, {HEAD: 1, CHEST: 1}, {LEGS: 1}, choice={HEAD: 1})
    draft = drafted(deck, change(+1, LEGS))
    assert draft.lines == ()
    assert [w for w in draft.warnings if str(LEGS) in w]


def test_zone_piece_takes_the_place_of_a_modular_item(draft_db: CardDatabase) -> None:
    """An added legs piece pushes out the modular item that sat in the legs."""
    deck = draft_deck(draft_db, {HEAD: 1, CHEST: 1, ARMS: 1, PLATING: 1}, {LEGS: 1})
    assert deck.default.modular == (PLATING,)
    draft = drafted(deck, change(+1, LEGS))
    assert draft.lines == swap_lines(PLATING, LEGS)
    round_trips(draft)


def test_no_loadout_action_when_unchanged(draft_db: CardDatabase) -> None:
    # A saved choice leaves the chest out; deck-card lines touch no equipment.
    deck = draft_deck(draft_db, {HEAD: 1, CHEST: 1}, {HEAD_B: 1}, choice={HEAD: 1})
    draft = drafted(deck, change(-1, SINK), change(+1, BLOOD))
    assert draft.lines == (
        cut(SINK),
        put(BLOOD),
    )
    # An equipment add and cut that cancel out leave no pool line either.
    assert drafted(deck, change(+1, HEAD_B), change(-1, HEAD_B)).lines == ()
    # Cutting an unworn spare head: the default head stays worn.
    deck = draft_deck(
        draft_db, {HEAD: 1, HEAD_B: 1, CHEST: 1}, choice={HEAD: 1, CHEST: 1}
    )
    assert drafted(deck, change(-1, HEAD_B)).lines == ()
    nothing = drafted(deck)
    assert nothing.lines == ()
    assert nothing.rule(OPPONENT, new_rule_id()) is None


def test_deck_card_lines_one_swap(draft_db: CardDatabase) -> None:
    deck = draft_deck(draft_db, {HEAD: 1})
    draft = drafted(deck, change(-3, SINK), change(+1, BLOOD), change(+1, SINK))
    assert draft.lines == (
        cut(SINK, 2),
        put(BLOOD),
    )
    rule = round_trips(draft)
    assert rule.scope == HeroScope(hero=OPPONENT)
    assert (rule.priority, rule.name, rule.condition) == (0, "Kano", None)


def test_missing_card_line_left_out_with_warning(draft_db: CardDatabase) -> None:
    """Owner decision: a card no longer in the decklist is left out."""
    deck = draft_deck(draft_db, {HEAD: 1})
    lines = (change(-1, SINK), change(+1, BLOOD), change(-1, STEELBLADE))
    draft = drafted(deck, *lines, change(+1, LANTERN))
    assert draft.lines == (
        cut(SINK),
        put(BLOOD),
    )
    assert draft.warnings == (
        f"-1x {STEELBLADE}: {STEELBLADE} is no longer in the decklist; left out",
        f"+1x {LANTERN}: {LANTERN} is no longer in the decklist; left out",
    )
    matchup = draft.matchup(OPPONENT)
    assert matchup.import_warnings == draft.warnings
    assert matchup.fabrary_name == "Kano"


def test_cut_beyond_main_reduced_with_warning(draft_db: CardDatabase) -> None:
    deck = draft_deck(draft_db, {HEAD: 1}, {HEAD_B: 1})
    draft = drafted(deck, change(-4, SINK), change(+2, BLOOD), change(-1, HEAD_B))
    assert draft.lines == (
        cut(SINK, 3),
        put(BLOOD, 2),
    )
    assert draft.warnings == (
        f"-4x {SINK}: main has only 3; cuts 3 instead",
        f"-1x {HEAD_B}: main has no {HEAD_B}; left out",
    )


def test_add_beyond_sideboard_reduced_with_warning(draft_db: CardDatabase) -> None:
    deck = draft_deck(draft_db, {ANOTHOS: 1}, {LANTERN: 1, BALL_BREAKER: 1})
    lines = (change(+3, BLOOD), change(-1, ANOTHOS), change(+2, LANTERN))
    draft = drafted(deck, *lines, change(+1, BALL_BREAKER))
    assert set(draft.lines) == {
        *deck_swap({}, {BLOOD: 2}),
        *swap_lines(ANOTHOS, BALL_BREAKER),
    }
    assert draft.warnings[:2] == (
        f"+3x {BLOOD}: the sideboard has only 2; adds 2 instead",
        f"+2x {LANTERN}: the sideboard has only 1; adds 1 instead",
    )
    assert [w for w in draft.warnings[2:] if str(LANTERN) in w]
    assert drafted(deck, change(+1, BLOOD)).warnings == ()


def test_modular_item_swaps_with_a_zone_piece(draft_db: CardDatabase) -> None:
    deck = draft_deck(draft_db, {HEAD: 1}, {PLATING: 1})
    swapped = drafted(deck, change(-1, HEAD), change(+1, PLATING))
    assert swapped.lines == swap_lines(HEAD, PLATING)
    round_trips(swapped)
    # Wearing a spare modular item fills a slot: nothing to swap with.
    spare = drafted(deck, change(+1, PLATING))
    assert spare.lines == ()
    assert [w for w in spare.warnings if str(PLATING) in w]


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        (PdfTurnOrder.FIRST, TurnOrder.FIRST),
        (PdfTurnOrder.SECOND, TurnOrder.SECOND),
        (PdfTurnOrder.NO_PREFERENCE, None),
    ],
)
def test_turn_order_imported(
    draft_db: CardDatabase, written: PdfTurnOrder, expected: TurnOrder | None
) -> None:
    deck = draft_deck(draft_db, {})
    draft = draft_matchup(fabrary_matchup(turn_order=written), deck)
    assert isinstance(draft, MatchupDraft)
    assert draft.turn_order is expected
    assert draft.matchup(OPPONENT).turn_order is expected


@pytest.mark.parametrize(
    ("fmt", "size", "fat"),
    [
        (Format.CC, 61, True),
        (Format.CC, 60, False),
        (Format.SAGE, 61, False),
        (Format.LL, 61, True),
        (Format.LL, 60, False),
    ],
)
def test_fat_deck_marked(
    draft_db: CardDatabase, fmt: Format, size: int, *, fat: bool
) -> None:
    deck = replace(draft_deck(draft_db, {}), fmt=fmt)
    draft = draft_matchup(fabrary_matchup(size=size), deck)
    assert isinstance(draft, MatchupDraft)
    assert draft.fat_deck is fat
    assert draft.matchup(OPPONENT).fat_deck is fat


def test_note_goes_to_the_note(draft_db: CardDatabase) -> None:
    note = "Keep Sink Below for the second turn. Mulligan aggressively."
    draft = draft_matchup(fabrary_matchup(note=note), draft_deck(draft_db, {}))
    assert isinstance(draft, MatchupDraft)
    assert draft.matchup(OPPONENT) == Matchup(
        hero=OPPONENT, note=note, fabrary_name="Kano"
    )


def test_rule_name_cut(draft_db: CardDatabase) -> None:
    name = "Kano " + "x" * 50 + " the tail end"
    assert len(name) == 68
    deck = draft_deck(draft_db, {})
    matchup = fabrary_matchup(change(+1, BLOOD), name=f"  {name} ")
    draft = draft_matchup(matchup, deck)
    assert isinstance(draft, MatchupDraft)
    rule = round_trips(draft)
    assert rule.name == name[: MAX_NAME_LENGTH - 1] + "\N{HORIZONTAL ELLIPSIS}"
    assert len(rule.name) == MAX_NAME_LENGTH
    # The cut never leaves a space before the dots; blank names give no name.
    assert rule_name("a" * 58 + " bcd") == "a" * 58 + "\N{HORIZONTAL ELLIPSIS}"
    assert rule_name("   ") is None


@pytest.mark.slow
@pytest.mark.parametrize("default_head", ["Balance of Justice", "Crown of Providence"])
def test_deck1_matchups_drafted(
    pdf_card_db: CardDatabase,
    pdf_export: PdfExport,
    deck1_pdf_path: Path,
    deck1_text: str,
    default_head: str,
) -> None:
    """Every Deck 1 matchup drafts against a default that leaves the Greaves out."""
    imported = deck_from_exports(
        pdf_card_db, text=parse_text_export(deck1_text), pdf=pdf_export(deck1_pdf_path)
    )
    decklist = imported.decklist
    assert imported.format is not None
    refractor, iris = CardKey("Reality Refractor"), CardKey("Iris of Reality")
    choice = {
        CardKey(default_head): 1,
        refractor: 1,
        CardKey("Calming Gesture"): 1,
        CardKey("Fyendal's Spring Tunic"): 1,
    }
    derived = derive_default(
        decklist.default_loadout, pdf_card_db, decklist.hero, choice
    )
    assert isinstance(derived, DerivedLoadout), derived
    assert derived.loadout.legs is None
    deck = DraftDeck(decklist, derived.loadout, pdf_card_db, imported.format)
    drafts: dict[str, MatchupDraft] = {}
    for matchup in imported.matchups:
        draft = draft_matchup(matchup, deck)
        assert isinstance(draft, MatchupDraft), draft
        drafts[matchup.name] = draft
        if (rule := draft.rule(OPPONENT, new_rule_id())) is not None:
            assert Rule.from_json(rule.to_json()) == rule
            check_pairs(rule, pdf_card_db)  # the import writes only paired swaps

    def loadout_lines(name: str) -> tuple[Line, ...]:
        return tuple(
            line
            for line in drafts[name].lines
            if line.key is not None
            and kind_of(line.key, pdf_card_db) is not ItemKind.DECK
        )

    def added(name: str) -> set[CardKey]:
        return {
            line.key
            for line in loadout_lines(name)
            if line.side is Side.ADD and line.key
        }

    providence = CardKey("Crown of Providence")
    assert added("Betsy") == (
        set() if default_head == providence.name else {providence}
    )
    assert CardKey("Crown of Reflection") in added("Oscilio")
    assert added("Gravy Bones") == {iris}
    # Only swaps are written: every added item replaces a removed one.
    for name in drafts:
        for line in loadout_lines(name):
            assert (line.replaces is not None) == (line.side is Side.ADD), name
    # The default leaves the legs empty, so a legs piece has nothing to swap
    # with: left out, with a warning.
    footsteps = CardKey("Phantasmal Footsteps")
    for name, draft in drafts.items():
        assert footsteps not in added(name), name
        warned = any(str(footsteps) in w for w in draft.warnings)
        assert warned == (name in {"Dash IO", "Vynnset"}), name


@pytest.mark.parametrize(
    ("name", "kind", "variant"),
    [
        ("Dorinthea", PlanKind.PLAIN, ""),
        ("Dorinthea Ironsong - Matchup", PlanKind.PLAIN, ""),
        ("Dorinthea First", PlanKind.FIRST, ""),
        ("dorinthea (going 1st)", PlanKind.FIRST, ""),
        ("Dorinthea go 2nd", PlanKind.SECOND, ""),
        ("Dorinthea: 1st", PlanKind.FIRST, ""),
        ("Dorinthea 2nd", PlanKind.SECOND, ""),
        ("Dorinthea \N{EN DASH} Go Second", PlanKind.SECOND, ""),
        ("Dorinthea [fatigue build]", PlanKind.CUSTOM, "fatigue build"),
        ("Dorinthea (a) (b)", PlanKind.CUSTOM, "(a) (b)"),
        ("Dorinthea " + "y" * 60, PlanKind.CUSTOM, "y" * 40),
    ],
)
def test_suggest_plan(name: str, kind: PlanKind, variant: str) -> None:
    guess = suggest(name, HEROES)
    assert (guess.heroes, guess.kind, guess.name) == (
        (key("Dorinthea Ironsong"),),
        kind,
        variant,
    )


@pytest.mark.parametrize("name", ["Aggro", "Dorintheas", ""])
def test_suggest_plan_without_a_hero(name: str) -> None:
    guess = suggest(name, HEROES)
    assert (guess.heroes, guess.kind, guess.name) == ((), PlanKind.PLAIN, "")


def test_suggest_plan_shared_short_name() -> None:
    """Two heroes are "Arakni": no hero, the plan from the rest, both candidates."""
    guess = suggest("Arakni: Peter", HEROES)
    assert guess.heroes == ()
    assert (guess.kind, guess.name, guess.exact) == (PlanKind.CUSTOM, "Peter", True)
    assert guess.listed == (
        ListedHero(
            "Arakni",
            problem=ListProblem.SHARED,
            candidates=(key("Arakni, Huntsman"), key("Arakni, Marionette")),
        ),
    )
    assert suggest("Arakni first", HEROES).kind is PlanKind.FIRST


def test_suggest_plan_by_alias() -> None:
    aliases = DEFAULT_HERO_ALIASES
    guess = suggest("Mario: Anthony", HEROES, aliases=aliases)
    assert guess.heroes == (key("Arakni, Marionette"),)
    assert (guess.kind, guess.name, guess.exact) == (PlanKind.CUSTOM, "Anthony", True)
    assert suggest("Mario: Anthony", HEROES).heroes == ()


def test_a_full_name_beats_a_alias_beats_a_short_name() -> None:
    heroes = (*HEROES, make_card("Mario", Pitch.WHITE))
    aliases = HeroAliases.selecting({"Arakni, Huntsman": "Betsy"})
    assert suggest("Mario", heroes, aliases=DEFAULT_HERO_ALIASES).heroes == (
        key("Mario"),
    )
    assert suggest("Betsy", HEROES, aliases=aliases).heroes == (
        key("Arakni, Huntsman"),
    )


@pytest.mark.parametrize(
    ("name", "guess"),
    [
        ("Dorinthea: Anthony", "Anthony"),
        ("Dorinthea", "Dorinthea"),
        ("Dorinthea " + "y" * 60, "y" * 40),
        ("Arakni: Peter", "Peter"),
        ("Aggro list", "Aggro list"),
        ("Aggro " + "y" * 60, ("Aggro " + "y" * 60)[:40]),
        ("Betsy and Dorinthea, Draconic", "Draconic"),
        (" - ", ""),
    ],
)
def test_suggest_plan_custom_guess(name: str, guess: str) -> None:
    assert suggest(name, HEROES, HEROES).name_guess == guess


@pytest.mark.parametrize(
    ("name", "tags", "found"),
    [
        ("Wizard", (), ("@class:wizard", PlanKind.PLAIN)),
        ("lightning (first)", (), ("@talent:lightning", PlanKind.FIRST)),
        ("Aggro???", (), ("@tag:Aggro", PlanKind.PLAIN)),
        ("Fatigue??? 2nd", (), ("@tag:Fatigue", PlanKind.SECOND)),
        ("midrange", ("MidRange",), ("@tag:MidRange", PlanKind.PLAIN)),
        ("Aggro", ("aggro", "Aggro"), ("@tag:Aggro", PlanKind.PLAIN)),
        ("AGGRO", ("aggro", "Aggro"), None),
        ("Go wide first", ("go wide",), ("@tag:go wide", PlanKind.FIRST)),
        ("arcane first", ("arcane first",), ("@tag:arcane first", PlanKind.PLAIN)),
        ("Light Aggro", (), None),
        ("Wizard stuff", (), None),
        ("Go first", ("Go first",), None),
        ("???", (), None),
    ],
)
def test_suggest_target(
    name: str, tags: tuple[str, ...], found: tuple[str, PlanKind] | None
) -> None:
    heroes = [
        make_card("Kano", Pitch.WHITE, classes=frozenset({"wizard"})),
        make_card("Oldhim", Pitch.WHITE, essence=frozenset({"lightning"})),
    ]
    guess = suggest_target(name, heroes, tags)
    assert (None if guess is None else (guess.target.name, guess.kind)) == found


# --- Names listing several heroes ----------------------------------------------

BETSY = key("Betsy, Skin in the Game")
DORI = key("Dorinthea Ironsong")
KAYO = key("Kayo, Armed and Dangerous")


@pytest.mark.parametrize(
    ("name", "heroes", "kind", "variant"),
    [
        ("Betsy and Dorinthea", (BETSY, DORI), PlanKind.PLAIN, ""),
        ("Betsy AND Dorinthea, Draconic", (BETSY, DORI), PlanKind.CUSTOM, "Draconic"),
        ("Betsy & Dorinthea Draconic", (BETSY, DORI), PlanKind.CUSTOM, "Draconic"),
        ("Betsy/Dorinthea - Draconic", (BETSY, DORI), PlanKind.CUSTOM, "Draconic"),
        ("Betsy+Dorinthea (Draconic)", (BETSY, DORI), PlanKind.CUSTOM, "Draconic"),
        ("Betsy, Dorinthea, and Kayo", (BETSY, DORI, KAYO), PlanKind.PLAIN, ""),
        ("Betsy, Skin in the Game, Dorinthea", (BETSY, DORI), PlanKind.PLAIN, ""),
        (
            "Arakni, Huntsman and Dorinthea",
            (key("Arakni, Huntsman"), DORI),
            PlanKind.PLAIN,
            "",
        ),
        ("Betsy and Dorinthea 2nd", (BETSY, DORI), PlanKind.SECOND, ""),
        ("Betsy and Dorinthea, going first", (BETSY, DORI), PlanKind.FIRST, ""),
        ("Betsy and Dorinthea &", (BETSY, DORI), PlanKind.PLAIN, ""),
        ("Betsy and Dorinthea and Aggro", (BETSY, DORI), PlanKind.CUSTOM, "Aggro"),
        ("Betsy and Dorinthea Island", (BETSY, DORI), PlanKind.CUSTOM, "Island"),
        ("Betsy and Dorinthea, Andes", (BETSY, DORI), PlanKind.CUSTOM, "Andes"),
        ("Betsy and Dorinthea " + "y" * 60, (BETSY, DORI), PlanKind.CUSTOM, "y" * 40),
        ("Betsy and Betsy, Skin in the Game", (BETSY,), PlanKind.PLAIN, ""),
    ],
)
def test_suggest_plan_for_a_list(
    name: str, heroes: tuple[CardKey, ...], kind: PlanKind, variant: str
) -> None:
    guess = suggest(name, HEROES, HEROES)
    assert (guess.heroes, guess.kind, guess.name) == (heroes, kind, variant)
    assert tuple(item.hero for item in guess.listed) == heroes


def test_list_names_heroes_it_cannot_preselect() -> None:
    other = make_card("Bravo, Showstopper", Pitch.WHITE)
    guess = suggest("Arakni & Bravo and Dorinthea, Draconic", HEROES, (*HEROES, other))
    assert guess == PlanGuess(
        (DORI,),
        PlanKind.CUSTOM,
        "Draconic",
        (
            ListedHero(
                "Arakni",
                problem=ListProblem.SHARED,
                candidates=(key("Arakni, Huntsman"), key("Arakni, Marionette")),
            ),
            ListedHero("Bravo, Showstopper", problem=ListProblem.ILLEGAL),
            ListedHero("Dorinthea Ironsong", DORI),
        ),
        name_guess="Draconic",
    )


def test_a_legal_short_name_beats_a_full_name_not_legal() -> None:
    young = make_card("Dorinthea", Pitch.WHITE)
    guess = suggest("Betsy and Dorinthea", HEROES, (*HEROES, young))
    assert guess.heroes == (BETSY, DORI)


@pytest.mark.parametrize(
    ("name", "variant"),
    [
        ("Dorinthea and aggro", "and aggro"),
        ("Dorinthea, the wide version", "the wide version"),
        ("Dorinthea vs Betsy", "vs Betsy"),
    ],
)
@pytest.mark.parametrize("legal", [True, False])
def test_one_hero_is_suggested_as_before(
    name: str, variant: str, *, legal: bool
) -> None:
    librarian = make_card("The Librarian, Magister of History", Pitch.WHITE)
    every = (*HEROES, librarian)
    guess = suggest(name, every if legal else HEROES, every)
    assert guess == PlanGuess((DORI,), PlanKind.CUSTOM, variant, name_guess=variant)


@pytest.mark.parametrize("name", ["Draconic: Betsy and Dorinthea", "Aggro and Betsy"])
def test_a_list_must_start_the_name(name: str) -> None:
    assert suggest(name, HEROES, HEROES) == PlanGuess(name_guess=name)


@pytest.mark.slow
def test_the_issue_example_on_real_cards(pdf_card_db: CardDatabase) -> None:
    every = [c for c in pdf_card_db if c.is_hero and not c.is_back_face]
    guess = suggest("Fai and Cindra, Draconic", pdf_card_db.heroes(Format.CC), every)
    assert [key.name.split(",")[0] for key in guess.heroes] == ["Cindra"]
    assert [item.problem for item in guess.listed] == [ListProblem.ILLEGAL, None]
    assert (guess.kind, guess.name) == (PlanKind.CUSTOM, "Draconic")


def test_a_shared_name_listed_twice_is_named_once() -> None:
    guess = suggest("arakni and Arakni", HEROES, HEROES)
    assert [(item.text, item.problem) for item in guess.listed] == [
        ("arakni", ListProblem.SHARED)
    ]


def test_every_alias_maps_not_only_the_selected_one() -> None:
    aliases = HeroAliases(
        {"Arakni, Marionette": ("Mario", "Marionette")}, {"Arakni, Marionette": "Mario"}
    )
    for name in ("Mario", "marionette"):
        assert suggest(name, HEROES, aliases=aliases).heroes == (MARIONETTE,)


def test_an_alias_reaching_several_heroes_gives_no_hero() -> None:
    # The two spellings of one card are two cards sharing their hero's alias.
    spelled = (
        make_card("Arakni, 5L!p3d 7hRu 7h3 cR4X", Pitch.WHITE),
        make_card("Arakni, 5L!p3d 7hRu 73h cR4X", Pitch.WHITE),
    )
    guess = suggest("Slippy", spelled, aliases=DEFAULT_HERO_ALIASES)
    assert guess.heroes == ()
    assert [item.problem for item in guess.listed] == [ListProblem.SHARED]


def test_mirror_is_the_given_hero() -> None:
    dori = key("Dorinthea Ironsong")
    guess = suggest_plan("Mirror: Anthony", HEROES, aliases=NO_ALIASES, mirror=dori)
    assert guess.heroes == (dori,)
    assert (guess.kind, guess.name) == (PlanKind.CUSTOM, "Anthony")
    assert suggest_plan("mirror", HEROES, aliases=NO_ALIASES, mirror=dori).heroes == (
        dori,
    )
    assert read_plan("Mirror", HEROES, aliases=NO_ALIASES, mirror=dori) == plain(
        "Dorinthea Ironsong"
    )


def test_mirror_needs_a_hero_of_the_list() -> None:
    outside = key("Not In This List")
    assert suggest_plan("Mirror", HEROES, aliases=NO_ALIASES).heroes == ()
    assert (
        suggest_plan("Mirror", HEROES, aliases=NO_ALIASES, mirror=outside).heroes == ()
    )
